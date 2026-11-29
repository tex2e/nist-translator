"""Mark the term of each glossary / acronym-list entry so the page shows it like the original.

    python scripts/mark_definitions.py [KEY ...] [--apply] [--report FILE]

In the PDFs a glossary entry is a term (bold on its own line, or in a left column) with its
description beside or below it. The extraction joined the two into one paragraph
("Zone 1F Photograph", "deprecated The algorithm ...") or, in reviewed glossaries, into
"term [source] — description". This script wraps the term in <dfn> in the English and the
Japanese text ("<dfn>Zone 1F</dfn> Photograph" / "<dfn>ゾーン1F</dfn> 写真"); the page then
shows the term bold on its own line with the description below.

Where the term is:
- a glossary section (a heading "Glossary", "Terms and Definitions", "Acronyms", ...):
  "term — description" entries, and entries whose term is set apart in the PDF layout
  (bold words, or a left column);
- elsewhere: runs of two or more paragraphs whose bold first line(s) stand alone above an
  indented description (FIPS 201-3 "Zone 1F / Photograph");
- an acronym extracted as a heading of its own right before its expansion (FIPS 201-3
  "CHUID" + "Cardholder Unique Identifier") is joined to that paragraph.

The Japanese term is cut only where it can be found for sure (the English term repeated, a
translated term followed by "（English）", a full-width space, the same separator, ...);
an entry whose Japanese term cannot be found is left as it is and reported.
The translation itself is not changed, so a reviewed block stays reviewed. Changed blocks are
pinned (source_repairs.block_ids) so a reparse of the same PDF keeps them.
"""

import argparse
import copy
import glob
import hashlib
import html as htmllib
import json
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from nist_translater.translation import assert_same_html_structure  # noqa: E402

HIDDEN = ("page_furniture", "duplicate_artifact_of", "math_duplicate_of", "figure_text_of",
          "official_mark", "third_party_excerpt")
SECTION = re.compile(r"\b(glossary|definitions?|terms|terminology|acronyms|abbreviations|symbols)\b", re.I)
NOT_SECTION = re.compile(r"contents|list of|index\b", re.I)
SEPARATOR = re.compile(r"^\s*[—–-]\s*")
# an acronym extracted as a heading: two capitals or a capital and a digit ("CHUID", "IdP", "AAL1", "PC/SC")
ACRONYM = r"(?=[^ ]*[A-Z][^ ]*[A-Z0-9])[A-Za-z][\w.&/+-]{1,15}"
# run-in labels, not glossary terms
LABEL = re.compile(r"^(notes?|examples?|definitions?|discussion|sources?|see also|related controls?|references?|"
                   r"import|export|purpose|scope|status|tier [ivx]+ checklist|category|description)\s*[:–—-]?$", re.I)
NUMBERING = re.compile(r"^([A-Z]|[a-z]|\d{1,3}|[ivxlc]{1,6})[.)]$")
TAG = re.compile(r"<[^>]+>")


def plain(value):
    return re.sub(r"\s+", " ", htmllib.unescape(TAG.sub("", value or ""))).strip()


def squeeze(value):
    return re.sub(r"\s+", "", value).replace("：", ":").replace("（", "(").replace("）", ")")


def cut_html(source, size):
    """Split HTML after `size` visible characters (whitespace not counted), between tags only.

    Returns (head, tail) or None when the cut would fall inside an element."""
    seen, index, depth = 0, 0, 0
    while index < len(source) and seen < size:
        if source[index] == "<":
            end = source.index(">", index)
            tag = source[index:end + 1]
            if not re.match(r"<(br|img|wbr)\b", tag):
                depth += -1 if tag.startswith("</") else 1
            index = end + 1
            continue
        if source[index] == "&":
            end = source.find(";", index)
            index = end + 1 if 0 < end - index < 10 else index + 1
            seen += 1
            continue
        if not source[index].isspace():
            seen += 1
        index += 1
    # a closing tag right after the term belongs to it ("<b>Term</b> text")
    while depth > 0 and source.startswith("</", index):
        index = source.index(">", index) + 1
        depth -= 1
    if seen < size or depth != 0:
        return None
    return source[:index], source[index:]


def visible_size(text):
    return len(re.sub(r"\s", "", htmllib.unescape(TAG.sub("", text))))


def wrap(head, tail):
    """<dfn>term</dfn> description, with a separator ("—", "–", "-") between them dropped."""
    head = head.rstrip()
    tail = SEPARATOR.sub("", tail) if SEPARATOR.match(TAG.sub("", tail)) else tail.lstrip()
    head = re.sub(r"\s*[—–]\s*$", "", head)
    if not plain(head) or not plain(tail):
        return None
    return "<dfn>%s</dfn> %s" % (head, tail)


def japanese_cut(english_term, english_rest, japanese):
    """The number of visible characters of the Japanese term, or None when unsure."""
    text = htmllib.unescape(TAG.sub("", japanese))
    flat = re.sub(r"\s", "", text)
    term = squeeze(plain(english_term)).rstrip(":")
    if not term or not flat:
        return None

    def with_gloss(size):
        # "entropy rate（エントロピー率）" / "ASCII (American ...)": the gloss belongs to the term
        rest = flat[size:]
        match = re.match(r"[(（][^()（）]{1,80}[)）]", rest)
        if match and not re.match(r"[(（]\d", rest):
            size += match.end()
        if flat[size:size + 1] in (":", "："):
            size += 1
        return size

    # 1. the English term repeated at the start
    if squeeze(flat).startswith(term):
        return with_gloss(len(term)) if len(term) < len(flat) else None
    # 1b. "AV (Attack Vector)" / "AV (Attack Vector：攻撃元区分)": the abbreviation repeated, then its gloss
    core = re.sub(r"\([^()]*\)$", "", term)
    if core != term and squeeze(flat).startswith(core) and flat[len(core):len(core) + 1] in "(（":
        return with_gloss(len(core))
    # 2. a translated term with the English in parentheses: "ポリシー決定点（Policy Decision Point：PDP）："
    match = re.match(r"([^。、()（）]{1,40})[(（]([^()（）]{2,120})[)）][:：]?", flat)
    if match and squeeze(match.group(2)).lower().startswith(term[:max(3, len(term) // 2)].lower()):
        return match.end()
    # 3. a separator in the Japanese text: a full-width space, a colon after a colon, a dash
    prefix = text.lstrip()
    for pattern in (r"^([^。、　]{1,40})　", r"^([^。、]{1,40}?) [—–] ",
                    r"^([^。、:：]{1,40})[:：]" if english_term.rstrip().endswith(":") else None):
        if pattern and re.match(pattern, prefix):
            head = re.match(pattern, prefix).group(0)
            return len(re.sub(r"\s", "", head.rstrip(" 　—–")))
    # 4. a short translated term followed by a space, when the description is a sentence
    match = re.match(r"^([^\s。、]{1,30}) (\S+)", prefix)
    english_words = set(re.findall(r"[A-Za-z]+", plain(english_term)))
    if match and re.search(r"(と|の|を|に|は|が|や|及び|および|または)$", match.group(1)):
        return None  # "著者名と ORCID 識別子": the term goes on after the space
    if match and any(word.lower().startswith(match.group(2).lower()) for word in english_words):
        return None  # "著者のORCID iD ...": an English word of the term after the space
    if match and re.match(r"\s*[A-Z(“\"]", english_rest) and \
            len(match.group(1)) <= max(8, 2 * len(plain(english_term))):
        return len(match.group(1))
    return None


def expands(acronym, text):
    """Whether `text` reads as the expansion of `acronym` ("CHUID" / "Cardholder Unique Identifier").

    Acronym lists set in columns were sometimes extracted out of order, so a heading "IRK" can be
    followed by "Industrial, Scientific, and Medical"; such a pair is not joined."""
    letters = [c.lower() for c in acronym if c.isalpha()]
    words = re.findall(r"[A-Za-z][a-z]*", text)
    initials = "".join(w[0].lower() for w in words)
    capitals = "".join(c.lower() for c in text if c.isupper())
    if not letters or not initials or initials[0] != letters[0]:
        return False
    # the letters of the acronym in order among the initials or the capitals of the expansion
    def in_order(pool):
        at = 0
        for letter in letters:
            at = pool.find(letter, at)
            if at < 0:
                return False
            at += 1
        return True
    return in_order(initials) or in_order(capitals) or in_order(re.sub(r"[^a-z]", "", text.lower()))


def bold(word):
    return bool(re.search(r"Bold|Black|Heavy|Semibold|Demi", word["fontname"]))


def lines_of(words):
    lines = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        for line in lines:
            if abs(line[0]["top"] - word["top"]) < 3:
                line.append(word)
                break
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


class Layout:
    def __init__(self, pdf_path):
        self.pdf = pdfplumber.open(pdf_path)
        self.cache = {}

    def lines(self, block):
        refs = block.get("source_refs") or []
        if len(refs) != 1:
            return []
        page, (x0, top, x1, bottom) = refs[0]["page"], refs[0]["bbox"]
        if page > len(self.pdf.pages):
            return []
        if page not in self.cache:
            try:
                self.cache[page] = self.pdf.pages[page - 1].extract_words(extra_attrs=["fontname"])
            except Exception:  # a damaged page: no layout
                self.cache[page] = []
        return lines_of([w for w in self.cache[page] if w["top"] >= top - 1.5 and w["bottom"] <= bottom + 1.5
                         and w["x0"] >= x0 - 1.5 and w["x1"] <= x1 + 1.5])


def layout_term(lines, text):
    """(method, term) from the PDF layout, or (None, reason)."""
    if not lines:
        return None, "no layout"
    squeezed = squeeze(text)
    count = 0
    while count < len(lines) and all(bold(w) for w in lines[count]):
        count += 1
    left = lines[0][0]["x0"]

    def another_entry(rest):
        # a later line that starts at the left edge with a bold word: a second entry in the block
        return any(bold(line[0]) and abs(line[0]["x0"] - left) < 2 for line in rest)
    if 0 < count < len(lines) and count <= 3 and not any(bold(w) for w in lines[count]) \
            and lines[count][0]["x0"] >= lines[0][0]["x0"] - 1:
        if another_entry(lines[count + 1:]):
            return None, "several entries"
        term = " ".join(w["text"] for line in lines[:count] for w in line)
        if squeezed.startswith(squeeze(term)):
            return "bold-line", term
    first = lines[0]
    lead = 0
    while lead < len(first) and bold(first[lead]):
        lead += 1
    if 0 < lead < len(first):
        if another_entry(lines[1:]):
            return None, "several entries"
        term = " ".join(w["text"] for w in first[:lead])
        if squeezed.startswith(squeeze(term)):
            return "bold-words", term
    gaps = [(first[i + 1]["x0"] - first[i]["x1"], i) for i in range(len(first) - 1)]
    if gaps and max(gaps)[0] >= 12:
        column = first[max(gaps)[1] + 1]["x0"]
        left = [line for line in lines if line[0]["x1"] <= column - 2]
        # a term set over several lines of the left column is fine; a second entry is not
        if any(any(w["x0"] >= column - 2 for w in line) for line in left[1:]):
            return None, "several entries"
        term = " ".join(w["text"] for line in left for w in line if w["x1"] <= column - 2)
        if re.search(r"\b(the|a|an|of|and|or|to|in|for|by|with|is|are)$", term, re.I):
            return None, "prose with a wide space"
        if squeezed.startswith(squeeze(term)):
            return "column", term
        return None, "column order differs"
    return None, "no term in layout"


def sections(blocks):
    """Index ranges of glossary-like sections."""
    ranges, start, level = [], None, None
    for index, block in enumerate(blocks):
        if block["kind"] != "heading" or any(block.get(k) for k in HIDDEN):
            continue
        text = plain(block["html"])
        this = block.get("level") or 9
        if start is not None and this <= level and not re.fullmatch(ACRONYM, text):
            # (an acronym extracted as a heading of the same level is still an entry)
            ranges.append((start, index))
            start = None
        # the title of a whole glossary document ("... Acronyms and Abbreviations") is on page 1
        if start is None and SECTION.search(text) and not NOT_SECTION.search(text) and len(text) < 90 \
                and block["source_page"] > 2:
            start, level = index + 1, this
    if start is not None:
        ranges.append((start, len(blocks)))
    return ranges


def rehash(block):
    block["source_hash"] = hashlib.sha256(
        (block["kind"] + "\n" + block["html"] + "\n").encode()).hexdigest()[:16]


def process(key, apply):
    path = ROOT / "data" / (key + "-trans.json")
    document = json.loads(path.read_text())
    if document.get("source_format") != "pdf":
        return key, [], Counter()
    pdf_path = ROOT / "data" / (key + ".pdf")
    if not pdf_path.exists():
        return key, [], Counter({"no pdf": 1})
    layout = Layout(pdf_path)
    blocks = document["contents"]
    visible = [b for b in blocks if not any(b.get(k) for k in HIDDEN)]
    in_section = set()
    for start, end in sections(visible):
        in_section.update(b["id"] for b in visible[start:end])
    done, skipped, retired = [], Counter(), []

    def change(block, english, japanese, method, term_en, term_ja):
        if block.get("html_ja"):
            try:
                assert_same_html_structure(english, japanese)
            except ValueError:
                skipped["tags differ"] += 1
                return False
        done.append({"id": block["id"], "method": method, "en": plain(term_en), "ja": plain(term_ja)})
        if apply:
            block["html"] = english
            if block.get("html_ja"):
                block["html_ja"] = japanese
            block["definition_term"] = method
            rehash(block)
        return True

    def split(block, method, term):
        english = block["html"]
        cut = cut_html(english, visible_size(term))
        if not cut:
            skipped["term not at a tag boundary"] += 1
            return
        english_new = wrap(*cut)
        if not english_new:
            skipped["empty term or description"] += 1
            return
        japanese, japanese_new, term_ja = block.get("html_ja") or "", "", ""
        if japanese:
            size = japanese_cut(cut[0], cut[1], japanese)
            pieces = cut_html(japanese, size) if size else None
            japanese_new = wrap(*pieces) if pieces else None
            if not japanese_new:
                skipped["Japanese term not found"] += 1
                return
            term_ja = pieces[0]
            if len(plain(term_ja)) < 2 and len(plain(cut[0])) > 3:
                skipped["Japanese term too short"] += 1
                return
        change(block, english_new, japanese_new, method, cut[0], term_ja)

    position = {b["id"]: n for n, b in enumerate(visible)}
    for index, block in enumerate(visible):
        if block["kind"] != "paragraph" or "<dfn>" in block["html"] or not block.get("html"):
            continue
        text = plain(block["html"])
        if block["id"] in in_section:
            previous = visible[index - 1] if index else None
            # an acronym extracted as a heading right before its expansion
            if previous is not None and previous["kind"] == "heading" and previous["id"] in in_section \
                    and re.fullmatch(ACRONYM, plain(previous["html"])) \
                    and not SECTION.search(plain(previous["html"])) and len(plain(previous["html"])) > 1:
                if not expands(plain(previous["html"]), text):
                    skipped["heading term does not match the next paragraph"] += 1
                    continue
                head_ja = plain(previous.get("html_ja"))
                english = "<dfn>%s</dfn> %s" % (previous["html"].strip(), block["html"].strip())
                japanese = "<dfn>%s</dfn> %s" % ((previous.get("html_ja") or "").strip(),
                                                 (block.get("html_ja") or "").strip())
                if head_ja and block.get("html_ja") and change(
                        block, english, japanese, "heading-term", previous["html"], previous["html_ja"]):
                    retired.append(previous)
                else:
                    skipped["heading term without translation"] += 1
                continue
            dash = re.match(r"^(.{1,150}?) — \S", text)
            if dash and re.fullmatch(r".{1,150}? — [\divxlcA-Z.–-]{1,8}", text):
                skipped["page number (a TOC line)"] += 1
                continue
            if dash:
                english = block["html"]
                at = english.find(" — ")
                japanese = block.get("html_ja") or ""
                at_ja = japanese.find(" — ")
                if at < 0 or (japanese and not 0 < at_ja < 300):
                    skipped["dash not in both"] += 1
                    continue
                english_new = wrap(english[:at], english[at:])
                japanese_new = wrap(japanese[:at_ja], japanese[at_ja:]) if japanese else ""
                if english_new and (japanese_new or not japanese) and \
                        cut_html(english, visible_size(english[:at])) and \
                        (not japanese or cut_html(japanese, visible_size(japanese[:at_ja]))):
                    change(block, english_new, japanese_new, "dash", english[:at], japanese[:at_ja])
                else:
                    skipped["dash inside an element"] += 1
                continue
            method, term = layout_term(layout.lines(block), text)
            if not method:
                skipped[term] += 1
                continue
            if len(plain(term)) > 150 or len(plain(term)) >= len(text) - 1:
                skipped["term too long"] += 1
                continue
            if LABEL.match(plain(term)) or NUMBERING.match(plain(term)):
                skipped["label or numbering"] += 1
                continue
            if method == "bold-words":
                # bold words at the start of a line are a term only in a list of such entries
                def entry(other):
                    if other is None or other["kind"] != "paragraph" or other["id"] not in in_section:
                        return False
                    found, _ = layout_term(layout.lines(other), plain(other["html"]))
                    return found == "bold-words" or "<dfn>" in other["html"]
                if not any(entry(n) for n in (visible[index - 1] if index else None,
                                              visible[index + 1] if index + 1 < len(visible) else None)):
                    skipped["single bold label"] += 1
                    continue
            split(block, method, term)
        else:
            # outside a glossary: a run of entries with the term bold on its own line
            if block["source_page"] <= 3:
                continue
            method, term = layout_term(layout.lines(block), text)
            if method != "bold-line" or len(plain(term)) > 80 or plain(term).endswith((":", ".")):
                continue

            def also(other):
                if other is None or other["kind"] != "paragraph":
                    return False
                found, _ = layout_term(layout.lines(other), plain(other["html"]))
                return found == "bold-line" or "<dfn>" in other["html"]
            neighbours = [visible[index - 1] if index else None,
                          visible[index + 1] if index + 1 < len(visible) else None]
            if any(also(n) for n in neighbours):
                split(block, "bold-line-run", term)
    if apply and (done or retired):
        repair = document.setdefault("source_repairs", {
            "source_sha256": document["source_sha256"], "pages": [], "original_blocks": [], "history": []})
        if repair.get("source_sha256") != document["source_sha256"]:
            raise SystemExit("source_repairs of %s belong to another PDF" % key)
        repair["block_ids"] = sorted(set(repair.get("block_ids", [])) | {d["id"] for d in done})
        repair["original_blocks"] = repair.get("original_blocks", []) + [copy.deepcopy(b) for b in retired]
        repair["retired_block_ids"] = repair.get("retired_block_ids", []) + [b["id"] for b in retired]
        for block in retired:
            blocks.remove(block)
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
    return key, done, skipped


def main():
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("keys", nargs="*", help="document stems (default: all)")
    cli.add_argument("--apply", action="store_true")
    cli.add_argument("--report", type=Path)
    args = cli.parse_args()
    keys = args.keys or sorted(Path(p).name[:-11] for p in glob.glob(str(ROOT / "data/*-trans.json")))
    report, total, skipped = {}, Counter(), Counter()
    with ProcessPoolExecutor(8) as pool:
        for key, done, skips in pool.map(process, keys, [args.apply] * len(keys)):
            if done or skips:
                report[key] = {"done": done, "skipped": dict(skips)}
            total.update(d["method"] for d in done)
            skipped.update(skips)
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({"documents": sum(bool(r["done"]) for r in report.values()), "marked": dict(total),
                      "skipped": dict(skipped)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

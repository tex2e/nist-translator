"""Join lines of code that were extracted as separate paragraphs into one code block.

    python scripts/mark_code.py [KEY ...] [--apply] [--report FILE]

ASN.1 modules, XML, program code, command lines and test vectors are set in a monospaced font
in the PDFs, one line under another. The extraction made each line (or a few lines) a
paragraph of its own ("PIV-Cert-Extensions { 2 16 840 1 101 3 6 10 1 }", "BEGIN", "END"), so
the page showed them in the body font with paragraph spacing. This script finds runs of
paragraphs whose text is all in a monospaced font and joins each run into one block of kind
"code" (<pre><code>), keeping the printed lines and their indentation from the PDF layout.

- A document typed entirely in a monospaced font (old typewritten reports) is skipped.
- A sentence in the monospaced font that has a Japanese translation is prose, not code; it
  ends a run and is left as it is.
- When some lines are translated (comments, labels of test vectors), the Japanese column is
  the same code with those lines translated; otherwise the code is shown in English only
  (status source_only), like the other code blocks.
The joined blocks are archived in source_repairs and the new block is pinned, so a reparse of
the same PDF keeps it.
"""

import argparse
import copy
import difflib
import glob
import hashlib
import html as htmllib
import json
import re
import statistics
import sys
import unicodedata
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parent.parent
HIDDEN = ("page_furniture", "duplicate_artifact_of", "math_duplicate_of", "figure_text_of",
          "official_mark", "third_party_excerpt")
MONO = re.compile(r"courier|mono|consol|menlo|lucida ?console|inconsolata|andale"
                  r"|^(?:cmtt|lmtt|t1xtt|txtt|sfmono)\w*$", re.I)
JAPANESE = re.compile(r"[ぁ-んァ-ヶ一-龯]")
KINDS = ("paragraph", "list_item", "heading", "note")
TAG = re.compile(r"<[^>]+>")


def plain(value):
    return htmllib.unescape(TAG.sub("", value or ""))


def squeeze(value):
    return re.sub(r"\s+", "", value)


def mono(word):
    return bool(MONO.search(word["fontname"].split("+")[-1]))


def lines_of(words):
    lines = []
    for word in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        for line in lines:
            if abs(line[0]["top"] - word["top"]) < 2.5:
                line.append(word)
                break
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


class Layout:
    def __init__(self, path):
        self.pdf = pdfplumber.open(path)
        self.cache = {}

    def words(self, block):
        found = []
        for ref in block.get("source_refs") or []:
            page = ref["page"]
            if page > len(self.pdf.pages):
                continue
            if page not in self.cache:
                try:
                    self.cache[page] = self.pdf.pages[page - 1].extract_words(
                        extra_attrs=["fontname"], keep_blank_chars=False)
                except Exception:  # a damaged page: no layout
                    self.cache[page] = []
            x0, top, x1, bottom = ref["bbox"]
            found.append([w for w in self.cache[page] if w["top"] >= top - 1.5 and w["bottom"] <= bottom + 1.5
                          and w["x0"] >= x0 - 1.5 and w["x1"] <= x1 + 1.5])
        return found

    def page(self, number):
        self.words({"source_refs": [{"page": number, "bbox": [0, 0, 0, 0]}]})
        return self.cache.get(number, [])


def is_sentence(block):
    """Prose that happens to be set in the code font: several words, ending like a sentence,
    and translated."""
    text = plain(block["html"]).strip()
    words = re.findall(r"[A-Za-z]{2,}", text)
    return (len(words) >= 8 and re.search(r"[.:;)]$", text) and JAPANESE.search(block.get("html_ja") or "")
            and sum(w.islower() for w in words) >= len(words) * 0.6)


def width_of(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def lay_out(japanese, lines):
    """The translation set out like the English code: the words the two share (values,
    identifiers, numbers) stay at the English line and column, and each translated phrase
    takes the place of the English words it replaces ("Input Block    6bc1" → "入力ブロック   6bc1").
    lines are the English lines (plain text, with their indentation); returns plain lines,
    or None when the English and the translation share nothing."""
    english = [(n, m.start(), m.group()) for n, line in enumerate(lines) for m in re.finditer(r"\S+", line)]
    for n, (line, start, token) in enumerate(english):
        english[n] = (line, width_of(lines[line][:start]), token)
    # Japanese glued to a value ("セグメント#4") is two words
    words = []
    for token in japanese.split():
        parts = re.findall(r"[^\x00-\x7f]+|[\x00-\x7f]+", token)
        words += [(part, k > 0) for k, part in enumerate(parts)]
    # a value the English breaks over lines and the translation wrote in one piece
    tokens = [t for _, _, t in english]
    known = set(tokens)
    for k in range(len(words) - 1, -1, -1):
        word = words[k][0]
        if word in known or len(word) < 8:
            continue
        for i in range(len(tokens) - 1):
            j, joined = i, ""
            while j < len(tokens) and len(joined) < len(word) and word.startswith(joined + tokens[j]):
                joined += tokens[j]
                j += 1
            if joined == word and j - i > 1:
                words[k:k + 1] = [(t, False) for t in tokens[i:j]]
                break
    if not english or not words:
        return None
    match = difflib.SequenceMatcher(None, [t for _, _, t in english], [w for w, _ in words], autojunk=False)
    if not any(tag == "equal" for tag, *_ in match.get_opcodes()):
        return None
    # a word keeps its English column where the English lines words up in columns: at the start
    # of a line, or after a gap of two spaces or more; elsewhere it follows the word before it
    # with one space, so a translated phrase of another length does not leave a gap
    indent, align = {}, []
    for k, (line, column, token) in enumerate(english):
        indent.setdefault(line, column)
        before = english[k - 1] if k else None
        align.append(before is None or before[0] != line
                     or column - before[1] - width_of(before[2]) >= 2)
    out = [""] * len(lines)
    state = {"line": english[0][0]}

    def put(line, at, word, glued):
        """at: the English word whose place the word takes (None: after the last word)."""
        if glued and not out[line].strip() and state["line"] < line and out[state["line"]].strip():
            # a piece glued to the word before it ("、") stays on that word's line
            line, at = state["line"], None
        current = width_of(out[line])
        if not out[line]:
            out[line] = " " * (english[at][1] if at is not None and align[at] else indent.get(line, 0))
        elif at is not None and align[at] and current < english[at][1]:
            out[line] += " " * (english[at][1] - current)
        elif not glued and not out[line].endswith(tuple("、。，．・：；「『（【")):
            out[line] += " "
        out[line] += word
        state["line"] = line

    for tag, i1, i2, j1, j2 in match.get_opcodes():
        if tag == "equal":
            for k, (word, _) in zip(range(i1, i2), words[j1:j2]):
                put(english[k][0], k, word, False)
        elif tag in ("replace", "insert"):
            span = list(range(i1, i2))
            taken = words[j1:j2]
            if not span:  # words of the translation only: after the last word put
                for word, glued in taken:
                    put(state["line"], None, word, glued)
                continue
            if len(taken) == len(span):  # word for word (column headings): each in its place
                for k, (word, glued) in zip(span, taken):
                    put(english[k][0], k, word, glued)
                continue
            # the English words replaced span one or more lines: share the translated words
            # among those lines in proportion to the English words on each
            by_line = Counter(english[k][0] for k in span)
            order = sorted(by_line)
            if len(order) == 1 or len(taken) < len(order):
                shares = {order[0]: len(taken)}
            else:
                shares, left = {}, len(taken)
                for n, line in enumerate(order):
                    rest = len(order) - n - 1
                    share = left if not rest else max(1, min(left - rest, round(
                        len(taken) * by_line[line] / len(span))))
                    shares[line] = share
                    left -= share
            # a line does not start with a piece glued to the word before it ("、", "は")
            done = 0
            for n, line in enumerate(order[:-1]):
                done += shares.get(line, 0)
                while 0 < done < len(taken) and taken[done][1] and shares.get(order[n + 1], 0) > 1:
                    shares[line] += 1
                    shares[order[n + 1]] -= 1
                    done += 1
            done = 0
            for line in order:
                first = next(k for k in span if english[k][0] == line)
                for n, (word, glued) in enumerate(taken[done:done + shares.get(line, 0)]):
                    put(line, first if n == 0 else None, word, glued)
                done += shares.get(line, 0)
    # an English line whose words all went away in the translation stays (empty)
    return [line.rstrip() for line in out]


def rebuild_run(run, pages, origin=None, width=None, page_words=None):
    """The printed lines of a whole run of blocks, from the words in their regions, or None.
    Taking the run as one reads lines the extraction cut into several blocks ("Plaintext" in
    one block, its value "1" in another). When the regions miss words, the lines are read from
    the whole width of the page at the regions' height."""
    return (read_lines(run, pages, origin, width, page_words, False)
            or (page_words and read_lines(run, pages, origin, width, page_words, True)) or None)


def read_lines(run, pages, origin, width, page_words, band):
    target = squeeze("".join(plain(b["html"]) for b in run))
    seen, by_page = set(), {}
    for block_pages, block in zip(pages, run):
        for ref, words in zip(block.get("source_refs") or [], block_pages):
            if band:
                # the region can be narrower than the code (a closing tag set further left)
                top, bottom = ref["bbox"][1] - 1.5, ref["bbox"][3] + 1.5
                # (only words in the code font: not the note printed down the margin)
                words = words + [w for w in page_words(ref["page"])
                                 if w["top"] >= top and w["bottom"] <= bottom and mono(w)]
            for word in words:
                key = (ref["page"], round(word["x0"], 1), round(word["top"], 1))
                if key not in seen:
                    seen.add(key)
                    by_page.setdefault(ref["page"], []).append(word)
    taken, chosen, stop = "", [], False
    for line in [line for page in sorted(by_page) for line in lines_of(by_page[page])]:
        kept = []
        for word in line:
            text = squeeze(word["text"])
            if taken != target and text and target.startswith(taken + text):
                kept.append(word)
                taken += text
            elif taken:  # a word that does not continue the text: the run ends here
                stop = True
                break
        if kept:
            chosen.append(kept)
        if stop or taken == target:
            break
    if taken != target and chosen and not stop and page_words:
        # the region can stop short of the last lines ("};"): read on below it on the page
        last = chosen[-1][-1]
        page = max(by_page)
        below = [w for w in page_words(page) if w["top"] > last["top"] + 2]
        for line in lines_of(below)[:3]:
            kept = []
            for word in line:
                text = squeeze(word["text"])
                if taken != target and text and target.startswith(taken + text):
                    kept.append(word)
                    taken += text
                else:
                    break
            if not kept:
                break
            chosen.append(kept)
            if taken == target:
                break
    if taken != target or not chosen:
        return None
    words = [w for line in chosen for w in line if len(w["text"]) >= 2]
    if width is None:
        width = statistics.median((w["x1"] - w["x0"]) / len(w["text"]) for w in words) if words else 6.0
    if origin is None:
        origin = min(line[0]["x0"] for line in chosen)
    out = []
    for line in chosen:
        # each word at its column on the page, so columns line up across lines
        text = ""
        for word in line:
            column = max(0, round((word["x0"] - origin) / width))
            text += " " * max(1 if text else 0, column - len(text)) + word["text"]
        out.append(text)
    return out


def rehash(block):
    block["source_hash"] = hashlib.sha256(
        (block["kind"] + "\n" + block["html"] + "\n").encode()).hexdigest()[:16]


def process(key, apply):
    path = ROOT / "data" / (key + "-trans.json")
    document = json.loads(path.read_text())
    if document.get("source_format") != "pdf" or not (ROOT / "data" / (key + ".pdf")).exists():
        return key, [], Counter()
    layout = Layout(ROOT / "data" / (key + ".pdf"))
    blocks = document["contents"]
    visible = [b for b in blocks if not any(b.get(k) for k in HIDDEN)]
    candidates = [b for b in visible if b["kind"] in KINDS and b.get("html")]
    skipped, flags, typed = Counter(), {}, 0
    for block in candidates:
        region = [w for page in layout.words(block) for w in page]
        total = sum(len(w["text"]) for w in region)
        typed += bool(total) and sum(len(w["text"]) for w in region if mono(w)) >= total * 0.9
        # the block's region can overlap a heading or the next block: count the words of its text
        text = squeeze(plain(block["html"]))
        words = [w for w in region if squeeze(w["text"]) in text]
        total = sum(len(w["text"]) for w in words)
        flags[block["id"]] = bool(total) and sum(len(w["text"]) for w in words if mono(w)) >= total * 0.9
    if candidates and typed > len(candidates) * 0.7:
        return key, [], Counter({"typewritten document": 1})
    runs, current = [], []
    for block in visible + [None]:
        if block is not None and flags.get(block["id"]) and not is_sentence(block) \
                and "<dfn>" not in block["html"]:
            current.append(block)
            continue
        if block is not None and flags.get(block["id"]):
            skipped["sentence in the code font"] += 1
        if current:
            runs.append(current)
        current = []
    done, retired_all, inline = [], [], []
    for run in runs:
        pages = [layout.words(b) for b in run]
        words = [w for b in pages for p in b for w in p if mono(w)]
        if not words:
            skipped["no layout"] += 1
            continue
        width = statistics.median((w["x1"] - w["x0"]) / len(w["text"]) for w in words if len(w["text"]) >= 2) \
            if any(len(w["text"]) >= 2 for w in words) else 6.0
        origin = min(w["x0"] for b in pages for p in b for w in p)
        english, japanese, translated, rebuilt = [], [], False, 0
        latex = any("\\(" in b["html"] or "\\[" in b["html"] for b in run)
        marked = any(re.search(r"<(?!/?(?:br)\b)\w", b["html"]) for b in run)
        whole = None if latex or marked else rebuild_run(run, pages, page_words=layout.page)
        translations = [b.get("html_ja") or "" for b in run]
        translated = any(JAPANESE.search(t) for t in translations)
        if whole and translated and any(re.search(r"<(?!/?(?:br)\b)\w", t) for t in translations):
            whole = None
        if whole and translated:
            laid = lay_out(" ".join(plain(t) if JAPANESE.search(t) else plain(b["html"])
                                    for b, t in zip(run, translations)), whole)
            if laid:
                japanese = [htmllib.escape(line, quote=False) for line in laid]
            else:
                whole = None
        if whole:
            rebuilt = len(run)
            english = [htmllib.escape(line, quote=False) for line in whole]
            if not translated:
                japanese = list(english)
        for block, block_pages in zip(run, pages) if not whole else ():
            laid_lines = None if latex or re.search(r"<(?!/?(?:br)\b)\w", block["html"]) else \
                rebuild_run([block], [block_pages], origin, width, layout.page)
            lines = [(len(t) - len(t.lstrip()), t.lstrip()) for t in laid_lines] if laid_lines else None
            first = [w for p in block_pages for w in p]
            indent = max(0, round((min(w["x0"] for w in first) - origin) / width)) if first else 0
            if lines:
                rebuilt += 1
                english += [" " * n + htmllib.escape(t, quote=False) for n, t in lines]
            else:
                # keep the extracted text (and its inline markup) as one line
                english.append(" " * indent + re.sub(r"\s*<br\s*/?>\s*", "\n", block["html"].strip()))
            ja = block.get("html_ja") or ""
            if JAPANESE.search(ja):
                laid = lay_out(plain(ja), [" " * n + t for n, t in lines]) \
                    if lines and not re.search(r"<(?!/?(?:br)\b)\w", ja) else None
                japanese += [htmllib.escape(line, quote=False) for line in laid] if laid else \
                    [" " * indent + re.sub(r"\s*<br\s*/?>\s*", "\n", ja.strip())]
            else:
                japanese += english[-len(lines):] if lines else [english[-1]]
        if len(english) == 1 and len(run) == 1:
            # a lone line (a parameter name, one command): set in the code font where it stands
            block = run[0]
            ja = block.get("html_ja") or ""
            if latex or "<code>" in block["html"] or (ja and "<code>" in ja) or block["kind"] == "heading":
                skipped["single line kept"] += 1
                continue
            done.append({"id": block["id"], "lines": 1, "joined": 1, "rebuilt": rebuilt,
                         "translated": bool(JAPANESE.search(ja)), "first": plain(block["html"])[:60],
                         "inline": True})
            if apply:
                block["html"] = "<code>%s</code>" % block["html"].strip()
                if ja:
                    block["html_ja"] = "<code>%s</code>" % ja.strip()
                rehash(block)
                inline.append(block["id"])
            continue
        wrap = ('<div class="algorithm">%s</div>' if latex else "<pre><code>%s</code></pre>")
        target = run[0]
        result = {"id": target["id"], "lines": len(english), "joined": len(run), "rebuilt": rebuilt,
                  "translated": translated, "first": plain(run[0]["html"])[:60]}
        done.append(result)
        if not apply:
            continue
        archive = [copy.deepcopy(b) for b in run]
        statuses = {b.get("status") for b in run if JAPANESE.search(b.get("html_ja") or "")}
        target["kind"] = "code"
        for key_ in ("level", "ordered", "ordinal", "depth", "definition_term"):
            target.pop(key_, None)
        target["html"] = wrap % "\n".join(english)
        target["html_ja"] = wrap % "\n".join(japanese) if translated else ""
        target["status"] = ("reviewed" if statuses == {"reviewed"} else "draft") if translated else "source_only"
        if not translated:
            target.pop("translation_check", None)
        target["source_refs"] = [r for b in run for r in (b.get("source_refs") or [])]
        target["code_lines"] = "joined %d extracted blocks; lines and indentation from the PDF layout" % len(run)
        rehash(target)
        for block in run[1:]:
            blocks.remove(block)
        retired_all.append((target["id"], archive, [b["id"] for b in run[1:]]))
    if apply and (retired_all or inline):
        repair = document.setdefault("source_repairs", {
            "source_sha256": document["source_sha256"], "pages": [], "original_blocks": [], "history": []})
        if repair.get("source_sha256") != document["source_sha256"]:
            raise SystemExit("source_repairs of %s belong to another PDF" % key)
        repair["block_ids"] = sorted(set(repair.get("block_ids", [])) | {t for t, _, _ in retired_all}
                                     | set(inline))
        repair["original_blocks"] = repair.get("original_blocks", []) + [b for _, a, _ in retired_all for b in a]
        repair["retired_block_ids"] = repair.get("retired_block_ids", []) + [i for _, _, r in retired_all for i in r]
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
    return key, done, skipped


def main():
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("keys", nargs="*")
    cli.add_argument("--apply", action="store_true")
    cli.add_argument("--report", type=Path)
    args = cli.parse_args()
    keys = args.keys or sorted(Path(p).name[:-11] for p in glob.glob(str(ROOT / "data/*-trans.json")))
    report, skipped = {}, Counter()
    with ProcessPoolExecutor(8) as pool:
        for key, done, skips in pool.map(process, keys, [args.apply] * len(keys)):
            if done:
                report[key] = done
            skipped.update(skips)
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    runs = [d for v in report.values() for d in v]
    print(json.dumps({"documents": len(report), "code blocks": len(runs),
                      "joined blocks": sum(d["joined"] for d in runs),
                      "translated": sum(d["translated"] for d in runs),
                      "skipped": dict(skipped)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

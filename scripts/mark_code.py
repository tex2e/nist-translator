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
import glob
import hashlib
import html as htmllib
import json
import re
import statistics
import sys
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


def is_sentence(block):
    """Prose that happens to be set in the code font: several words, ending like a sentence,
    and translated."""
    text = plain(block["html"]).strip()
    words = re.findall(r"[A-Za-z]{2,}", text)
    return (len(words) >= 8 and re.search(r"[.:;)]$", text) and JAPANESE.search(block.get("html_ja") or "")
            and sum(w.islower() for w in words) >= len(words) * 0.6)


def rebuild(block, pages, origin, width):
    """The block's printed lines as (indent, text), or None when the text layer differs."""
    target = squeeze(plain(block["html"]))
    lines, taken = [], ""
    # the block's region can overlap the next block's first line: take lines while they
    # continue the block's text
    for line in [line for words in pages for line in lines_of(words)]:
        text = squeeze("".join(w["text"] for w in line))
        if taken == target:
            break
        if target.startswith(taken + text):
            lines.append(line)
            taken += text
        elif lines:
            break
    if not lines:
        return None
    out = []
    for line in lines:
        text = line[0]["text"]
        for before, word in zip(line, line[1:]):
            text += " " * max(1, round((word["x0"] - before["x1"]) / width)) + word["text"]
        out.append((max(0, round((line[0]["x0"] - origin) / width)), text))
    if squeeze("".join(t for _, t in out)) != squeeze(plain(block["html"])):
        return None
    return out


def split_like(japanese, lines, indent):
    """The translated block as lines: broken where the English lines start, when each English
    line (after the first) starts with a word that is found, in order, in the translation."""
    text = re.sub(r"\s*<br\s*/?>\s*", "\n", japanese)
    if not lines or len(lines) == 1:
        return [" " * indent + text]
    cuts, at, after = [], 0, 0
    for _, line in lines[1:]:
        tokens = [htmllib.escape(t, quote=False) for t in line.split()]
        found = -1
        for position, token in enumerate(tokens):
            if len(token) < 2 or JAPANESE.search(token) or not (position == 0 or re.search(r"\d", token)
                                                                    or len(token) >= 4):
                continue
            found = text.find(token, max(at + 1, after))
            if found < 0:
                continue
            after = found + len(token)  # a value can repeat on the next line: search past this one
            if position:
                # the words before it were translated ("Input Block" → "入力ブロック"): one word back
                back = re.search(r"(\S+)\s+$", text[at:found])
                if not back:
                    found = -1
                    continue
                found = at + back.start(1)
            break
        if found <= at:
            return [" " * indent + text]
        cuts.append(found)
        at = found
    pieces = [text[a:b].rstrip() for a, b in zip([0] + cuts, cuts + [len(text)])]
    if any(re.search(r"<(?!/?br\b)[^>]*$", p) for p in pieces):  # a cut inside a tag
        return [" " * indent + text]
    return [" " * n + p for (n, _), p in zip(lines, pieces)]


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
    skipped, flags = Counter(), {}
    for block in candidates:
        words = [w for page in layout.words(block) for w in page]
        total = sum(len(w["text"]) for w in words)
        flags[block["id"]] = bool(total) and sum(len(w["text"]) for w in words if mono(w)) >= total * 0.9
    if candidates and sum(flags.values()) > len(candidates) * 0.7:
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
        for block, block_pages in zip(run, pages):
            lines = None if latex or re.search(r"<(?!/?(?:br)\b)\w", block["html"]) else \
                rebuild(block, block_pages, origin, width)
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
                translated = True
                japanese += split_like(ja.strip(), lines, indent)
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

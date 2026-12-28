"""Restore the printed indentation of lists and of the paragraphs that belong to a list item.

    python scripts/list_indent.py [--apply] [--pdf-dir DIR]... [--report FILE] [STEM ...]

The extraction keeps a list item apart from the paragraphs, code and formulas printed under
it, and gives every item depth 0. On the page those blocks fell back to the left margin and
no longer looked like a part of the item. The left edge of each block is measured in the
original PDF (a block split from another one keeps the box of its parent, so the stored box
is not enough) and compared with the markers of the open list items:

- ``indent`` (1, 2, ...) is set on a paragraph, note, code block or formula printed to the
  right of an item's marker: 1 = the text of a top-level item.
- ``depth`` of a list item is raised when it is printed to the right of another item. A
  depth set earlier is never lowered.

Only these two fields change. Without the PDF, the stored boxes of unsplit blocks are used.
"""
import argparse, ctypes, glob, html, json, os, re, statistics, sys, unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from nist_translater.printed_toc import printed_toc  # noqa: E402

MAX_LEVEL = 6
MARKER = re.compile(r"\s*(?:\([a-zA-Z0-9]{1,4}\)|\d{1,2}[.)]|[a-z][.)]|[A-Z]\)|[ivx]{1,5}[.)]|"
                    r"[•●▪■◦○‣➢□§✓*·\-–—o])\s")
# a marker that is printed before the text but missing from the extracted text
PRINTED_MARKER = re.compile(r"(?:[!•●▪■◦○‣➢□§✓*·\-–—o\uf000-\uf0ff]|\(?[a-zA-Z0-9]{1,3}[.)]|\d{1,2}(?:\.\d{1,2}){1,3}\.?)$")
CAPTION = re.compile(r"\s*(?:Figure|Table|Fig\.|FIGURE|TABLE|Exhibit)\s*[\dA-Z]")
TOC_LINE = re.compile(r"(?:—|\.{3,}|…)\s*[\divxA-Z-]{1,6}\s*$")
ENDS_LIST = {"heading", "definition_term", "definition", "list", "source_excerpt"}
FLOATS = {"footnote", "figure", "table"}


def plain(markup):
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def shown(block):
    return bool(block["html"].strip()) and not any(block.get(key) for key in (
        "duplicate_artifact_of", "math_duplicate_of", "page_furniture", "figure_text_of",
        "third_party_excerpt", "toc_depth"))


# --- measuring the PDF ---------------------------------------------------------------

def _letters(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).lower() if c.isalnum())


def _search_key(markup):
    text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<sup.*?</sup>", "", markup, flags=re.S)))
    return _letters(re.sub(r"\\(?:mathit|mathrm|mathbf|text|operatorname|mathtt)\b", "", text))


def _page_characters(page):
    import pypdfium2.raw as raw
    text_page, height, found = page.get_textpage(), page.get_height(), []
    left, right, bottom, top, x, y = (ctypes.c_double() for _ in range(6))
    for index in range(text_page.count_chars()):
        code = raw.FPDFText_GetUnicode(text_page.raw, index)
        if code < 33 or code == 0xA0:
            continue
        raw.FPDFText_GetCharOrigin(text_page.raw, index, x, y)
        raw.FPDFText_GetCharBox(text_page.raw, index, left, right, bottom, top)
        found.append((chr(code), left.value, right.value, height - y.value))
    return found


def measure(document, pdf_path):
    """{block id: (text x, line x, marker printed before the text, left edges of later lines)}"""
    import pypdfium2
    pages = set()
    for block in document["contents"]:
        if block["kind"] == "list_item" or (block["kind"] == "paragraph" and MARKER.match(plain(block["html"]))):
            pages |= {block["source_page"], block["source_page"] + 1}
    by_page = defaultdict(list)
    for block in document["contents"]:
        if block.get("source_page") in pages and block["kind"] not in {"table", "figure"} and shown(block):
            by_page[block["source_page"]].append(block)
    pdf, result = pypdfium2.PdfDocument(str(pdf_path)), {}
    for number, blocks in by_page.items():
        if number > len(pdf):
            continue
        if pdf[number - 1].get_rotation():  # another coordinate system: use the stored boxes
            boxes, _ = stored_boxes({"contents": blocks})
            result.update(boxes)
            continue
        characters = _page_characters(pdf[number - 1])
        text, owner = "", []
        for index, (character, *_) in enumerate(characters):
            for letter in _letters(character):
                text += letter
                owner.append(index)
        for block in blocks:
            key, box = _search_key(block["html"]), (block.get("source_refs") or [{}])[0].get("bbox")
            start = None
            for length in (28, 14, 8):
                if len(key) < 3:
                    break
                places = [m.start() for m in re.finditer("(?=%s)" % re.escape(key[:length]), text)]
                if len(places) == 1 or (places and box):
                    start = min(places, key=lambda p: abs(characters[owner[p]][3] - box[1] - 8)) if box else places[0]
                    break
            if start is None:
                continue
            first = owner[start]
            _, x, _, y = characters[first]
            before, line_x, index = "", x, first - 1
            while (index >= 0 and abs(characters[index][3] - y) <= 3 and characters[index][1] < line_x + 1 and
                   line_x - characters[index][2] < 60):
                before, line_x = characters[index][0] + before, characters[index][1]
                index -= 1
            later, current = [], y
            for index in range(first, owner[min(start + len(key) - 1, len(owner) - 1)] + 1):
                _, other_x, _, other_y = characters[index]
                if other_y > current + 5 and other_x < x + 60:
                    if other_y - current > 40 or other_x < line_x - 60:
                        break
                    later.append(other_x)
                    current = other_y
                    if len(later) >= 8:
                        break
            if len(before) > 6:
                continue  # the same words inside another sentence
            result[block["id"]] = (x, line_x, before, later)
    return result, pdf[0].get_width()


def stored_boxes(document):
    """The same shape from the stored boxes, for a document whose PDF is not at hand."""
    result = {}
    for block in document["contents"]:
        box = (block.get("source_refs") or [{}])[0].get("bbox")
        if box and not block.get("split_from") and re.fullmatch(r"pdf-p\d+-b\d+", block["id"]):
            # the box starts at the smallest x of all lines
            result[block["id"]] = (box[0], box[0], "", [])
    return result, 612


# --- deciding the levels ---------------------------------------------------------------

def levels(document, positions, width=612):
    """{block id: level} for list items (depth) and for the blocks that belong to one (indent)"""
    blocks = [block for block in document["contents"] if shown(block)]
    # documents that indent the first line of a paragraph: a one-line paragraph there is not
    # printed to the right of the list only because it starts to the right
    shifts = [later[0] - x for block in blocks if block["kind"] == "paragraph" and block["id"] in positions
              and not MARKER.match(plain(block["html"]))
              for x, _, _, later in [positions[block["id"]]] if len(later) >= 2]
    inward = [-shift for shift in shifts if 8 <= -shift <= 60]
    first_line = statistics.median(inward) if len(shifts) >= 10 and len(inward) >= .25 * len(shifts) else 0
    # the usual left edge, for odd and even pages and for each column
    edges, right_pages, all_pages = defaultdict(Counter), Counter(), set()
    for block in blocks:
        if block["id"] in positions and block["kind"] in {"paragraph", "heading"}:
            _, line_x, _, later = positions[block["id"]]
            x = statistics.median_high(later) if later else line_x
            right = x > width / 2 - 15
            edges[block["source_page"] % 2, right][round(x / 2) * 2] += 1
            all_pages.add(block["source_page"])
            right_pages[block["source_page"]] += right
    margin = {side: counts.most_common(1)[0][0] for side, counts in edges.items()}
    two_columns = sum(count >= 3 for count in right_pages.values()) >= max(2, .3 * len(all_pages))

    contents = set(printed_toc(blocks))  # the lines of the printed table of contents have their own layout
    result, open_items, place, waiting = {}, [], None, []

    def settle(level):
        # code and formulas may be centred: they follow the text around them
        for identifier in waiting:
            if level:
                result[identifier] = level
        waiting.clear()

    previous_text = ""
    for block in blocks:
        kind = block["kind"]
        if kind in FLOATS:
            continue
        text = plain(block["html"])
        if kind in ENDS_LIST or TOC_LINE.search(text) or block["id"] in contents:
            settle(0)
            open_items, place = [], None
            continue
        position = positions.get(block["id"])
        if kind == "math" and position and re.match(r"\s*<p>\s*[^\\\s]", block["html"]):
            kind = "paragraph"  # a sentence or a list item with formulas in it
        if kind == "math" or (kind == "code" and not position):
            if open_items:
                waiting.append(block["id"])
                if previous_text.rstrip().endswith((":", ",")):
                    settle(open_items[-1]["level"] + 1)
            continue
        box = (block.get("source_refs") or [{}])[0].get("bbox")
        if not position:
            if kind == "list_item" and box:
                same = [n for n, item in enumerate(open_items) if abs(item["marker"] - box[0]) < 8]
                if same:  # the next item of an open list
                    del open_items[same[-1] + 1:]
                    settle(open_items[-1]["level"] + 1)
            elif open_items:
                waiting.append(block["id"])
            continue
        x, line_x, before, later = position
        here = (block["source_page"], two_columns and x > width / 2 - 15)
        if place and here != place and open_items:
            old, new = (margin.get((page % 2, column)) for page, column in (place, here))
            if here[0] - place[0] > 1 or old is None or new is None:
                open_items = []
            else:
                # facing pages may have other margins; the usual edges are an estimate, so a
                # block that lines up with an open item without the shift takes no shift
                edge = "marker" if kind == "list_item" or MARKER.match(text) or before else "text"
                def lines_up(shift):
                    return any(abs(item[edge] + shift - line_x) <= 4 for item in open_items)
                if lines_up(new - old) or not lines_up(0):
                    for item in open_items:
                        item["marker"] += new - old
                        item["text"] += new - old
        place = here
        lettered = kind == "paragraph" and (MARKER.match(text) or PRINTED_MARKER.match(before))
        if kind == "list_item" or lettered:
            marker = line_x
            if kind == "list_item" and not before and box and not MARKER.match(text) and 4 < x - box[0] <= 40:
                marker = box[0]  # the bullet is drawn, or in a font without Unicode
            elif kind == "list_item" and not before and not MARKER.match(text):
                # no marker in the text layer of a scan: an item whose text lines up is a sibling
                marker = next((item["marker"] for item in open_items if abs(item["text"] - x) <= 5), marker)
            elif kind == "list_item" and before:
                # a check mark printed before the bullets of some items: the texts line up
                marker = next((item["marker"] for item in open_items
                               if abs(item["text"] - x) <= 3 and abs(item["marker"] - marker) <= 40), marker)
            body = later[0] if later and 0 <= later[0] - marker <= 60 else x if x > marker + 4 else marker + 18
            if waiting:  # between two items of a list: part of the item before
                settle(open_items[-1]["level"] + 1 if open_items and marker >= open_items[0]["marker"] - 6 else 0)
            while open_items and open_items[-1]["marker"] > marker - 8:
                open_items.pop()
            if open_items and marker - open_items[-1]["marker"] > 60:
                open_items = []  # a table column or another list, not a nested item
            level = open_items[-1]["level"] + 1 if open_items else 0
            if kind == "list_item" and isinstance(block.get("depth"), int):
                level = max(level, block["depth"])
            level = min(level, MAX_LEVEL)
            result[block["id"]] = level
            open_items.append({"marker": marker, "text": body, "level": level})
            previous_text = text
            continue
        if not open_items:
            settle(0)
            continue
        if kind in {"paragraph", "note"} and CAPTION.match(text):
            continue
        left = statistics.median_high(later) if later else line_x
        if not later and first_line:
            usual = margin.get((here[0] % 2, here[1]))
            if usual is not None and abs(left - usual - first_line) <= 5:
                left = usual
        while open_items and left < open_items[-1]["marker"] + 6:
            open_items.pop()
        level = 0
        beyond = left - open_items[-1]["text"] if open_items else 0
        if open_items and (kind == "code" or beyond <= 60):
            # text set in further than the item's own text (a value, an example) goes one level deeper
            level = min(open_items[-1]["level"] + (2 if kind != "code" and beyond > 30 else 1), MAX_LEVEL)
            result[block["id"]] = level
        settle(level)
        previous_text = text
    settle(0)
    return result


def apply_levels(document, found):
    changed = []
    for block in document["contents"]:
        level = found.get(block["id"], 0)
        if block["kind"] == "list_item":
            if block["id"] in found and isinstance(block.get("depth", 0), int) and block.get("depth", 0) < level:
                changed.append((block["id"], "depth", block.get("depth", 0), level))
                block["depth"] = level
        elif block.get("indent", 0) != level:
            changed.append((block["id"], "indent", block.get("indent", 0), level))
            if level:
                block["indent"] = level
            else:
                del block["indent"]
    return changed


def process(stem, apply, pdf_dirs):
    path = ROOT / "data" / (stem + "-trans.json")
    document = json.loads(path.read_text())
    if document.get("source_format") != "pdf":
        return stem, "html", []
    pdf = next((Path(d) / (stem + ".pdf") for d in pdf_dirs if (Path(d) / (stem + ".pdf")).exists()), None)
    positions, width = measure(document, pdf) if pdf else stored_boxes(document)
    changed = apply_levels(document, levels(document, positions, width))
    if apply and changed:
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
    return stem, "pdf" if pdf else "boxes", changed


def main():
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("stems", nargs="*", help="document stems such as sp800-144 (default: all)")
    cli.add_argument("--apply", action="store_true")
    cli.add_argument("--pdf-dir", action="append", default=[], help="another folder with the source PDFs")
    cli.add_argument("--report", type=Path)
    args = cli.parse_args()
    stems = args.stems or sorted((Path(p).name[:-11] for p in glob.glob(str(ROOT / "data/*-trans.json"))),
                                 key=lambda s: -(ROOT / "data" / (s + "-trans.json")).stat().st_size)
    report, total = {}, Counter()
    with ProcessPoolExecutor(min(10, os.cpu_count() or 1)) as pool:
        jobs = [pool.submit(process, stem, args.apply, [ROOT / "data"] + args.pdf_dir) for stem in stems]
        for job in jobs:
            stem, source, changed = job.result()
            total["measured in " + source] += 1
            total["documents changed"] += bool(changed)
            total.update(field for _, field, _, _ in changed)
            if changed:
                report[stem] = {"source": source, "changed": changed}
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(total, ensure_ascii=False))


if __name__ == "__main__":
    main()

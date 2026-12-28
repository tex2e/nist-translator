"""The marker shown in front of a list item.

Many items keep their printed number in the text ("1. Scope", "(a) Local") while the record
says "unordered", or carry the number both in ``ordinal`` and in the text. The page then showed
"• 1. Scope" or "1. 1. Scope". The printed number becomes the marker and is taken out of the
displayed text (display only; the data is unchanged).
"""
import html
import re
import unicodedata
from collections import Counter

LABEL = (r"[(（]?(?:\d{1,3}(?:\.\d{1,3})*|[A-Za-z]|[ivxl]{2,6}|[IVXL]{2,6})[.)．）]"
         r"|\d{1,3}(?:\.\d{1,3}){1,4}|\[\d{1,3}\]")
BULLET = r"[•●▪■◦○‣➢□\-–—]|o"
# the marker at the very start, also inside <strong> or <em>
START = re.compile(r"(?P<open>\s*(?:<(?:strong|em|b|i|u|span|p)(?:\s[^>]*)?>\s*)*)"
                   r"(?P<marker>%s|%s)"
                   r"(?P<close>(?:</(?:strong|em|b|i|u|span)>)*)(?P<space>(?:\s|&nbsp;|\u3000)+|(?<=[)）]))"
                   r"(?=\S)" % (LABEL, BULLET))
EMPTY_TAG = re.compile(r"<(strong|em|b|i|u|span)(?:\s[^>]*)?>\s*</\1>\s*")
UNIT = re.compile(r"(?:[kKMGT]?(?:Hz|B|bps|bit)|[kKMGT]?i?B/s|million|billion|percent|%|[Vv]olts?|to|and|or|x|×)\b")


def _split(markup):
    """(marker, markup without it), or (None, markup)"""
    match = START.match(markup)
    if not match:
        return None, markup
    marker = unicodedata.normalize("NFKC", match["marker"])
    rest = match["open"] + match["close"] + markup[match.end():]
    following = html.unescape(re.sub(r"<[^>]+>", "", markup[match.end():])).lstrip()
    if re.fullmatch(r"\d+(?:\.\d+)+", marker):
        # a section number, not a quantity ("1.4 GHz") or an address ("192.168.0.1")
        if (any(len(part) > 2 for part in marker.split(".")) or UNIT.match(following)
                or not following[:1].isalpha()):
            return None, markup
    return marker, EMPTY_TAG.sub("", rest, count=1) if match["close"] else rest


def _bare(marker):
    return marker.strip("()[].").lower()


def name_initials(blocks, reach=12):
    """Ids of the list items that start with an initial ("P. Doyle and J. Lane"), not a label:
    no list item nearby carries the letter before or after it."""
    letters, roman = {}, set()
    for index, block in enumerate(blocks):
        if block["kind"] == "list_item":
            marker = _split(block["html"])[0]
            if marker and re.fullmatch(r"[A-Z]\.", marker):
                letters[index] = ord(marker[0])
            elif marker and re.fullmatch(r"[IVXL]{2,6}\.", marker):
                roman.add(index)
    initials = set()
    for index, letter in letters.items():
        around = range(index - reach, index + reach + 1)
        label = (chr(letter) in "AQ"  # the first label, or question and answer
                 or any(abs(letters.get(near, 0) - letter) == 1 for near in around)
                 or (chr(letter) in "IVX" and any(near in roman for near in around)))
        if not label:
            initials.add(blocks[index]["id"])
    return initials


def list_marker(block, initials=()):
    """(marker, English markup, Japanese markup) as shown on the page"""
    english, japanese = block["html"], block.get("html_ja") or ""
    ordinal = str(block.get("ordinal") or "").strip()
    printed, rest = _split(english)
    printed_ja, rest_ja = _split(japanese)
    if block.get("ordered") and ordinal:
        # "2." or "(a)" already carry their punctuation; "2" and "ii" get a period
        marker = ordinal if ordinal[-1] in ".)]" else ordinal + "."
        if printed and _bare(printed) == _bare(ordinal):
            marker, english = printed, rest
        if printed_ja and _bare(printed_ja) == _bare(ordinal):
            japanese = rest_ja
        return marker, english, japanese
    if block.get("id") in initials:
        return "•", english, japanese
    is_bullet = printed is not None and re.fullmatch(BULLET, printed)
    if is_bullet:
        english = rest
    if printed_ja and re.fullmatch(BULLET, printed_ja):
        japanese, printed_ja = rest_ja, None
    if printed is None or is_bullet:
        # filled and open circles can be symbols of a legend (IR 7056)
        return printed if printed in ("●", "○") else "•", english, japanese
    if printed_ja and _bare(printed_ja) != _bare(printed):
        return "•", english, japanese  # the two sides disagree: leave the text as it is
    return printed, rest, rest_ja if printed_ja else japanese


ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50}
# "(7) AUDIT RECORD REVIEW | PERMITTED ACTIONS ...": the title of a control enhancement
CONTROL_TITLE = re.compile(r"[^a-z|]{4,}\|")


def _places(marker):
    """[(style, number)] of a label; "i." and "v." are both a letter and a roman numeral."""
    core, style = marker.strip("()[]."), re.sub(r"[A-Za-z0-9]+", "#", marker)
    if "." in core:
        return []
    if core.isdigit():
        return [("1" + style, int(core))]
    case, found = "A" if core.isupper() else "a", []
    if len(core) == 1:
        found.append((case + style, ord(core)))
    if re.fullmatch(r"[ivxl]+", core.lower()):
        values = [ROMAN[c] for c in core.lower()]
        found.append((case + "roman" + style, sum(-v if v < max(values[n:]) else v for n, v in enumerate(values))))
    return found


def list_paragraphs(blocks, reach=40):
    """{id: depth} of the paragraphs that are items of a list ("d. ..." after the items a. to c.).

    The extraction left some items of a list as paragraphs. A paragraph counts as an item when
    its label continues the labels around it, up to the next heading, and that run contains a
    list item or stands directly next to one (an item with a nested list). Numbered references
    and titles of control enhancements are only taken when a list item is in the run. Section
    numbers ("6.3 Tangential Equipment") are never taken: those paragraphs are lost headings.
    """
    runs, last = [], {}  # last: style -> (number, index, run)
    for index, block in enumerate(blocks):
        if block["kind"] == "heading":
            last = {}
        if block["kind"] not in {"list_item", "paragraph"}:
            continue
        marker = _split(block["html"])[0]
        if block["kind"] == "list_item" and block.get("ordered") and block.get("ordinal"):
            marker = str(block["ordinal"])
            marker = marker if marker[-1] in ".)]" else marker + "."
        if not marker or re.fullmatch(BULLET, marker):
            continue
        for style, number in _places(marker):
            before = last.get(style)
            if before and before[0] + 1 == number and index - before[1] <= reach:
                run = before[2]
            else:
                run = []
                runs.append(run)
            run.append(index)
            last[style] = (number, index, run)
    def level(index):
        return blocks[index].get("depth" if blocks[index]["kind"] == "list_item" else "indent") or 0

    def neighbours(index):
        return [near for near in (index - 1, index + 1)
                if 0 <= near < len(blocks) and blocks[near]["kind"] == "list_item"]

    found = {}
    for run in sorted(runs, key=len):  # the longer run decides for a label that is in two
        paragraphs = [index for index in run if blocks[index]["kind"] == "paragraph"]
        texts = [html.unescape(re.sub(r"<[^>]+>", "", blocks[index]["html"])).strip() for index in run]
        if len(run) == 1:
            # a list of one item ("a. ..."), set in or with a nested list
            if not paragraphs or not re.match(r"\(?[a-z][.)]", texts[0]) or not any(
                    level(run[0]) or level(near) for near in neighbours(run[0])):
                continue
        elif len(paragraphs) == len(run):
            if any(text[0] == "[" or CONTROL_TITLE.match(text.split(None, 1)[-1]) for text in texts):
                continue
            if not any(neighbours(index) for index in run):
                continue
        # the items of one run are printed at one level; the measured levels differ now and then
        levels = Counter(level(index) for index in run if blocks[index]["kind"] == "list_item") or Counter(
            level(index) for index in run)
        depth = levels.most_common(1)[0][0]
        for index in paragraphs:
            if list_marker(blocks[index])[0] != "•":  # the two languages agree on the label
                found[blocks[index]["id"]] = depth
    # a printed bullet in the text, next to a list item or to another such paragraph
    for order in (range(len(blocks)), range(len(blocks) - 1, -1, -1)):
        beside = False
        for index in order:
            block = blocks[index]
            bullet = block["kind"] == "paragraph" and re.fullmatch(BULLET, _split(block["html"])[0] or "")
            if bullet and beside:
                found[block["id"]] = level(index)
            beside = block["kind"] == "list_item" or bool(bullet and beside)
    return found

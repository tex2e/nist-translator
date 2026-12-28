"""The marker shown in front of a list item.

Many items keep their printed number in the text ("1. Scope", "(a) Local") while the record
says "unordered", or carry the number both in ``ordinal`` and in the text. The page then showed
"• 1. Scope" or "1. 1. Scope". The printed number becomes the marker and is taken out of the
displayed text (display only; the data is unchanged).
"""
import html
import re
import unicodedata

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

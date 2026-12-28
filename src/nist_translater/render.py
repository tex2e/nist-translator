"""Generate the static side-by-side reading page."""

from datetime import datetime
import html
import re

from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from .translation import audit_translations
from .source_quality import assert_publishable_source
from .list_markers import list_marker, list_paragraphs, name_initials
from .footnotes import gather_footnotes, link_footnotes, split_footnotes


PDF_URL = "https://doi.org/10.6028/NIST.SP.800-63b-4"
# Pictures the site does not reproduce: (English label, Japanese label, reason).
OFFICIAL_MARKS = {
    "nist_logo": ("NIST logo", "NIST のロゴ", "公的な標章のため"),
    "doc_seal": ("U.S. Department of Commerce seal", "米国商務省の紋章", "公的な標章のため"),
    "contains_nist_logo": ("Figure that shows the NIST logo", "NIST のロゴが写っている図",
                           "公的な標章のため"),
    "contains_us_seal": ("Figure that shows the Great Seal of the United States", "米国の国章が写っている図",
                         "公的な標章のため"),
    "contains_official_mark": ("Figure that shows government marks or flags", "政府の標章が写っている図",
                               "公的な標章のため"),
    "person_photo": ("Photograph of people", "人物の写真", "人物が写っているため"),
    "other_logo": ("Logo of an organization or program", "組織・プログラムのロゴ", "ロゴのため"),
    "decorative": ("Decorative picture", "装飾の画像", "本文を読むのに必要のない装飾のため"),
    "third_party_image": ("Image from a third party", "第三者の画像", "第三者の著作物のため"),
}


LONG_TOKEN = __import__("re").compile(r"\S{25,}")


def _png_size(path):
    """(width, height) of a PNG file, or None."""
    try:
        with open(path, "rb") as file:
            head = file.read(24)
    except OSError:
        return None
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def with_image_size(tag, site_dir):
    """An <img> tag with width and height of its PNG, unless it has them already."""
    if re.search(r"\b(?:width|height)=", tag):
        return tag
    source = re.search(r'\bsrc="([^"]+)"', tag)
    size = source and not re.match(r"[a-z]+:", source.group(1)) and _png_size(site_dir / source.group(1))
    if not size:
        return tag
    return tag[:-1].rstrip("/ ") + ' width="%d" height="%d">' % size


def printed_width(block, site_dir):
    """CSS px width of a figure as printed in the PDF at 100% zoom (72 pt = 96 px), or None.

    A figure rebuilt from text pieces has one bbox per piece, so the figure is their
    union on each page. On a landscape page the bbox is in the unrotated page's
    coordinates, so its width and height are swapped against the image.
    """
    pages = {}
    for ref in block.get("source_refs") or []:
        if ref.get("bbox"):
            x0, y0, x1, y1 = ref["bbox"]
            box = pages.setdefault(ref.get("page"), [x0, y0, x1, y1])
            box[:] = [min(box[0], x0), min(box[1], y0), max(box[2], x1), max(box[3], y1)]
    if not pages:
        return None
    box_width, box_height = max(((b[2] - b[0], b[3] - b[1]) for b in pages.values()),
                                key=lambda size: size[0] * size[1])
    if box_width <= 0 or box_height <= 0:
        return None
    sources = re.findall(r'<img[^>]*\bsrc="([^"]+)"', block["html"])
    size = _png_size(site_dir / sources[0]) if len(sources) == 1 else None
    if size:
        image_aspect, box_aspect = size[0] / size[1], box_width / box_height
        # the image matches the swapped bbox better than the bbox itself
        if abs(image_aspect * box_aspect - 1) < abs(image_aspect / box_aspect - 1):
            box_width = box_height
    return round(box_width * 96 / 72)


def table_break_points(markup):
    """Let long URL-like strings in table cells wrap after "/" and before ".", "_", "?", "&", "=".

    Only <wbr> (an invisible line-break opportunity) is added, so the text is unchanged.
    Without it a single URL makes its column as wide as the whole URL and the table scrolls.
    """
    import re
    if "<table" not in markup:
        return markup
    soup = BeautifulSoup(markup, "html.parser")
    changed = False
    for cell in soup.find_all(["td", "th"]):
        for text in list(cell.find_all(string=True)):
            if text.find_parent(["code", "pre", "script", "math", "annotation"]) or "\\" in text:
                continue
            if not LONG_TOKEN.search(text) or not re.search(r"[/._]", text):
                continue
            parts = re.split(r"(\S{25,})", str(text))
            pieces = []
            for index, part in enumerate(parts):
                if index % 2 and re.search(r"[/._]", part):
                    for chunk in re.split(r"(?<=/)|(?=[._?&=])", part):
                        if chunk:
                            pieces.extend([chunk, soup.new_tag("wbr")])
                    pieces.pop()
                elif part:
                    pieces.append(part)
            for piece in pieces:
                text.insert_before(piece)
            text.extract()
            changed = True
    return str(soup) if changed else markup


SECTION_NUMBER = __import__("re").compile(
    r"^\s*(?:(?:Appendix|Annex|Chapter|Section|Part)\s+)?([A-Z]|\d{1,2})((?:\.\d{1,3})*)\.?(?=\s|$|[:.])")


def heading_text(markup):
    """Plain heading text for the table of contents (inline TeX shown without its delimiters)."""
    soup = BeautifulSoup(markup or "", "html.parser")
    for line_break in soup.find_all("br"):
        line_break.replace_with(" ")
    # 文字列をそのままつなぐ（強調などのタグの前後に空白を足さない。日本語の見出しに余分な空白が入っていた）
    text = re.sub(r"\s+", " ", soup.get_text())
    return re.sub(r"\\[()\[\]]", "", text).strip()


def toc_entries(headings):
    """Table-of-contents entries with a depth taken from the printed section number.

    Heading levels in the data differ between documents (FIPS 203 has "1." and "1.1" at the
    same level), so "3" is depth 1, "3.1" depth 2 and "A.1" depth 2. A heading without a
    number is depth 1 before the first numbered heading (front matter) and otherwise one
    step below the numbered heading before it.
    """
    entries, last = [], None
    for heading in headings:
        if not heading["text"]:
            continue
        match = SECTION_NUMBER.match(heading["text"])
        # a lone capital letter counts only as an appendix label ("A", "A.1", "Appendix B")
        if match and match.group(1).isalpha() and not match.group(2) and not \
                heading["text"].lstrip().lower().startswith(("appendix", "annex")):
            match = None
        if match:
            depth = 1 + match.group(2).count(".")
            last = depth
        else:
            depth = 1 if last is None else min(last + 1, 4)
        entries.append(dict(heading, depth=min(depth, 4)))
    return entries


def asset_version():
    """Short hash of the site's CSS, added to its URL so browsers fetch a changed file."""
    import hashlib
    from pathlib import Path
    static = Path(__file__).resolve().parents[2] / "static"
    digest = hashlib.sha256()
    for name in ("style.css", "header.css"):
        digest.update((static / name).read_bytes())
    return digest.hexdigest()[:10]


def build_site(document, meta, template_path, output_path):
    assert_publishable_source(document)
    audit_translations(document)
    math_groups = document.get("math_groups", [])
    math_by_member = {
        member: group
        for group in math_groups
        for member in group["members"]
    }
    content_by_id = {block["id"]: block for block in document["contents"]}
    initials = name_initials(document["contents"])
    list_depths = list_paragraphs([block for block in document["contents"] if block["html"].strip() and not any(
        block.get(key) for key in ("duplicate_artifact_of", "math_duplicate_of", "page_furniture",
                                   "figure_text_of", "third_party_excerpt"))
        and block["id"] not in math_by_member])
    visible = []
    stale = 0
    headings = []
    for block in document["contents"]:
        if (block.get("duplicate_artifact_of") or block.get("math_duplicate_of") or
                block.get("page_furniture")):
            continue
        math_group = math_by_member.get(block["id"])
        if math_group:
            if block["id"] != math_group["members"][0]:
                continue
            members = [content_by_id[key] for key in math_group["members"]]
            pages = sorted({item["source_page"] for item in members})
            item = dict(block)
            item["kind"] = "math"
            item["html_ja"] = math_group.get("tex_ja", math_group["tex"])
            # Group formulas/prefixes can differ from individual member text.
            # audit_translations validates the explicit group review hash.
            item["status"] = "reviewed" if math_group.get("status") == "reviewed" else "draft"
            item["extraction_status"] = (
                "needs_review" if any(part.get("extraction_status") == "needs_review"
                                      for part in members) else "verified"
            )
            prefix_en = math_group.get("prefix_html", "")
            prefix_ja = math_group.get("prefix_html_ja", "")
            item["english_html"] = Markup(
                prefix_en + '<div class="math-content">'
                + html.escape(math_group["tex"]) + "</div>"
            )
            item["japanese_html"] = Markup(
                prefix_ja + '<div class="math-content">'
                + html.escape(math_group.get("tex_ja", math_group["tex"])) + "</div>"
            )
            item["source_page"] = pages[0]
            item["source_page_end"] = pages[-1]
            if document.get("source_format") == "pdf":
                item["source_page_url"] = document["source_url"] + "#page=%d" % pages[0]
            visible.append(item)
            if item["extraction_status"] == "needs_review":
                item["extraction_pending"] = True
            continue
        excerpt = block.get("third_party_excerpt")
        if excerpt:
            # Text another party owns, reprinted by NIST with permission: the data keeps
            # no text, and the page shows a note that points to the original page.
            if visible and visible[-1].get("third_party_excerpt") == excerpt:
                continue  # one note for a withheld run of the same section
            item = dict(block)
            item["english_html"] = Markup(
                '<span class="withheld-mark">[Excerpt from %s, © %s — not reproduced on this unofficial site]</span>'
                % (html.escape(excerpt["source"]), html.escape(excerpt["holder"])))
            item["html_ja"] = "［%s からの引用。第三者（%s）の著作物のため、この非公式サイトには掲載していません。原本 PDF を参照してください。］" % (
                excerpt["source"], excerpt["holder"])
            item["japanese_html"] = Markup(html.escape(item["html_ja"]))
            item["status"] = "source_only"
            if document.get("source_format") == "pdf" and block.get("source_page"):
                item["source_page_url"] = document["source_url"] + "#page=%d" % block["source_page"]
            visible.append(item)
            continue
        # Empty extraction records have no source content to pair. Showing
        # "translation pending" for them creates misleading blank rows.
        if not block["html"].strip():
            continue
        item = dict(block)
        item["english_html"] = Markup(table_break_points(block["html"]))
        is_item = block["kind"] == "list_item" or block["id"] in list_depths
        if is_item:
            item["list_marker"], english, japanese = list_marker(block, initials)
            item["english_html"] = Markup(table_break_points(english))
        item["japanese_html"] = Markup(table_break_points(
            japanese if is_item else block["html_ja"]))
        # An unverified table is shown as the image of the original; its
        # extracted text is offered below as an unchecked reference.
        if (block["kind"] == "table" and block.get("source_image") and
                block.get("extraction_status") == "needs_review" and not block.get("official_mark")):
            item["image_authoritative"] = True
        if block.get("official_mark"):
            # An unofficial translation must not display protected official marks.
            name_en, name_ja, reason = OFFICIAL_MARKS[block["official_mark"]]
            sources = [image.get("src", "") for image in
                       BeautifulSoup(block["html"], "html.parser").find_all("img")]
            for source in sources + [block.get("source_image") or ""]:
                published = output_path.parent / source
                if source and published.is_file():
                    published.unlink()  # a re-extraction may have written it again
            item["source_image"] = None  # a crop of the original that shows the mark
            if block["kind"] != "figure":
                # A photo or seal extracted as a table or text: show the same note as a
                # withheld figure, never the extracted text around it.
                item["kind"] = "figure"
                item["status"] = "source_only"
            if item["kind"] == "figure":
                item["english_html"] = Markup(
                    '<span class="withheld-mark">[%s — not reproduced on this unofficial site]</span>'
                    % name_en)
                described = BeautifulSoup(block["html_ja"] or "", "html.parser").find("img")
                item["figure_description"] = (
                    (described.get("alt", "") + " " if described and
                     block["official_mark"] not in {"nist_logo", "doc_seal"} else "") +
                    "［%s。%s、この非公式サイトには掲載していません。原本 PDF を参照してください。］" % (name_ja, reason))
        elif block["kind"] == "figure" and block["html_ja"]:
            translated_figure = BeautifulSoup(block["html_ja"], "html.parser").find("img")
            item["figure_description"] = translated_figure.get("alt", "") if translated_figure else ""
        if block["kind"] == "figure":
            width = printed_width(block, output_path.parent)
            if width:
                item["figure_max_width"] = width
        if document.get("source_format") == "pdf" and block.get("source_page"):
            item["source_page_url"] = document["source_url"] + "#page=%d" % block["source_page"]
        if block["status"] == "stale":
            item["html_ja"] = ""
            item["status"] = "stale"
            stale += 1
        elif block["status"] == "source_only":
            item["html_ja"] = ""
            item["status"] = "source_only"
        elif not block["html_ja"]:
            item["html_ja"] = ""
            item["status"] = "missing"
        visible.append(item)
        if block["kind"] == "heading":
            headings.append({"id": block["id"], "text": heading_text(block["html"]),
                             "text_ja": heading_text(item["html_ja"] or block["html"]),
                             "level": block["level"]})

    # Footnotes: one row per note, linked both ways, shown at the end of the referring section.
    visible = split_footnotes(visible)
    link_footnotes(visible)
    visible = gather_footnotes(visible)

    # The original's printed table of contents: each line links to its heading, indented by
    # section depth, without the page number (display only; the data is unchanged).
    from .printed_toc import is_toc_title, printed_toc
    printed_toc_lines = printed_toc(visible)
    for index, item in enumerate(visible):
        # "Contents", "List of Figures" extracted as a paragraph: shown like a heading
        if item["kind"] != "heading" and is_toc_title(visible, index):
            item["toc_title"] = True
    for item in visible:
        line = printed_toc_lines.get(item["id"])
        if not line:
            continue
        entries = line.get("entries") or [line]
        # the line below is the whole text with its section number: no second marker
        if item["kind"] == "list_item" and (item["list_marker"] == "•" or item["english_html"] != item["html"]):
            item["list_marker"] = ""
        # one entry: the row is indented; several entries in one block: each line is indented
        item["toc_depth"] = line["depth"] if len(entries) == 1 else "multi"
        for side, field in (("english_html", "en"), ("japanese_html", "ja")):
            if side == "japanese_html" and not item.get("html_ja"):
                continue
            parts = []
            for entry in entries:
                body = html.escape(entry[field] or entry["en"])
                depth = "" if len(entries) == 1 else " ptoc-line ptoc-line-depth-%d" % entry["depth"]
                parts.append('<a class="ptoc-link%s" href="#%s">%s</a>' % (depth, html.escape(entry["target"]), body)
                             if entry["target"] else '<span class="ptoc-text%s">%s</span>' % (depth, body))
            item[side] = Markup("".join(parts))
    # items of a list that the extraction left as paragraphs, except lines of the printed contents
    for item in visible:
        if item["id"] in list_depths and item["kind"] == "paragraph" and not item.get("toc_depth"):
            item["kind"], item["depth"] = "list_item", list_depths[item["id"]]

    env = Environment(
        loader=FileSystemLoader(str(template_path.parent)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    fetched_at = meta.get("fetched_at")
    if fetched_at:
        fetched_at = datetime.fromisoformat(fetched_at).strftime("%Y-%m-%d")
    page = env.get_template(template_path.name).render(
        title=document["title"]["text"], title_ja=document["title"].get("html_ja", ""),
        number=document.get("number", "SP 800-63B-4"),
        subtitle=document.get("subtitle", "Authentication & Authenticator Management"),
        subtitle_ja=document.get("subtitle_ja", ""),
        description=document.get("description", "SP 800-63B の英文と日本語訳を段落ごとに並べた閲覧用ページです。"),
        source_url=document["source_url"], pdf_url=document.get("pdf_url", PDF_URL),
        orig_url=document.get("orig_url") or document.get("pdf_url", PDF_URL),
        release_date=document.get("release_date", ""),
        summary=document.get("summary") or [],
        source_format=document.get("source_format", "html"),
        series=document.get("series", "Digital Identity Guidelines · Revision 4"),
        included_pages=document.get("included_pages", []),
        extraction_partial=document.get("extraction_partial", False),
        extraction_pending=sum(block.get("extraction_status") == "needs_review" and
                               not block.get("image_authoritative") and not block.get("official_mark") and
                               not block.get("third_party_excerpt")
                               for block in visible),
        extraction_warnings=document.get("extraction_warnings", []),
        has_math=bool(math_groups) or any(
            block.get("kind") == "math" or "data-tex=" in block.get("html", "") or
            "\\(" in block.get("html", "") or "\\[" in block.get("html", "")
            for block in document["contents"]),
        home_url=document.get("home_url", "index.html"),
        math_preservation=document.get("math_preservation"),
        math_pending=sum(block.get("kind") == "math" and
                         not any(block.get(key) for key in ("math_duplicate_of", "duplicate_artifact_of",
                                                            "page_furniture", "figure_text_of")) and
                         (block.get("extraction_status") == "needs_review" or
                          block.get("status") != "reviewed")
                         for block in document["contents"]),
        fetched_at=fetched_at or "", headings=headings, toc=toc_entries(headings), asset_version=asset_version(),
        blocks=visible, stale=stale,
    )
    # 図は表示位置に近づいてから読み込む（図の多い資料で、開いた直後にすべての画像を取りに行かないように）
    page = re.sub(r"<img(?![^>]*\bloading=)", '<img loading="lazy" decoding="async"', page)
    # 画像の縦横を書いておき、読み込み前から場所を確保する（ページ内リンクの着地点がずれないように）
    page = re.sub(r"<img\b[^>]*>", lambda match: with_image_size(match.group(0), output_path.parent), page)
    output_path.write_text(page, encoding="utf-8")

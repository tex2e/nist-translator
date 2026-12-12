"""Build the site's top page: one searchable list of the translations."""

import json
import re
from html import escape
from pathlib import Path
from string import Template


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path("html/index.html")


PAGE = Template((ROOT / "templates/index.html").read_text(encoding="utf-8"))
# Series that join the list once they have a page: (series, label, CSRC list)
OPTIONAL_SERIES = (("ir", "IR", "ir"), ("cswp", "CSWP", "cswp"), ("sp1800", "SP 1800", "sp1800"))


def _format_number(value):
    return format(int(value), ",")


def _natural(text):
    """Sort key text: "SP 800-53 Rev. 5" before "SP 800-53A", numbers compared by value."""
    return "".join("%06d" % int(part) if part.isdigit() else part.lower()
                   for part in re.split(r"(\d+)", text))


def _render_row(entry):
    """One row of the list: number, English and Japanese titles, publication date."""
    esc = lambda value: escape(str(value or ""), quote=True)
    href = esc(entry["href"])
    withdrawn = '<span class="tag">廃止</span>' if entry["withdrawn"] else ""
    title_ja = '<span class="ja" lang="ja">%s</span>' % esc(entry["title_ja"]) if entry["title_ja"] else ""
    date = entry["date"]
    return (
        '<tr data-series="%s" data-withdrawn="%s" data-order="%s" data-date="%s" data-search="%s">'
        '<td class="number"><a href="%s">%s</a></td>'
        '<td class="title"><a href="%s" tabindex="-1"><span class="en" lang="en">%s%s</span>%s</a></td>'
        '<td class="date">%s</td>'
        '</tr>'
    ) % (
        entry["series"], "1" if entry["withdrawn"] else "0", esc(entry["order"]), esc(date),
        esc(" ".join((entry["number"], entry["title"], entry["title_ja"], entry["summary"]))),
        href, esc(entry["number"]), href, esc(entry["title"]), withdrawn, title_ja,
        '<time datetime="%s">%s</time>' % (esc(date), esc(date)) if date else "—",
    )


def _entries(root):
    """Every document with a page, withdrawn publications included."""
    from .cli import release_date
    from .documents import DOCUMENTS, document_paths
    entries = []
    for key, spec in DOCUMENTS.items():
        paths = document_paths(root, key)
        if not paths["html"].is_file():
            continue
        # the Japanese title shown in the page's blue panel; a title that is only the number is no title
        title_ja = next((value for value in (spec.get("subtitle_ja"), spec.get("title_ja"))
                         if value and re.search(r"[ぁ-んァ-ヶ一-龥]", value)), "")
        summary = ""
        summary_path = paths["json"].with_name(paths["json"].name.replace("-trans.json", "-summary.json"))
        if summary_path.is_file():
            summary = " ".join(json.loads(summary_path.read_text(encoding="utf-8")).get("summary", []))
        series = spec.get("family") or "sp800"
        entries.append({
            "series": series,
            "number": spec["number"],
            "title": spec["title"],
            "title_ja": title_ja,
            "date": release_date(spec),
            "withdrawn": "廃止" in spec.get("series", ""),
            "href": paths["html"].name,
            "summary": summary,
            # tie-break for equal dates: SP 800, FIPS, IR, CSWP, SP 1800, then by number
            "order": {"sp800": "1 ", "fips": "2 ", "ir": "3 ", "cswp": "4 ", "sp1800": "5 "}[series]
            + _natural(spec["number"]),
        })
    # newest first; undated last
    entries.sort(key=lambda entry: entry["order"])
    return sorted(entries, key=lambda entry: entry["date"] or "", reverse=True)


def _asset_version():
    from .render import asset_version
    return asset_version()


def build_translation_index(root=ROOT):
    root = Path(root).resolve()
    entries = _entries(root)
    sp_total = sum(entry["series"] == "sp800" for entry in entries)
    fips_total = sum(entry["series"] == "fips" for entry in entries)
    optional = [(series, label, page, sum(entry["series"] == series for entry in entries))
                for series, label, page in OPTIONAL_SERIES]
    optional = [item for item in optional if item[3]]
    names = "・".join(["SP 800", "FIPS"] + [label for _, label, _, _ in optional])
    html = PAGE.substitute(
        site_header=(Path(__file__).resolve().parents[2] / "templates" / "header.html").read_text(encoding="utf-8"),
        asset_version=_asset_version(),
        theme_init=(Path(__file__).resolve().parents[2] / "templates" / "theme-init.html").read_text(encoding="utf-8"),
        all_total=_format_number(len(entries)),
        sp_total=_format_number(sp_total),
        fips_total=_format_number(fips_total),
        series_names=names,
        series_names_long=names.replace("SP 800", "NIST SP 800"),
        optional_buttons="".join(
            '<input type="radio" name="series" id="series-%s" value="%s"><label for="series-%s">%s '
            '<span class="n">%s</span></label>' % (series, series, series, label, _format_number(total))
            for series, label, _, total in optional),
        optional_footer="".join('・<a href="https://csrc.nist.gov/publications/%s">CSRC %s</a>'
                                % (page, "NIST IR" if series == "ir" else label)
                                for series, label, page, _ in optional),
        rows="\n".join(_render_row(entry) for entry in entries),
    )
    output_path = root / OUTPUT
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")
    return output_path


if __name__ == "__main__":
    output = build_translation_index()
    print("Built", output)

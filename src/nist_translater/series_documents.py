"""Publications added through data/{cswp,sp1800,fips}-final-catalog.json.

scripts/check_nist_updates.py --register gives a publication "stem" and "pdf_url" in the catalog.
Keys and file stems are that stem (cswp-36e, sp1800-45, fips-206). FIPS publications listed by
hand in fips_documents.py have neither field and are not touched here.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAMILIES = {
    "cswp": {"prefix": "", "series": "NIST Cybersecurity White Paper · PDF 原文抽出"},
    "sp1800": {"prefix": "SP ", "series": "NIST Special Publication 1800 · PDF 原文抽出"},
    "fips": {"prefix": "FIPS ", "series": "Federal Information Processing Standards · PDF 原文抽出"},
}


def series_documents(root=ROOT):
    documents = {}
    for family, config in FAMILIES.items():
        catalog = Path(root) / "data" / (family + "-final-catalog.json")
        if not catalog.is_file():
            continue
        for record in json.loads(catalog.read_text(encoding="utf-8"))["records"]:
            if not (record.get("pdf_url") and record.get("stem")):
                continue
            stem = record["stem"]
            spec = {
                "family": family,
                "number": config["prefix"] + record["number"],
                "title": record["title"],
                "title_ja": "",
                "subtitle_ja": "",
                "slug": stem,
                "file_stem": stem,
                "home_url": "index.html?series=" + family,
                "description": "",
                "source_format": "pdf",
                "source_url": record["pdf_url"],
                "pdf_url": record.get("doi") or record["pdf_url"],
                "catalog_record_url": record["record_url"],
                "release_date": record["release_date"],
                "series": config["series"],
            }
            trans = Path(root) / "data" / (stem + "-trans.json")
            if trans.is_file():
                document = json.loads(trans.read_text(encoding="utf-8"))
                for key in ("title_ja", "subtitle_ja", "description"):
                    if document.get(key):
                        spec[key] = document[key]
            documents[stem] = spec
    return documents

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_nist_updates as updates  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))
from nist_translater.series_documents import series_documents  # noqa: E402


def row(series, number, status, date, path):
    return ('<tr><td>%s</td><td>%s</td><td><a id="pub-title-link-1" href="%s">Title %s</a></td>'
            '<td>%s</td><td>%s</td></tr>' % (series, number, path, number, status, date))


def live(series, stem, date, url):
    return {"series": series, "number": stem, "title": stem, "status": "Final", "release_date": date,
            "record_url": url, "stem": stem}


class CheckNistUpdatesTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "data").mkdir()
        (self.root / "html").mkdir()

    def write_catalog(self, series, records):
        updates.catalog_path(self.root, series).write_text(json.dumps({"record_count": len(records), "records": records}))

    def translate(self, stem):
        (self.root / "data" / (stem + "-trans.json")).write_text("{}")
        (self.root / "html" / (stem + ".html")).write_text("")

    def test_parse_keeps_only_final_rows_of_the_series(self):
        raw = "<table><tr><th>h</th></tr>" + "".join([
            row("SP", "800-221 A", "Final", "11/02/2026", "/pubs/sp/800/221/a/final"),
            row("SP", "800-300", "Draft", "11/02/2026", "/pubs/sp/800/300/ipd"),
            row("SP", "1800-1", "Final", "11/02/2026", "/pubs/sp/1800/1/final"),
        ]) + "</table>"
        records = updates.parse_list("sp800", raw)
        self.assertEqual([r["stem"] for r in records], ["sp800-221a"])
        self.assertEqual(records[0]["release_date"], "2026-11-02")

    def test_parse_reads_cswp_sp1800_and_fips_rows(self):
        def parse(series, *rows):
            raw = "<table><tr><th>h</th></tr>" + "".join(rows) + "</table>"
            return [(r["number"], r["stem"]) for r in updates.parse_list(series, raw)]

        self.assertEqual(parse("cswp", row("CSWP", "36E", "Final", "3/19/2026", "/pubs/cswp/36/e/a-title/final"),
                               row("CSWP", "39upd1", "Final", "6/29/2026", "/pubs/cswp/39/upd1/a-title/final"),
                               row("CSWP", "60", "Draft", "6/29/2026", "/pubs/cswp/60/a-title/ipd")),
                         [("CSWP 36E", "cswp-36e"), ("CSWP 39upd1", "cswp-39upd1")])
        self.assertEqual(parse("sp1800", row("SP", "1800-45", "Final", "6/24/2026", "/pubs/sp/1800/45/final"),
                               row("SP", "800-1", "Final", "6/24/2026", "/pubs/sp/800/1/final")),
                         [("1800-45", "sp1800-45")])
        self.assertEqual(parse("fips", row("FIPS", "180-4", "Final", "8/04/2015", "/pubs/fips/180-4/upd1/final")),
                         [("180-4", "fips-180-4")])

    def test_cswp_comes_before_sp1800_and_after_the_other_series(self):
        def missing(series, stem, date):
            return {"missing": [dict(live(series, stem, date, stem), pending_pr=False)]}
        results = {"sp1800": missing("sp1800", "sp1800-1", "2018-07-27"),
                   "cswp": missing("cswp", "cswp-52", "2026-04-15"),
                   "ir": missing("ir", "ir-9000", "2026-12-01")}
        self.assertEqual(updates.choose_next(results)["stem"], "ir-9000")
        self.assertEqual(updates.choose_next(results, ["ir-9000"])["stem"], "cswp-52")
        self.assertEqual(updates.choose_next(results, ["ir-9000", "cswp-52"])["stem"], "sp1800-1")

    def test_an_empty_list_is_an_error_even_with_an_empty_catalog(self):
        self.write_catalog("cswp", [])
        with self.assertRaises(RuntimeError):
            updates.compare(self.root, "cswp", [])

    def test_a_registered_publication_becomes_a_document(self):
        self.write_catalog("cswp", [])
        record = dict(live("cswp", "cswp-36e", "2026-03-19", "https://csrc.nist.gov/pubs/cswp/36/e/t/final"),
                      number="CSWP 36E")
        details = dict(record, pdf_url="https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.36E.pdf")
        with patch.object(updates, "record_details", return_value=details):
            updates.register(self.root, record)
        spec = series_documents(self.root)["cswp-36e"]
        self.assertEqual((spec["number"], spec["family"], spec["file_stem"]), ("CSWP 36E", "cswp", "cswp-36e"))

    def test_compare_finds_missing_removed_changed_and_excluded(self):
        url = "https://csrc.nist.gov/pubs/ir/%s/final"
        self.write_catalog("ir", [
            {"number": "IR 1", "title": "a", "release_date": "2026-01-01", "record_url": url % 1, "stem": "ir-1"},
            {"number": "IR 2", "title": "b", "release_date": "2026-01-01", "record_url": url % 2, "stem": "ir-2"},
            {"number": "IR 3", "title": "c", "release_date": "2026-01-01", "record_url": url % 3, "stem": "ir-7275r2"},
        ])
        self.translate("ir-1")
        result = updates.compare(self.root, "ir", [
            live("ir", "ir-1", "2026-02-01", url % 1),
            live("ir", "ir-7275r2", "2026-01-01", url % 3),
            live("ir", "ir-4", "2026-03-01", url % 4),
        ], {"ir-4"})
        self.assertEqual(result["translated"], 1)
        self.assertEqual([r["stem"] for r in result["missing"]], ["ir-4"])
        self.assertTrue(result["missing"][0]["pending_pr"])
        self.assertEqual([r["stem"] for r in result["removed"]], ["ir-2"])
        self.assertEqual([r["stem"] for r in result["date_changed"]], ["ir-1"])
        self.assertEqual([r["stem"] for r in result["excluded"]], ["ir-7275r2"])

    def test_excluded_publication_is_not_reported_as_removed(self):
        url = "https://csrc.nist.gov/pubs/ir/7621/r1/final"
        self.write_catalog("ir", [{"number": "IR 7621 Rev. 1", "title": "t", "release_date": "2016-11-03",
                                   "record_url": url, "stem": "ir-7621r1"}])
        self.assertEqual(updates.compare(self.root, "ir", [live("ir", "ir-1", "2026-01-01", "new")])["removed"], [])

    def test_a_short_list_is_an_error_not_a_withdrawal(self):
        self.write_catalog("ir", [{"number": "IR %d" % i, "title": "t", "release_date": "2026-01-01",
                                   "record_url": "u%d" % i, "stem": "ir-%d" % i} for i in range(10)])
        with self.assertRaises(RuntimeError):
            updates.compare(self.root, "ir", [])

    def test_next_is_the_oldest_without_a_pull_request(self):
        def item(stem, date, pending=False):
            return dict(live("ir", stem, date, stem), pending_pr=pending)
        results = {"ir": {"missing": [item("ir-3", "2026-03-01"), item("ir-1", "2026-01-01", True),
                                      item("ir-2", "2026-02-01")]}}
        self.assertEqual(updates.choose_next(results)["stem"], "ir-2")
        self.assertEqual(updates.choose_next(results, ["ir-2"])["stem"], "ir-3")

    def test_existing_catalog_stems_match_the_translated_files(self):
        for series in updates.SERIES:
            catalog = json.loads(updates.catalog_path(ROOT, series).read_text(encoding="utf-8"))["records"]
            for entry in catalog:
                stem = updates.local_stem(series, entry)
                if stem not in updates.EXCLUDED and entry.get("pdf_url", True):
                    self.assertTrue((ROOT / "data" / (stem + "-trans.json")).is_file(), stem)


if __name__ == "__main__":
    unittest.main()

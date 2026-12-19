import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class WithholdMarksTest(unittest.TestCase):
    def run_in_copy(self, entries, *keys):
        """Run withhold_marks.py on a scratch copy of the repo layout; return each document's marks."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "scripts").mkdir()
            shutil.copy(ROOT / "scripts" / "withhold_marks.py", tmp / "scripts")
            (tmp / "data").mkdir()
            (tmp / "html").mkdir()
            for key, mark in (("doc-a", None), ("doc-b", "person_photo")):
                block = {"id": "pdf-p0001-b0001", "kind": "figure", "html": '<img src="assets/x.png">'}
                if mark:
                    block["official_mark"] = mark
                (tmp / "data" / (key + "-trans.json")).write_text(
                    json.dumps({"contents": [block]}, ensure_ascii=False, indent=2) + "\n")
            listing = tmp / "marks.json"
            listing.write_text(json.dumps(entries))
            subprocess.run([sys.executable, "-I", str(tmp / "scripts" / "withhold_marks.py"), str(listing), *keys],
                           check=True, capture_output=True)
            return {key: json.loads((tmp / "data" / (key + "-trans.json")).read_text())["contents"][0].get("official_mark")
                    for key in ("doc-a", "doc-b")}

    def test_key_filter_leaves_other_documents_alone(self):
        # a stale entry for doc-b must not overwrite doc-b's mark when only doc-a is processed (sp800-76-2, 2026-12)
        entries = [["doc-a", "pdf-p0001-b0001", "nist_logo"], ["doc-b", "pdf-p0001-b0001", "decorative"]]
        self.assertEqual(self.run_in_copy(entries, "doc-a"), {"doc-a": "nist_logo", "doc-b": "person_photo"})

    def test_without_key_processes_every_listed_document(self):
        entries = [["doc-a", "pdf-p0001-b0001", "nist_logo"], ["doc-b", "pdf-p0001-b0001", "decorative"]]
        self.assertEqual(self.run_in_copy(entries), {"doc-a": "nist_logo", "doc-b": "decorative"})


if __name__ == "__main__":
    unittest.main()

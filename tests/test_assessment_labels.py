import json
import re
import unittest
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
LABELS = {
    "assessment objective": "評価目的",
    "assessment methods and objects": "評価方法および対象",
    "potential assessment methods and objects": "評価方法および対象の候補",
    "examine": "調査",
    "interview": "面談",
    "test": "テスト",
    "determine if:": "以下を判定する：",
}


def plain(html):
    return " ".join(re.sub(r"<[^>]+>", "", html or "").split())


class AssessmentLabelTests(unittest.TestCase):
    """SP 800-171A・172A で繰り返し出る見出しと定型文の訳が、1 つにそろっていること。"""

    def test_repeated_labels_have_one_translation(self):
        for stem in ("sp800-171ar3", "sp800-172ar3"):
            blocks = json.loads((DATA / f"{stem}-trans.json").read_text(encoding="utf-8"))["contents"]
            found = defaultdict(set)
            for block in blocks:
                source, translation = plain(block.get("html")).lower(), plain(block.get("html_ja"))
                if not translation:
                    continue
                if source in LABELS:
                    found[source].add(translation)
                elif source.startswith("source assessment procedure"):
                    found["source"].add(re.split(r"(?<=[：:])", translation)[0])
            for source, translations in found.items():
                with self.subTest(document=stem, source=source):
                    self.assertEqual(translations, {LABELS.get(source, "出典となる評価手順：")})
            self.assertIn("interview", found)
            self.assertIn("source", found)

    def test_discussion_heading_has_one_translation(self):
        """SP 800-171・172 の「DISCUSSION」見出しは、SP 800-53 の対訳と同じ「考察」とする。"""
        for stem in ("sp800-171r3", "sp800-172r3"):
            blocks = json.loads((DATA / f"{stem}-trans.json").read_text(encoding="utf-8"))["contents"]
            translations = {
                plain(block.get("html_ja")) for block in blocks if plain(block.get("html")) == "DISCUSSION"
            }
            with self.subTest(document=stem):
                self.assertEqual(translations, {"考察"})


if __name__ == "__main__":
    unittest.main()

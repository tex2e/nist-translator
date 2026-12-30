"""keying material を「鍵情報」（key information の訳）と訳していないことを確かめる（2026-12-30 利用者指示）。"""

import html
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATERIAL = re.compile(r"\bkey(?:ing)?[\s-]+materials?\b", re.I)
INFORMATION = re.compile(r"\bkey(?:ing)?[\s-]+(?:\w+[\s-]+)?information\b", re.I)


def text(source):
    return html.unescape(re.sub(r"<[^>]+>", "", source or ""))


class KeyingMaterialTermTest(unittest.TestCase):
    def test_keying_material_is_not_translated_as_key_information(self):
        wrong = []
        for path in sorted((ROOT / "data").glob("*-trans.json")):
            for block in json.loads(path.read_text(encoding="utf-8"))["contents"]:
                english, japanese = text(block["html"]), text(block.get("html_ja"))
                if "鍵情報" in japanese and MATERIAL.search(english) and not INFORMATION.search(english):
                    wrong.append(f"{path.stem} {block['id']}")
        self.assertEqual(wrong, [])


if __name__ == "__main__":
    unittest.main()

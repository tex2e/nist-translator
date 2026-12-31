"""SP 800-56Ar3 の key agreement を「鍵合意」と訳していることを確かめる（2026-12-31 利用者指示）。"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class KeyAgreementTermTest(unittest.TestCase):
    def test_sp800_56ar3_uses_one_term(self):
        path = ROOT / "data" / "sp800-56ar3-trans.json"
        # 「未知鍵共有攻撃」は unknown key-share attack の訳で、key agreement ではない。
        wrong = [block["id"] for block in json.loads(path.read_text(encoding="utf-8"))["contents"]
                 if re.search("(?<!未知)鍵共有", block.get("html_ja") or "")]
        self.assertEqual(wrong, [])


if __name__ == "__main__":
    unittest.main()

import glob
import json
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fix_i_adjective_desu  # noqa: E402


class IAdjectiveDesuTest(unittest.TestCase):
    def fix(self, text):
        return fix_i_adjective_desu.fix(text, Counter())

    def test_rewrites(self):
        self.assertEqual(self.fix("この方式は望ましいです。"), "この方式は望まれます。")
        self.assertEqual(self.fix("実装は難しいです。"), "実装は困難です。")
        self.assertEqual(self.fix("使われることが多いです。"), "使われることが多くあります。")
        self.assertEqual(self.fix("侵害の可能性が高いです。"), "侵害の高い可能性があります。")
        self.assertEqual(self.fix("侵害の可能性がはるかに高いです。"), "侵害のはるかに高い可能性があります。")

    def test_unchanged(self):
        for text in ("してもよいです。", "いただければ幸いです。", "その可能性が高いです。",
                     "実行時間が長くなる可能性が高いです。", "見返りは大きく、リスクは低いです。"):
            self.assertEqual(self.fix(text), text)

    def test_none_left_in_translations(self):
        pattern = re.compile(r"(?:[ぁ-んァ-ヶ一-龥](?:多|少な)|難し|望まし)いです(?=[。、」）)\]<\s\"]|が|し|ので|から|$)")
        found = []
        for path in sorted(glob.glob(str(ROOT / "data" / "*-trans.json"))):
            for block in json.loads(Path(path).read_text())["contents"]:
                if pattern.search(re.sub(r"<[^>]+>", "", block.get("html_ja") or "")):
                    found.append((Path(path).name, block["id"]))
        self.assertEqual(found[:5], [])


if __name__ == "__main__":
    unittest.main()

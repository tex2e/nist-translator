import glob
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import desu_masu  # noqa: E402


class DesuMasuTest(unittest.TestCase):
    def test_uru_becomes_koto_ga_arimasu(self):
        # 〜うる は「〜することがあります」に直す: 含まれうる → 含まれることがあります（issue #36）
        for plain, polite in [("機器が含まれうる", "機器が含まれることがあります"),
                              ("影響を及ぼしうる", "影響を及ぼすことがあります"),
                              ("配備されうる", "配備されることがあります"),
                              ("構成がありうる", "構成があり得ます")]:
            self.assertEqual(desu_masu.convert_predicate(plain), polite)

    def test_no_uumasu_in_translations(self):
        pattern = re.compile(r"(?<=[ぁ-んァ-ヶ一-龥])うま(?:す|した|せん)")
        found = []
        for path in sorted(glob.glob(str(ROOT / "data" / "*-trans.json"))):
            for block in json.loads(Path(path).read_text())["contents"]:
                if pattern.search(block.get("html_ja") or ""):
                    found.append((Path(path).name, block["id"]))
        self.assertEqual(found[:5], [])


if __name__ == "__main__":
    unittest.main()

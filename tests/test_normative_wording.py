"""SP 800-63-4 の一式で、要件語（SHALL など）が義務・推奨・許可の訳になっているかを調べる。

translation.py の検査は要件語の個数だけを見るので、「SHALL実施します」のように
語は残っていても要件に読めない訳を通してしまう。
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEMS = ("sp800-63", "sp800-63a", "sp800-63b", "sp800-63c")
# 日本語の文字も \w なので、「SHALL実施」の境目に \b は使えない
KEYWORD = re.compile(r"(?<![A-Za-z])(SHALL NOT|SHALL|SHOULD NOT|SHOULD|MAY)(?![A-Za-z])")
MEANING = {
    "SHALL": re.compile(r"(?:なければ|[てで]は)な(?:りません|らない|らず)"),
    "SHALL NOT": re.compile(r"[てで]はな(?:りません|らない|らず)"),
    "SHOULD": re.compile(r"べき"),
    "SHOULD NOT": re.compile(r"べきでは(?:ありません|ない|なく)"),
    "MAY": re.compile(r"[てで]もよ|としてよい|できます|ことがあります|場合があります"),
}
# 要件語そのものを説明している箇所（用語の定義など）
ABOUT_KEYWORDS = {("sp800-63", "IDCompCntls--0001")}


def sentences(html):
    text = re.sub(r"<[^>]+>", "", html)
    return re.split(r"(?<=。)|\n", text)


def unclear(sentence):
    return sorted({word for word in KEYWORD.findall(sentence) if not MEANING[word].search(sentence)})


class NormativeWordingTest(unittest.TestCase):
    def test_detects_keyword_without_its_meaning(self):
        self.assertEqual(unclear("評価をSHALL実施します。"), ["SHALL"])
        self.assertEqual(unclear("登録を拒否SHALL NOTしません。"), ["SHALL NOT"])
        self.assertEqual(unclear("評価を実施しなければなりません（SHALL）。"), [])
        self.assertEqual(unclear("使用してはなりません（SHALL NOT）。"), [])

    def test_keywords_are_translated_as_requirements(self):
        found = []
        for stem in STEMS:
            document = json.loads((ROOT / "data" / f"{stem}-trans.json").read_text())
            for block in document["contents"]:
                if block["id"].startswith("notations") or (stem, block["id"]) in ABOUT_KEYWORDS:
                    continue
                for sentence in sentences(block.get("html_ja") or ""):
                    if unclear(sentence):
                        found.append((stem, block["id"], unclear(sentence), sentence))
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()

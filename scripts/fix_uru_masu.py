"""Rewrite "〜うます" (an old desu_masu.py bug: 得る → う) in the Japanese translations.

    python scripts/fix_uru_masu.py [--dry-run]

「含まれうる」が「含まれうます」になっていた。「〜することがあります」（「あり得ます」）に直す。
"""

import glob
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENDINGS = {"い": "う", "き": "く", "ぎ": "ぐ", "し": "す", "ち": "つ", "に": "ぬ", "び": "ぶ", "み": "む", "り": "る",
           "じ": "じる"}
ICHIDAN = "えけげせぜてでねへめれべぺ"
PATTERN = re.compile(r"([ぁ-んァ-ヶ一-龥])([ぁ-んァ-ヶ一-龥])うます")


def fix(text, stats):
    def sub(m):
        before, c = m.group(1), m.group(2)
        stats[before + c] += 1
        if before + c == "あり":
            return "あり得ます"
        if c == "し" and before in "資達":          # サ変: 資する・達する
            return before + "することがあります"
        if c in ICHIDAN:
            return before + c + "ることがあります"
        if c == "じ":
            return before + "じることがあります"
        return before + ENDINGS[c] + "ことがあります" if c in ENDINGS else m.group(0)
    return PATTERN.sub(sub, text)


def main():
    dry = "--dry-run" in sys.argv
    stats, files = Counter(), 0
    for path in sorted(glob.glob(str(ROOT / "data" / "*.json"))):
        before = Path(path).read_text()
        after = fix(before, stats)
        if after != before:
            files += 1
            if not dry:
                Path(path).write_text(after)
    print({"files": files, "replacements": sum(stats.values())}, dict(stats.most_common(8)))


if __name__ == "__main__":
    main()

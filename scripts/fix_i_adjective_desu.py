"""Rewrite "イ形容詞＋です" in the Japanese translations (SKILL.md の訳文の文体).

    python scripts/fix_i_adjective_desu.py [--dry-run]

「多いです」のような形は避け、次のように受ける。
- 「可能性が高いです」「リスクが大きいです」→「高い可能性があります」「大きなリスクがあります」
  （「はるかに高い可能性があります」のように、副詞は形容詞の前へ移す）
- 「多いです」「少ないです」→「多くあります」「少なくあります」
- 「難しいです」→「困難です」、「望ましいです」→「望まれます」
「〜する可能性が高いです」のように動詞句がかかる形は「〜する高い可能性があります」と読みにくいので変えない。
その他の「高いです」「低いです」などは、「〜くあります」にすると硬くなるので変えない。慣用の「幸いです」、
利用者の発言の引用、「よいです」（MAY）も変えない。
"""

import glob
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONT = r"(?=[。、」）)\]<\s\"]|が|し|ので|から|$)"
KANJI_KANA = r"[ぁ-んァ-ヶ一-龥]"
# (pattern, replacement); the first match wins, so the specific forms come first
ADV = r"(?:はるかに|最も|もっとも|非常に|きわめて|極めて|かなり|より|依然として|やや|さらに|十分に|常に|相対的に|ほとんど|もっと|おそらく)?"
NOUN = r"(?:可能性|リスク|危険性|確率|脅威)"
ADJ = {"高": "高い", "低": "低い", "大き": "大きな", "小さ": "小さな"}


def _noun_rule(m):
    if m.group(1) in ("リスク", "脅威") and m.group(3) in ("低", "小さ"):   # 「低いリスクがあります」は意味が曖昧
        return m.group(0)
    return m.group(2) + ADJ[m.group(3)] + m.group(1) + "があります"


# (pattern, replacement); the first match wins, so the specific forms come first
RULES = [
    (re.compile("(?<=[のはがも、。「\\s>\"])(?<!その)(?<!この)(?<!あの)(" + NOUN + ")[がはも](" + ADV + ")(高|低|大き|小さ)いです" + CONT), _noun_rule),
    (re.compile(r"望ましいです" + CONT), "望まれます"),
    (re.compile(r"難しいです" + CONT), "困難です"),
    (re.compile(r"(" + KANJI_KANA + r")(多|少な)いです" + CONT), lambda m: m.group(1) + m.group(2) + "くあります"),
]


def fix(text, stats):
    def sub(rule):
        pattern, repl = rule

        def inner(m):
            stats[m.group(0)[-12:]] += 1
            return repl(m) if callable(repl) else repl
        return pattern, inner
    for rule in RULES:
        pattern, inner = sub(rule)
        text = pattern.sub(inner, text)
    return text


def main():
    dry = "--dry-run" in sys.argv
    stats, files = Counter(), 0
    for path in sorted(glob.glob(str(ROOT / "data" / "*-trans.json")) + glob.glob(str(ROOT / "data" / "*-summary.json"))):
        before = Path(path).read_text()
        after = fix(before, stats)
        if after != before:
            files += 1
            if not dry:
                Path(path).write_text(after)
    print({"files": files, "replacements": sum(stats.values())}, dict(stats.most_common(12)))


if __name__ == "__main__":
    main()

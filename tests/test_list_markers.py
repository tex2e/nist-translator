import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from nist_translater.list_markers import list_marker, name_initials  # noqa: E402


def item(english, japanese="", **fields):
    return dict({"id": english, "kind": "list_item", "html": english, "html_ja": japanese}, **fields)


class ListMarkerTest(unittest.TestCase):
    def check(self, block, expected):
        self.assertEqual(list_marker(block), expected)

    def test_printed_number_replaces_the_bullet(self):
        self.check(item("1. Scope", "1. 範囲"), ("1.", "Scope", "範囲"))
        self.check(item("(a) Local", "（a）ローカル"), ("(a)", "Local", "ローカル"))
        self.check(item("4.1 Audit", "4.1 監査"), ("4.1", "Audit", "監査"))
        self.check(item("<strong>b.</strong> <em>Name</em> x", "<strong>b. 名前</strong> x"),
                   ("b.", "<em>Name</em> x", "<strong>名前</strong> x"))

    def test_number_in_ordinal_and_text(self):
        self.check(item("2. Plan", "2. 計画", ordered=True, ordinal=2), ("2.", "Plan", "計画"))
        self.check(item("Plan", "2. 計画", ordered=True, ordinal=2), ("2.", "Plan", "計画"))
        self.check(item("R. Lippmann", "R. Lippmann", ordered=True, ordinal=11),
                   ("11.", "R. Lippmann", "R. Lippmann"))

    def test_bullet_in_the_text(self):
        self.check(item("• One", "▪ 一"), ("•", "One", "一"))
        self.check(item("One", "▪ 一"), ("•", "One", "一"))
        self.check(item("○ None", "○ なし"), ("○", "None", "なし"))

    def test_text_that_is_not_a_number(self):
        for text in ("1.4 GHz processor", "192.168.0.1 to 192.168.0.9", "[RFC2119] Bradner", "e.g. this",
                     "√ Badging", "Section 2.1"):
            self.check(item(text, text), ("•", text, text))

    def test_two_sides_that_disagree_are_left_alone(self):
        self.check(item("1. One", "2. 二"), ("•", "1. One", "2. 二"))

    def test_initials(self):
        blocks = [item("T. Doyle and J. Lane"), item("A. First"), item("B. Second"), item("Q. Why?"),
                  item("I. Introduction"), item("II. Findings")]
        initials = name_initials(blocks)
        self.assertEqual(initials, {"T. Doyle and J. Lane"})
        self.assertEqual(list_marker(blocks[0], initials)[0], "•")
        self.assertEqual(list_marker(blocks[2], initials)[0], "B.")


if __name__ == "__main__":
    unittest.main()

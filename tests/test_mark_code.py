import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from mark_code import MONO, split_like  # noqa: E402


class MarkCodeTests(unittest.TestCase):
    def test_monospaced_fonts(self):
        for name in ("CourierNewPSMT", "Courier New", "t1xtt", "ConsolasBold", "DejaVuSansMono"):
            self.assertTrue(MONO.search(name), name)
        # a display face named after typewriters is not a code font
        for name in ("AmericanTypewriter-MediumA", "TimesNewRomanPSMT", "ArialMT"):
            self.assertFalse(MONO.search(name), name)

    def test_translated_lines_follow_the_english_lines(self):
        lines = [(0, "Block #1"), (0, "Plaintext      6bc1"), (0, "Input Block    6bc1"),
                 (0, "Ciphertext     3ad7")]
        self.assertEqual(split_like("ブロック #1 平文 6bc1 入力ブロック 6bc1 暗号文 3ad7", lines, 0),
                         ["ブロック #1", "平文 6bc1", "入力ブロック 6bc1", "暗号文 3ad7"])
        # no way to find the breaks: one line
        self.assertEqual(split_like("全部の訳", [(0, "a b"), (0, "c d")], 2), ["  全部の訳"])

    def test_fips_201_3_asn1_module_is_one_code_block(self):
        blocks = json.loads((ROOT / "data/fips-201-3-trans.json").read_text())["contents"]
        module = next(b for b in blocks if "PIV-Cert-Extensions" in b["html"])
        self.assertEqual(module["kind"], "code")
        self.assertTrue(module["html"].startswith("<pre><code>PIV-Cert-Extensions { 2 16 840 1 101 3 6 10 1 }\n"))
        self.assertTrue(module["html"].endswith("\nEND</code></pre>"))
        self.assertFalse(any(b["html"] == "BEGIN" for b in blocks))


if __name__ == "__main__":
    unittest.main()

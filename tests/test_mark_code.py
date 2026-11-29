import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from mark_code import MONO, lay_out  # noqa: E402


class MarkCodeTests(unittest.TestCase):
    def test_monospaced_fonts(self):
        for name in ("CourierNewPSMT", "Courier New", "t1xtt", "ConsolasBold", "DejaVuSansMono"):
            self.assertTrue(MONO.search(name), name)
        # a display face named after typewriters is not a code font
        for name in ("AmericanTypewriter-MediumA", "TimesNewRomanPSMT", "ArialMT"):
            self.assertFalse(MONO.search(name), name)

    def test_translation_keeps_the_english_lines_and_columns(self):
        lines = ["Key            603deb1015ca71be2b73aef0857d7781",
                 "               1f352c073b6108d72d9810a30914dff4",
                 "Segment #1",
                 "Input Block    000102030405060708090a0b0c0d0e0f",
                 "Plaintext      0"]
        # the translation wrote the key in one piece and glued "#1" to its label
        self.assertEqual(
            lay_out("鍵 603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4 "
                    "セグメント#1 入力ブロック 000102030405060708090a0b0c0d0e0f 平文 0", lines),
            ["鍵             603deb1015ca71be2b73aef0857d7781",
             "               1f352c073b6108d72d9810a30914dff4",
             "セグメント #1",
             "入力ブロック   000102030405060708090a0b0c0d0e0f",
             "平文           0"])
        # a comment translated in place, the code around it as printed
        self.assertEqual(lay_out("x = 1;  // 初期値", ["x = 1;  // initial value"]), ["x = 1;  // 初期値"])
        # nothing in common: no layout
        self.assertIsNone(lay_out("全部の訳", ["a b", "c d"]))

    def test_sp800_38a_decrypt_vectors_are_laid_out_like_the_english(self):
        blocks = json.loads((ROOT / "data/sp800-38a-trans.json").read_text())["contents"]
        at = next(i for i, b in enumerate(blocks) if b["html"] == "F.3.6 CFB1-AES256.Decrypt")
        vectors = blocks[at + 1]
        self.assertEqual(vectors["kind"], "code")
        english, japanese = vectors["html"].split("\n"), vectors["html_ja"].split("\n")
        self.assertEqual(len(english), len(japanese))
        self.assertEqual(english[12:14], ["Plaintext      1", "Segment #3"])
        self.assertEqual(japanese[12:14], ["平文           1", "セグメント #3"])

    def test_fips_201_3_asn1_module_is_one_code_block(self):
        blocks = json.loads((ROOT / "data/fips-201-3-trans.json").read_text())["contents"]
        module = next(b for b in blocks if "PIV-Cert-Extensions" in b["html"])
        self.assertEqual(module["kind"], "code")
        self.assertTrue(module["html"].startswith("<pre><code>PIV-Cert-Extensions { 2 16 840 1 101 3 6 10 1 }\n"))
        self.assertTrue(module["html"].endswith("\nEND</code></pre>"))
        self.assertFalse(any(b["html"] == "BEGIN" for b in blocks))


if __name__ == "__main__":
    unittest.main()

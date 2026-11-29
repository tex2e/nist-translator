import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from mark_definitions import cut_html, expands, japanese_cut, wrap  # noqa: E402


class MarkDefinitionTests(unittest.TestCase):
    def test_cut_html_keeps_elements_whole(self):
        self.assertEqual(cut_html("Zone 1F Photograph", 6), ("Zone 1F", " Photograph"))
        self.assertEqual(cut_html("<b>Term</b> text", 4), ("<b>Term</b>", " text"))
        # a cut inside a link is refused
        self.assertIsNone(cut_html('<a href="#x">two words</a> rest', 3))

    def test_wrap_drops_the_separator(self):
        self.assertEqual(wrap("baseline", " — See control baseline."),
                         "<dfn>baseline</dfn> See control baseline.")
        self.assertEqual(wrap("GPRS –", " General Packet Radio Service"),
                         "<dfn>GPRS</dfn> General Packet Radio Service")

    def test_japanese_term(self):
        def term(english, rest, japanese):
            size = japanese_cut(english, rest, japanese)
            return cut_html(japanese, size)[0] if size else None
        self.assertEqual(term("Zone 1F", "Photograph", "ゾーン1F 写真"), "ゾーン1F")
        self.assertEqual(term("entropy rate", "The validated rate",
                              "entropy rate（エントロピー率）　エントロピー源が"), "entropy rate（エントロピー率）")
        self.assertEqual(term("Policy Decision Point (PDP):", "Mechanism that",
                              "ポリシー決定点（Policy Decision Point：PDP）：リソースへの"),
                         "ポリシー決定点（Policy Decision Point：PDP）：")
        self.assertEqual(term("AV (Attack Vector)", "(N: Network)",
                              "AV (Attack Vector：攻撃元区分) (N: Network)"), "AV (Attack Vector：攻撃元区分)")
        # the term goes on after the space: not cut there
        self.assertIsNone(term("Author Names and ORCID Identifiers", "Luís", "著者名と ORCID 識別子 Luís"))
        self.assertIsNone(term("Author ORCID iDs", "Meghan", "著者のORCID iD Meghan"))

    def test_heading_acronym_must_match_its_expansion(self):
        self.assertTrue(expands("CHUID", "Cardholder Unique Identifier"))
        self.assertTrue(expands("PC/SC", "Personal Computer/Smart Card"))
        # an acronym list extracted out of order
        self.assertFalse(expands("IRK", "Industrial, Scientific, and Medical"))

    def test_fips_201_3_zones_are_marked(self):
        blocks = {b["id"]: b for b in json.loads((ROOT / "data/fips-201-3-trans.json").read_text())["contents"]}
        zone = blocks["pdf-p0092-b0002"]
        self.assertEqual(zone["html"], "<dfn>Zone 1F</dfn> Photograph")
        self.assertEqual(zone["html_ja"], "<dfn>ゾーン1F</dfn> 写真")
        # the acronym heading "CHUID" is joined to its expansion
        self.assertTrue(any(b["html"].startswith("<dfn>CHUID</dfn> Cardholder Unique Identifier")
                            for b in blocks.values()))
        self.assertFalse(any(b["kind"] == "heading" and b["html"] == "CHUID" for b in blocks.values()))


if __name__ == "__main__":
    unittest.main()

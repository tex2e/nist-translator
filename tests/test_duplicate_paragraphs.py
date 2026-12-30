"""原本で1回だけ印刷されている文が、対訳 HTML に2回出ないことを確かめる（2026-12-30 に原本画像で確認）。"""

import html
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 資料, その文の一部（英語列だけに出る語句。文献は番号や題名を含めて特定できる長さにした）
PRINTED_ONCE = [
    ("sp800-100", "A large part of an awareness effort is communication with users"),
    ("sp800-12r1", "The roles and functions of a system may not be constrained to a single organization"),
    ("sp800-132", "Option 2a, an MK (or a portion of an MK) that is generated from the password is used directly"),
    ("sp800-137", "Intrusion detection is the process of monitoring the events occurring"),
    ("sp800-144", "Certain commercial entities, equipment, or materials may be identified"),
    ("sp800-160v1r1", "[133] Petersen R, Santos D, Smith MC"),
    ("sp800-160v1r1", "ISO/IEC 33002:2015 – Information technology"),
    ("sp800-161r1upd1", "(SECURE) Technology Act of 2018, Pub. L. 115-390"),
    ("sp800-177r1", "[RFC6377] M. Kucherawy. DomainKeys"),
    ("sp800-177r1", "Request for Comments 5034, July 2007"),
    ("sp800-177r1", "[RFC5091] X. Boyen and L. Martin."),
    ("sp800-177r1", "[RFC8446] E. Rescorla."),
    ("sp800-18r2", "Undergoing a significant modification: The authorized operational system"),
    ("sp800-192", "Definition and Considerations, NIST Special Publication 800-162"),
    ("sp800-216", "ISO/IEC 27034-1:2011 – Information technology"),
    ("sp800-226", "To think about how this unit of privacy impacts"),
    ("sp800-226", "[85] Mironov I, Pandey O"),
    ("sp800-226", "[86] Roy Chowdhury A"),
    ("sp800-226", "[87] Roth E, Zhang H"),
    ("sp800-37r2", "Ensuring that security and privacy requirements are integrated into the SDLC helps"),
    ("sp800-47r1", "NIST Special Publication (SP) 800-92. https"),
    ("sp800-56ar3", "including processes for generating domain parameters and for deriving"),
    ("sp800-56ar3", "Key transport may be performed using an approved key-wrapping algorithm"),
    ("sp800-56ar3", "Key confirmation is incorporated to each applied subcategory of schemes"),
    ("sp800-57pt1r5", "How and where will the keying material be saved?"),
    ("sp800-57pt2r1", "Ross RS, Oren JC, McEvilley M (2016)"),
    ("sp800-57pt3r1", "For Federal Government use, authentication using passwords shall not be used"),
    ("sp800-77r1", "Gateway Outages. The architecture should take into consideration"),
    ("sp800-82r3", "[ANSI-ISA-84] Instrumentation"),
    ("sp800-86", "Some people use tools that conceal data from others"),
    ("sp800-126r4", "When specifying OVAL system characteristics, a reference SHOULD be made"),
]


def visible_english(stem):
    """公開される英文を、タグ・空白・記号の差を除いてつなげる。"""
    contents = json.loads((ROOT / "data" / f"{stem}-trans.json").read_text(encoding="utf-8"))["contents"]
    return "|".join(squash(block["html"]) for block in contents
                    if not any(block.get(key) for key in ("math_duplicate_of", "duplicate_artifact_of", "page_furniture")))


def squash(value):
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", value)))


class DuplicateParagraphTests(unittest.TestCase):
    def test_printed_once_appears_once(self):
        cache = {}
        for stem, phrase in PRINTED_ONCE:
            text = cache.setdefault(stem, visible_english(stem))
            with self.subTest(stem=stem, phrase=phrase):
                self.assertEqual(text.count(squash(phrase)), 1)

    def test_printed_twice_is_kept(self):
        # IR 8060 の p.48 と p.49 には、同じ文が別々に印刷されている。
        phrase = "the above query must be prefixed with the “swidpath:” scheme, and reserved characters must be percent-encoded, resulting in this"
        self.assertEqual(visible_english("ir-8060").count(squash(phrase)), 2)


if __name__ == "__main__":
    unittest.main()

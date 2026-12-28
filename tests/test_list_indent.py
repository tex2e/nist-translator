import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from list_indent import apply_levels, levels  # noqa: E402


def block(identifier, kind, markup, page=1, **fields):
    return dict({"id": identifier, "kind": kind, "html": markup, "source_page": page}, **fields)


def decide(rows):
    """rows: (block, position or None)"""
    document = {"contents": [item for item, _ in rows]}
    return document, levels(document, {item["id"]: place for item, place in rows if place})


class ListIndentTest(unittest.TestCase):
    def test_paragraph_and_code_under_an_item(self):
        _, found = decide([
            (block("a", "list_item", "First"), (108, 90, "•", [])),
            (block("b", "paragraph", "Explains the first item."), (108, 108, "", [108])),
            (block("c", "code", "<pre>ls</pre>"), (108, 108, "", [])),
            (block("d", "paragraph", "Back at the margin."), (72, 72, "", [72])),
            (block("e", "paragraph", "Not a part of the list."), (108, 108, "", [108])),
        ])
        self.assertEqual(found, {"a": 0, "b": 1, "c": 1})

    def test_nested_item_and_its_paragraph(self):
        _, found = decide([
            (block("a", "list_item", "Outer"), (108, 90, "1.", [])),
            (block("b", "list_item", "Inner"), (144, 126, "a.", [])),
            (block("c", "paragraph", "Text of the inner item."), (144, 144, "", [144])),
            (block("d", "paragraph", "Text of the outer item."), (108, 108, "", [108])),
            (block("e", "list_item", "Next outer"), (108, 90, "2.", [])),
        ])
        self.assertEqual(found, {"a": 0, "b": 1, "c": 2, "d": 1, "e": 0})

    def test_heading_ends_the_list(self):
        _, found = decide([
            (block("a", "list_item", "Item"), (108, 90, "•", [])),
            (block("b", "heading", "Next section"), (72, 72, "", [])),
            (block("c", "paragraph", "Indented text"), (108, 108, "", [108])),
        ])
        self.assertEqual(found, {"a": 0})

    def test_centred_formula_follows_the_text_around_it(self):
        _, found = decide([
            (block("a", "list_item", "Compute:"), (108, 90, "1.", [])),
            (block("m", "math", '<div class="math-content">\\[x\\]</div>'), (300, 300, "", [])),
            (block("b", "list_item", "Return."), (108, 90, "2.", [])),
        ])
        self.assertEqual(found["m"], 1)

    def test_depth_is_only_raised_and_indent_is_replaced(self):
        document = {"contents": [
            block("a", "list_item", "x", depth=2), block("b", "list_item", "x", depth=0),
            block("c", "paragraph", "x", indent=3), block("d", "paragraph", "x"),
        ]}
        found = {"a": 1, "b": 1, "d": 1}
        self.assertEqual(len(apply_levels(document, found)), 3)
        self.assertEqual([b.get("depth") for b in document["contents"][:2]], [2, 1])
        self.assertNotIn("indent", document["contents"][2])
        self.assertEqual(document["contents"][3]["indent"], 1)
        self.assertEqual(apply_levels(document, found), [])


if __name__ == "__main__":
    unittest.main()

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_site  # noqa: E402


class BuildSiteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.html = Path(temporary.name) / "html"
        self.out = Path(temporary.name) / "site"
        self.write("index.html", '<a href="a.html">A</a>')
        self.write("style.css", "body {}")
        self.write("vendor/katex/katex.min.js", "x")
        self.write("assets/a/used.png", "1")
        self.write("assets/a/linked.png", "2")
        self.write("assets/a/unused.png", "3")
        self.write(
            "a.html",
            '<img src="assets/a/used.png"><a href="assets/a/linked.png">図</a>'
            '<a href="https://www.nist.gov/assets/other.pdf">外部</a>',
        )

    def write(self, name, text):
        path = self.html / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_keeps_pages_and_used_images_only(self):
        _, _, skipped = build_site.build_site(self.html, self.out)
        files = {p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(
            files,
            {
                "index.html",
                "html/index.html",
                "html/a.html",
                "html/style.css",
                "html/vendor/katex/katex.min.js",
                "html/assets/a/used.png",
                "html/assets/a/linked.png",
            },
        )
        self.assertEqual(skipped, 1)
        self.assertIn('url=html/"', (self.out / "index.html").read_text(encoding="utf-8"))

    def test_stops_when_a_used_image_is_missing(self):
        (self.html / "assets/a/used.png").unlink()
        with self.assertRaisesRegex(ValueError, "assets/a/used.png"):
            build_site.build_site(self.html, self.out)
        self.assertFalse(self.out.exists())

    def test_does_not_overwrite_existing_output(self):
        self.out.mkdir()
        with self.assertRaises(ValueError):
            build_site.build_site(self.html, self.out)


if __name__ == "__main__":
    unittest.main()

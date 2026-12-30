import io
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_site  # noqa: E402


def png(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG", compress_level=0)
    return buffer.getvalue()


class BuildSiteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.html = Path(temporary.name) / "html"
        self.out = Path(temporary.name) / "site"
        self.write("index.html", '<a href="a.html">A</a>')
        self.write("style.css", "body {}")
        self.write("vendor/katex/katex.min.js", "x")
        self.gradient = Image.linear_gradient("L").convert("RGB")
        self.write("assets/a/used.png", png(self.gradient))
        self.write("assets/a/linked.png", png(self.gradient))
        self.write("assets/a/unused.png", png(self.gradient))
        self.write(
            "a.html",
            '<img src="assets/a/used.png"><a href="assets/a/linked.png">図</a>'
            '<a href="https://www.nist.gov/assets/a/used.png">外部</a><p>assets/a/used.png</p>',
        )

    def write(self, name, content):
        path = self.html / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def test_keeps_pages_and_used_images_only(self):
        _, _, skipped, converted = build_site.build_site(self.html, self.out)
        files = {p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(
            files,
            {
                "index.html",
                "html/index.html",
                "html/a.html",
                "html/style.css",
                "html/vendor/katex/katex.min.js",
                "html/assets/a/used.webp",
                "html/assets/a/linked.webp",
            },
        )
        self.assertEqual((skipped, converted), (1, 2))
        self.assertIn('url=html/"', (self.out / "index.html").read_text(encoding="utf-8"))

    def test_page_points_to_the_converted_image_with_the_same_pixels(self):
        build_site.build_site(self.html, self.out)
        self.assertEqual(
            (self.out / "html/a.html").read_text(encoding="utf-8"),
            '<img src="assets/a/used.webp"><a href="assets/a/linked.webp">図</a>'
            '<a href="https://www.nist.gov/assets/a/used.png">外部</a><p>assets/a/used.png</p>',
        )
        with Image.open(self.out / "html/assets/a/used.webp") as image:
            self.assertEqual(image.convert("RGB").tobytes(), self.gradient.tobytes())

    def test_keeps_colors_of_transparent_pixels(self):
        image = self.gradient.convert("RGBA")
        image.putalpha(Image.linear_gradient("L").rotate(90))
        with Image.open(io.BytesIO(build_site.to_webp(png(image)))) as converted:
            self.assertEqual(converted.convert("RGBA").tobytes(), image.tobytes())

    def test_keeps_png_when_webp_is_not_smaller(self):
        with unittest.mock.patch.object(build_site, "to_webp", return_value=None):
            source = self.html / "assets/a/used.png"
            written = build_site.publish_image(source, self.out / "used.png")
        self.assertEqual(written.name, "used.png")
        self.assertEqual(written.read_bytes(), source.read_bytes())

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

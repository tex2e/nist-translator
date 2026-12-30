#!/usr/bin/env python3
"""公開するファイルだけを集めて、GitHub Pages に渡すディレクトリを作る。

リポジトリ全体を公開すると data/ や、どのページも使っていない画像まで含まれ、GitHub Pages の
上限（1 GB）を超える。html/ のうち、assets/ 以外のすべてと、ページが使っている画像だけを
<出力先>/html/ に置く。URL（/html/...）は変わらない。サイトの最上位は html/ への案内だけにする。

画像は、画素を変えずに WebP へ変換し、公開するページの参照も .webp に書き換える（リポジトリの
html/ は PNG のまま）。WebP にしても小さくならない画像は PNG のまま公開する。

    python3 scripts/build_site.py _site
"""

import argparse
import io
import re
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]

# 残す画像は、属性の種類を問わず拾う（拾いすぎても、実在する画像が残るだけ）
MENTION = re.compile(r"""assets/[^"'\s<>()?#&\\]+""")
# ページが読み込む画像。無ければ表示が欠けるので、公開を止める
REQUIRED = re.compile(r"""\b(?:src|href)=["'](assets/[^"'?#]+)""")
REFERENCE = re.compile(r"""(\b(?:src|href)=["'])(assets/[^"'?#]+)""")

ROOT_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="0; url=html/">
<link rel="canonical" href="html/">
<title>NIST Trans</title>
</head>
<body><p><a href="html/">NIST Trans（NIST 文書の英日対訳）へ移動します</a></p></body>
</html>
"""


def used_assets(html_dir):
    """（ページに現れる画像、ページが読み込む画像）を html/ からの相対パスで返す。"""
    mentioned, required = set(), set()
    for path in [*html_dir.glob("*.html"), *html_dir.glob("*.css")]:
        text = path.read_text(encoding="utf-8")
        mentioned.update(MENTION.findall(text))
        required.update(REQUIRED.findall(text))
    return mentioned | required, required


def to_webp(png):
    """PNG のバイト列を無劣化の WebP にして返す。小さくならなければ None。"""
    with Image.open(io.BytesIO(png)) as image:
        original = image.convert("RGBA")
    # 不透明な画像は RGB で渡す。exact は、透明な画素の色も変えない指定
    opaque = original.getchannel("A").getextrema() == (255, 255)
    buffer = io.BytesIO()
    (original.convert("RGB") if opaque else original).save(
        buffer, "WEBP", lossless=True, exact=True, method=4
    )
    webp = buffer.getvalue()
    if len(webp) >= len(png):
        return None
    with Image.open(io.BytesIO(webp)) as image:
        if image.size != original.size or image.convert("RGBA").tobytes() != original.tobytes():
            raise ValueError("WebP に変換すると画素が変わります")
    return webp


def publish_image(source, target):
    """画像を公開用に書き出し、書き出したファイルのパスを返す。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    png = source.read_bytes()
    try:
        webp = to_webp(png)
    except (OSError, ValueError) as error:
        raise ValueError(f"画像を変換できません: {source}: {error}") from error
    if webp is None:
        target.write_bytes(png)
        return target
    target = target.with_suffix(".webp")
    target.write_bytes(webp)
    return target


def build_site(html_dir, out_dir):
    """公開用のディレクトリを作り、（ファイル数、合計バイト数、除いた画像の数、変換した画像の数）を返す。"""
    if not (html_dir / "index.html").is_file():
        raise ValueError(f"トップページがありません: {html_dir / 'index.html'}")
    if out_dir.exists():
        raise ValueError(f"出力先がすでにあります: {out_dir}")

    mentioned, required = used_assets(html_dir)
    missing = sorted(name for name in required if not (html_dir / name).is_file())
    if missing:
        raise ValueError(f"ページが使う画像が {len(missing)} 件ありません: " + "、".join(missing[:10]))

    site = out_dir / "html"
    pages, images, skipped = [], [], 0
    for source in sorted(html_dir.rglob("*")):
        if not source.is_file():
            continue
        relative = source.relative_to(html_dir)
        if relative.parts[0] == "assets" and relative.as_posix() not in mentioned:
            skipped += 1
            continue
        target = site / relative
        if relative.parts[0] == "assets" and source.suffix == ".png":
            images.append((source, target))
        elif len(relative.parts) == 1 and source.suffix == ".html":
            pages.append((source, target))
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)

    renamed = {}
    with ProcessPoolExecutor() as pool:
        results = pool.map(publish_image, *zip(*images), chunksize=32) if images else []
        for (source, target), written in zip(images, results):
            if written != target:
                if (html_dir / written.relative_to(site)).exists():
                    raise ValueError(f"同じ名前の .webp がすでにあります: {source}")
                renamed[target.relative_to(site).as_posix()] = written.relative_to(site).as_posix()

    site.mkdir(parents=True, exist_ok=True)
    for source, target in pages:
        text = source.read_bytes().decode("utf-8")
        text = REFERENCE.sub(lambda m: m[1] + renamed.get(m[2], m[2]), text)
        target.write_bytes(text.encode("utf-8"))
    (out_dir / "index.html").write_text(ROOT_PAGE, encoding="utf-8")

    sizes = [path.stat().st_size for path in out_dir.rglob("*") if path.is_file()]
    return len(sizes), sum(sizes), skipped, len(renamed)


def main():
    parser = argparse.ArgumentParser(description="GitHub Pages で公開するファイルを集める")
    parser.add_argument("out", type=Path, help="出力先（まだ無いディレクトリ）")
    parser.add_argument("--html", type=Path, default=ROOT / "html")
    args = parser.parse_args()
    try:
        count, size, skipped, converted = build_site(args.html, args.out)
    except ValueError as error:
        sys.exit(str(error))
    print(f"公開するファイル {count:,} 件、{size / 1e6:,.0f} MB"
        f"（WebP にした画像 {converted:,} 件、除いた画像 {skipped:,} 件）")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""公開するファイルだけを集めて、GitHub Pages に渡すディレクトリを作る。

リポジトリ全体を公開すると data/ や、どのページも使っていない画像まで含まれ、GitHub Pages の
上限（1 GB）を超える。html/ のうち、assets/ 以外のすべてと、ページが使っている画像だけを
<出力先>/html/ に置く。URL（/html/...）は変わらない。サイトの最上位は html/ への案内だけにする。

    python3 scripts/build_site.py _site
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 残す画像は、属性の種類を問わず拾う（拾いすぎても、実在する画像が残るだけ）
MENTION = re.compile(r"""assets/[^"'\s<>()?#&\\]+""")
# ページが読み込む画像。無ければ表示が欠けるので、公開を止める
REQUIRED = re.compile(r"""\b(?:src|href)=["'](assets/[^"'?#]+)""")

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


def build_site(html_dir, out_dir):
    """公開用のディレクトリを作り、（ファイル数、合計バイト数、除いた画像の数）を返す。"""
    if not (html_dir / "index.html").is_file():
        raise ValueError(f"トップページがありません: {html_dir / 'index.html'}")
    if out_dir.exists():
        raise ValueError(f"出力先がすでにあります: {out_dir}")

    mentioned, required = used_assets(html_dir)
    missing = sorted(name for name in required if not (html_dir / name).is_file())
    if missing:
        raise ValueError(f"ページが使う画像が {len(missing)} 件ありません: " + "、".join(missing[:10]))

    count = size = skipped = 0
    for source in sorted(html_dir.rglob("*")):
        if not source.is_file():
            continue
        relative = source.relative_to(html_dir)
        if relative.parts[0] == "assets" and relative.as_posix() not in mentioned:
            skipped += 1
            continue
        target = out_dir / "html" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        count += 1
        size += source.stat().st_size
    (out_dir / "index.html").write_text(ROOT_PAGE, encoding="utf-8")
    return count + 1, size + len(ROOT_PAGE.encode()), skipped


def main():
    parser = argparse.ArgumentParser(description="GitHub Pages で公開するファイルを集める")
    parser.add_argument("out", type=Path, help="出力先（まだ無いディレクトリ）")
    parser.add_argument("--html", type=Path, default=ROOT / "html")
    args = parser.parse_args()
    try:
        count, size, skipped = build_site(args.html, args.out)
    except ValueError as error:
        sys.exit(str(error))
    print(f"公開するファイル {count:,} 件、{size / 1e6:,.0f} MB（使っていない画像 {skipped:,} 件を除外）")


if __name__ == "__main__":
    main()

"""構成図（docs/architecture-gcp.html）を PDF に書き出す。Playwright（開発用の依存）を使う。

    uv run python architecture_pdf.py                 # docs/architecture-gcp.pdf を作る
    uv run python architecture_pdf.py --png work-gai  # 確認用に、ページごとの PNG も書き出す

HTML が元（色・書体は design/tokens.json の値）。図を直したら、これで PDF を作り直して、一緒にコミットする。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = ROOT / "docs" / "architecture-gcp.html"
PDF = ROOT / "docs" / "architecture-gcp.pdf"


def export(html: Path = HTML, pdf: Path = PDF, png_dir: Path | None = None) -> list[Path]:
    from playwright.sync_api import sync_playwright

    written = [pdf]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1123, "height": 794}, device_scale_factor=2)
        page.goto(html.resolve().as_uri())
        page.emulate_media(media="print")
        page.pdf(path=str(pdf), prefer_css_page_size=True, print_background=True)
        if png_dir is not None:
            png_dir.mkdir(parents=True, exist_ok=True)
            for i, section in enumerate(page.query_selector_all("section.page"), 1):
                out = png_dir / f"architecture-gcp-{i}.png"
                section.screenshot(path=str(out))
                written.append(out)
        browser.close()
    return written


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="構成図を PDF に書き出す")
    p.add_argument("--html", type=Path, default=HTML)
    p.add_argument("--out", type=Path, default=PDF)
    p.add_argument("--png", type=Path, help="確認用に、ページごとの PNG を、このフォルダへ書き出す")
    args = p.parse_args(argv)
    for path in export(args.html, args.out, args.png):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

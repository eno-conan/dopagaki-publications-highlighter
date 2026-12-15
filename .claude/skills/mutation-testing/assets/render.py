"""HTML を画像（PNG）にする。python render.py 入力.html 出力.png [幅 高さ]（既定 1600x900、2倍の解像度）。
Playwright（Chromium）が要る。はみ出し（本体の高さが指定を超える）は、警告を出す。"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

src, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
w, h = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (1600, 900)
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2)
    page.goto(src.as_uri())
    page.screenshot(path=str(out))
    height = page.evaluate("document.documentElement.scrollHeight")
    browser.close()
if height > h:
    print(f"警告: 内容の高さ {height}px が {h}px を超えています（下が切れています）", file=sys.stderr)
print(out)

"""axe-core で、いま開いている画面のアクセシビリティを検査する（E2E の途中の状態にも使う）。

- WCAG 2.x の A・AA に当たる規則だけを見る（best-practice は除く）
- 色のコントラストは、ここでは外す（色の定義の組は test_contrast.py、画面の文字は assert_contrast が見る）
- 動いている最中を検査すると、実際には起きない違反が出る。見たい要素が出そろってから呼ぶ
- axe-playwright-python が同梱する axe-core を使う。ラッパー本体は Windows の文字コードで落ちるので、JS だけ読む
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_spec = importlib.util.find_spec("axe_playwright_python")
AXE_JS = Path(_spec.submodule_search_locations[0], "axe.min.js").read_text(encoding="utf-8") if _spec else ""
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
OPTIONS = {"runOnly": {"type": "tag", "values": TAGS}, "rules": {"color-contrast": {"enabled": False}}}


def assert_contrast(page, *, state: str = "") -> None:
    """画面の文字の、実際の色と背景の比が WCAG AA を満たすか。足りなければ、比と色を添えて落とす。"""
    page.evaluate(AXE_JS)
    violations = page.evaluate(
        "() => axe.run(document, {runOnly: {type: 'rule', values: ['color-contrast']}}).then(r => r.violations)"
    )
    found = [f"{n['target']}: {n['any'][0]['message']}" for v in violations for n in v["nodes"]]
    assert not found, f"[{state or page.url}]\n" + "\n".join(found)


def assert_accessible(page, include: str | None = None, *, state: str = "") -> None:
    """違反があれば、規則・場所・どの状態かを添えて落とす。include を渡すと、その要素の中だけを見る
    （`<dialog>` が開いている間は、背景を別に検査する）。"""
    page.evaluate(AXE_JS)
    context = {"include": [[include]]} if include else None
    violations = page.evaluate("([c, o]) => axe.run(c ?? document, o).then(r => r.violations)", [context, OPTIONS])
    found = [f"{v['id']}: {v['help']} ({len(v['nodes'])}か所) {v['nodes'][0]['target']}" for v in violations]
    assert not found, f"[{state or page.url}]\n" + "\n".join(found)

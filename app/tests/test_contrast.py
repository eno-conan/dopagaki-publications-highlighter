"""画面の色の組み合わせが、WCAG 2.2 AA のコントラストを満たすかのテスト（ライト・ダークの両方）。

本文は 4.5:1、枠・アイコン・フォーカスの輪は 3:1。色を足したら、ここの表にも足す。
"""

from __future__ import annotations

import re

import pytest

from ui import web_pages


def _vars(block: str) -> dict[str, str]:
    return dict(re.findall(r"--([a-z0-9-]+):(#[0-9A-Fa-f]{6})", block))


_ROOT = web_pages.CSS.split("@media (prefers-color-scheme:dark)")[0]
_DARK_BLOCK = web_pages.CSS.split("@media (prefers-color-scheme:dark)")[1].split("*,*::before")[0]
LIGHT = _vars(_ROOT)
DARK = {**LIGHT, **_vars(_DARK_BLOCK)}


def _lum(h: str) -> float:
    c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# (前景, 背景, 必要な比) ― 文字は 4.5、UI の部品は 3
PAIRS = [
    ("text", "canvas", 4.5),
    ("text", "surface", 4.5),
    ("text", "accent-bg", 4.5),
    ("text", "marker", 4.5),
    ("text-2", "marker", 4.5),
    ("text-2", "canvas", 4.5),
    ("text-2", "surface", 4.5),
    ("text-2", "subtle", 4.5),
    ("link", "subtle", 4.5),
    ("on-primary", "primary", 4.5),
    ("on-inverse", "inverse", 4.5),
    ("link", "surface", 4.5),
    ("link", "canvas", 4.5),
    ("link", "accent-bg", 4.5),
    ("link", "section", 4.5),
    ("ok", "surface", 4.5),
    ("ok", "canvas", 4.5),
    ("danger", "surface", 4.5),
    ("danger", "danger-bg", 4.5),
    ("attn", "attn-bg", 4.5),
    ("k-pdf", "k-pdf-bg", 4.5),
    ("k-url", "k-url-bg", 4.5),
    ("k-video", "k-video-bg", 4.5),
    ("k-text", "k-text-bg", 4.5),
    ("input-line", "surface", 3),
    # ピン止め（#216）: ピンの帯の上の文字・アイコン、カードのピンのボタン（付いている・付いていない・地色が付いたとき）
    ("text", "btn-hover", 4.5),
    ("primary", "accent-bg", 3),
    ("primary", "surface", 3),
    ("primary", "subtle", 3),
    ("text-2", "subtle", 3),
    ("link", "surface", 3),
    ("attn-line", "attn-bg", 3),
]


@pytest.mark.parametrize("mode,colors", [("light", LIGHT), ("dark", DARK)])
@pytest.mark.parametrize("fg,bg,need", PAIRS)
def test_contrast(mode, colors, fg, bg, need):
    r = ratio(colors[fg], colors[bg])
    assert r >= need, f"{mode}: {fg} {colors[fg]} / {bg} {colors[bg]} = {r:.2f}（{need} 未満）"


def test_accent_matches_tokens():
    """強調色は、design/tokens.json の値と同じであること（画面だけ値がずれない）。"""
    import json
    from pathlib import Path

    t = json.loads((Path(__file__).resolve().parents[2] / "design" / "tokens.json").read_text(encoding="utf-8"))
    brand = t["color"]["brand"]
    assert LIGHT["link"].upper() == brand["starbucksGreen"]["$value"].upper()
    assert LIGHT["accent-bg"].upper() == brand["greenLight"]["$value"].upper()
    assert LIGHT["primary"].upper() == brand["houseGreen"]["$value"].upper()


def test_status_colors_match_tokens():
    """失敗・注意の色は、design/tokens.json の status と同じであること（画面だけ値がずれない）。"""
    import json
    from pathlib import Path

    t = json.loads((Path(__file__).resolve().parents[2] / "design" / "tokens.json").read_text(encoding="utf-8"))
    status = t["color"]["semantic"]["status"]
    pairs = {
        "danger": status["error"]["text"],
        "danger-bg": status["error"]["surface"],
        "attn": status["warning"]["text"],
        "attn-bg": status["warning"]["surface"],
        "attn-line": status["warning"]["border"],
    }
    for name, token in pairs.items():
        assert LIGHT[name].upper() == token["$value"].upper(), name

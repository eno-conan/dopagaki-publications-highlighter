"""画面の見た目の規則（`crap-design-principles` スキルの「反復」）のうち、機械的に確かめられるもの。

- 字の大きさは 12 / 14 / 16 / 24px の4段階だけ（トップの名前の clamp() は例外）
- 余白（margin・padding・gap）は `--s1`〜`--s6` の変数だけ。直値は、部品の内側の微調整だけを例外にする
- 色は `:root` の変数で書く（ルールの中に、色の直値の予備を書かない）
"""

from __future__ import annotations

import re

from ui import web_pages

FONT_SIZES = {"12px", "14px", "16px", "24px"}

# 余白の直値を許す宣言（セレクタ, 宣言）。どれも、部品の内側の微調整で、画面の余白の規則とは別もの
SPACING_EXCEPTIONS = {
    ("code", "padding:1px 4px"),  # 文中のコードの、薄い地の色の内側
    (".theme", "gap:2px"),  # テーマのスイッチ（高さ 36px の中に 28px の丸を2つ）
    (".theme", "padding:3px"),
    (".fchk input", "margin:2px 0 0"),  # チェックボックスを、1行目の文字の高さに合わせる
    (".fchild", "padding-left:calc(16px + var(--s2))"),  # チェックボックスの幅のぶん下げ、選択肢の文字にそろえる
    (".chev", "margin-left:-7px"),  # 開閉の印の線は、枠の左から約7px 入って始まる。線を見出し・文字の左端にそろえる
    (".ctoggle", "margin-left:-7px"),  # 「よむ」のタイトルの開閉。印を、下の開閉の印にそろえる
    (
        ".bttl .fold:not(.bare)+.bmeta,.bttl .fold:not(.bare)~.bfam,.bttl .fold:not(.bare)~.moved",
        "margin-left:calc(var(--s4) + var(--s1) - 7px)",
    ),  # 出どころと状態の印を、タイトルの文字の左端に
    (
        ".bhead .pick~.bttl~.cissue",
        "margin-left:calc(var(--s6) + var(--s4) + var(--s1) - 7px - var(--s2))",
    ),  # 狭い幅の下の段で、Issue の文字を出どころの左端に（--s2 は押せる場所の余白ぶん）
}


def declarations():
    """CSS の (セレクタ, 宣言) を順に返す。@media の中も含む。"""
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", web_pages.CSS):
        selector = m.group(1).strip().splitlines()[-1].strip()
        for d in m.group(2).split(";"):
            if d.strip():
                yield selector, d.strip()


def test_font_sizes_are_only_the_four_steps():
    bad = [
        (s, d)
        for s, d in declarations()
        if d.startswith("font-size:")
        and not d.split(":", 1)[1].startswith(("clamp(", "inherit"))
        and d.split(":", 1)[1] not in FONT_SIZES
    ]
    assert bad == []


def test_spacing_uses_the_scale_variables():
    prop = re.compile(r"^(margin|padding|gap|row-gap|column-gap)(-[a-z]+)?:")
    raw = re.compile(r"(?<![\w-])[1-9]\d*(\.\d+)?(px|em|rem)")
    bad = [(s, d) for s, d in declarations() if prop.match(d) and raw.search(d) and (s, d) not in SPACING_EXCEPTIONS]
    assert bad == []


def test_rules_do_not_carry_fallback_colors():
    # var(--ok,#2f9e6b) のような予備の直値があると、トークンを変えても、その色だけ残る
    assert not re.search(r"var\(--[\w-]+,\s*#", web_pages.CSS)


def test_one_primary_button_per_static_page():
    # 1画面で主ボタンは1つ（動きで出るものは、それぞれの関数が受け持つ）
    for path, (_, body, _) in web_pages.PAGES.items():
        html = body.replace("HERO", web_pages.HERO)
        assert html.count("btn primary") <= 1, path

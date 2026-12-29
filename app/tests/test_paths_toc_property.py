"""出力ファイル名と、しおり（目次）の付け替えの性質のテスト（Hypothesis が入力を作る）。個別の例は test_split_pdf.py。

1. `safe_filename`: どんな記事の名前でも、Windows でも使えるファイル名になり、もう一度かけても変わらない
2. `output_path`: どんな名前でも、出力先は `<記事フォルダ>/<種類>/` の直下の PDF になる（フォルダの外へ出ない）
3. `shift_toc`: 切り出したあとのしおりは、いつも `set_toc` が受け付ける形（実際に PDF へ付けて確かめる）
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import split_pdf as sp

SETTINGS = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
# 名前に出てきそうな文字: 区切り・記号・空白・全角・ピリオド・ハイフン・制御文字
NAMES = st.text(st.sampled_from(list('a1第章 \t　/\\:*?"<>|.-_…：？\x00\x1f')), max_size=30)


@SETTINGS
@given(NAMES)
def test_safe_filename_is_a_usable_name_and_stable(name):
    out = sp.safe_filename(name)
    assert out and not sp._UNSAFE_IN_FILENAME.search(out)  # 空でなく、使えない文字を含まない
    assert "--" not in out and out == out.strip("-.")  # ハイフンの連続も、端のハイフン・ピリオドも無い
    assert out not in (".", "..")
    assert sp.safe_filename(out) == out  # もう一度かけても変わらない


@SETTINGS
@given(NAMES, st.sampled_from([sp.EXCERPT_DIR, sp.MARKERS_DIR]))
def test_output_path_never_leaves_its_folder(name, kind):
    plan_dir = Path("book")
    path = sp.output_path(plan_dir, {"name": name, "first": 1, "last": 2}, kind)
    assert path.parent == plan_dir / kind and path.suffix == ".pdf"
    assert ".." not in path.parts


@st.composite
def tocs(draw):
    """pymupdf のしおりと同じ決まりの一覧: 最初は階層1、次の階層は、直前より1つまでしか深くならない。"""
    toc, prev = [], 0
    for i in range(draw(st.integers(0, 12))):
        level = draw(st.integers(1, prev + 1))
        toc.append([level, f"見出し{i}", draw(st.integers(1, 40))])
        prev = level
    return toc


@SETTINGS
@given(tocs(), st.integers(1, 40), st.integers(0, 15))
def test_shifted_toc_is_accepted_by_a_real_pdf(toc, first, length):
    last = first + length
    shifted = sp.shift_toc(toc, first, last)
    inside = [e for e in toc if first <= e[2] <= last]
    assert [e[1] for e in shifted] == [e[1] for e in inside]  # 範囲内のしおりだけが、同じ順番で残る
    assert all(1 <= e[2] <= length + 1 for e in shifted)  # 切り出したあとのページ番号に収まる
    if shifted:
        assert shifted[0][0] == 1
        assert all(1 <= b[0] <= a[0] + 1 for a, b in zip(shifted, shifted[1:], strict=False))
    doc = pymupdf.open()
    for _ in range(length + 1):
        doc.new_page()
    doc.set_toc(shifted)  # 実際に付けても、例外にならない
    assert [e[1] for e in doc.get_toc()] == [e[1] for e in shifted]

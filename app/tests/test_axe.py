"""axe-core による、全ページのアクセシビリティの自動検査（Playwright）。

- PAGES のすべてのページを対象にする。新しいページを足すと、自動でここの対象に入る
- 文字の色のコントラストは、ライトとダークの両方で、描画した画面を測る（色や背景を変えたら、ここで分かる）
- 規則と注意点は axe_helper.py。E2E の途中の状態（回答パネルなど）は、test_e2e.py の各テストで検査する
- Chromium が無いときは飛ばす（CI では落とす）。動かし方: `uv run pytest tests/test_axe.py`
"""

from __future__ import annotations

import pytest

from tests.axe_helper import assert_accessible, assert_contrast
from tests.test_e2e import e2e, ready_to_answer  # noqa: F401  サーバーとブラウザの用意を、E2E と同じにする
from ui import web_pages


@pytest.mark.parametrize("path", [*web_pages.PAGES])
def test_axe_finds_no_violations(e2e, path):  # noqa: F811
    _gh, base, page = e2e
    page.goto(base + path)
    page.wait_for_load_state("networkidle")
    assert_accessible(page, state=path)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("path", [*web_pages.PAGES])
def test_text_contrast_on_the_rendered_page(e2e, path, scheme):  # noqa: F811
    gh, base, page = e2e
    ready_to_answer(gh)  # 一覧が空だと、カードの中の文字が測れない
    page.emulate_media(color_scheme=scheme, reduced_motion="reduce")
    page.goto(base + path)
    page.wait_for_load_state("networkidle")
    assert_contrast(page, state=f"{path}（{scheme}）")


def test_the_contrast_check_notices_a_weak_color(e2e):  # noqa: F811
    """検査そのものが、薄い文字を見逃さないこと。"""
    _gh, base, page = e2e
    page.goto(base + "/")
    page.wait_for_load_state("networkidle")
    page.add_style_tag(content=".hero .flow p{color:#AAAAAA}")
    with pytest.raises(AssertionError, match="contrast"):
        assert_contrast(page)

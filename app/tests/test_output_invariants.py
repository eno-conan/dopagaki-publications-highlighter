"""`output/` の成果物すべてで成り立つ性質（不変条件）のテスト（Issue #228 の2）。

過去の出力を調べて見つけた性質のうち、人が「仕様だ」と選んだものだけを置く。
推論した性質には誤りが混ざるので、足すときも人が選ぶ（AGENTS.md「人の判断」）。
ページ範囲の重なり・すき間と、承認済みの号の `target` は、例外があるため仕様にしていない。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import apply_highlights as ah
import check_links

OUTPUT = Path(__file__).resolve().parents[2] / "output"


def rel(p: Path) -> str:
    return str(p.relative_to(OUTPUT))


HIGHLIGHT_FILES = sorted(OUTPUT.glob("*/*/highlights/*.json"))
REFERENCE_FILES = sorted(OUTPUT.glob("*/*/references/*.json"))


def test_output_files_are_found():
    """見つからないと、下のテストが何も確かめずに通ってしまう。"""
    assert HIGHLIGHT_FILES and REFERENCE_FILES


@pytest.mark.parametrize("path", HIGHLIGHT_FILES, ids=rel)
def test_highlights_have_required_fields(path):
    """A. 重要箇所は page（1以上の整数）・text（空でない）・reason・category を持つ。"""
    for h in json.loads(path.read_text(encoding="utf-8"))["highlights"]:
        assert isinstance(h.get("page"), int) and not isinstance(h["page"], bool) and h["page"] >= 1, h
        assert isinstance(h.get("text"), str) and h["text"].strip(), h
        assert h.get("reason"), h
        assert "category" in h, h


@pytest.mark.parametrize("path", HIGHLIGHT_FILES, ids=rel)
def test_highlight_category_is_defined_and_in_a_group(path):
    """B. category は CATEGORIES のどれかで、その group は GROUPS のどれか（色が決まる）。"""
    for h in json.loads(path.read_text(encoding="utf-8"))["highlights"]:
        assert h["category"] in ah.CATEGORIES, h
        assert ah.CATEGORIES[h["category"]].group in ah.GROUPS, h


@pytest.mark.parametrize("path", REFERENCE_FILES, ids=rel)
def test_references_load_and_use_http_urls(path):
    """C. 参考文献は load_refs（url・title・http(s)・status の値・重複なし）を満たす。"""
    data = check_links.load_refs(path)
    assert all(r["url"].startswith(("http://", "https://")) for r in data["references"])

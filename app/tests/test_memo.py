"""画面の「メモ」（ui/memo.py）。GitHub にはつながない。消すときは、このファイルごと消す。"""

from __future__ import annotations

import pytest

import ui_tour
from ui import memo, web_pages


@pytest.fixture
def gh(monkeypatch):
    fake = ui_tour.FakeMemoGitHub()
    monkeypatch.setattr(memo, "gh", fake)
    monkeypatch.setattr(memo.repo_guard, "require_private", lambda **kw: None)
    return fake


def test_no_memo_issue_means_empty_list(gh):
    assert memo.listing() == {"ok": True, "memos": []}


def test_first_memo_creates_the_memo_issue(gh):
    memo.add("最初のメモ")
    assert gh.created == 1
    assert [m["text"] for m in memo.listing()["memos"]] == ["最初のメモ"]
    memo.add("次のメモ")
    assert gh.created == 1
    assert [m["text"] for m in memo.listing()["memos"]] == ["次のメモ", "最初のメモ"]  # 新しい順


@pytest.mark.parametrize("text", ["", "   \n", "あ" * 4001, "<!-- claude -->\nなりすまし", 3])
def test_unusable_memo_is_refused(gh, text):
    with pytest.raises(ValueError):
        memo.add(text)
    assert gh.created == 0


def test_triage_reply_is_attached_to_its_memo_and_not_listed(gh):
    memo.add("https://example.com/a 気になる")
    gh.comment(
        "<!-- claude -->\n\n### https://example.com/a\n\n**何の記事か**\nテスト\n\n- [ ] サマリーにする\n\n"
        "### https://example.com/b\n\n別の記事\n"
    )
    (m,) = memo.listing()["memos"]
    assert m["reply"] == "何の記事か\nテスト"
    assert m["waiting"] is False


def test_url_memo_without_reply_is_waiting(gh):
    memo.add("https://example.com/a")
    memo.add("URL の無いメモ")
    plain, url = memo.listing()["memos"]
    assert (plain["waiting"], url["waiting"]) == (False, True)
    assert url["reply"] == ""


def test_done_folds_the_memo_and_its_reply_and_can_be_undone(gh):
    memo.add("https://example.com/a")
    gh.comment("<!-- claude -->\n\n### https://example.com/a\n\n中身\n")
    (m,) = memo.listing()["memos"]
    memo.set_done(m["id"], True)
    assert [c["isMinimized"] for c in gh.comments] == [True, True]
    assert memo.listing()["memos"][0]["done"] is True
    memo.set_done(m["id"], False)
    assert [c["isMinimized"] for c in gh.comments] == [False, False]


def test_only_memos_can_be_folded(gh):
    memo.add("メモ")
    with pytest.raises(ValueError):
        memo.set_done("IC_other", True)


def test_memo_tab_is_the_leftmost(gh):
    page = web_pages.render_page("/memo", "tok")
    nav = page.split('<nav class="tabs"')[1].split("</nav>")[0]
    assert nav.index('href="/memo"') < nav.index('href="/new"')
    assert 'href="/memo" aria-current=page' in nav

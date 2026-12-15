"""画面の「メモ」の E2E テスト。偽の GitHub は `ui_tour.py` と同じ。消すときは、このファイルごと消す。"""

from __future__ import annotations

from tests.axe_helper import assert_accessible
from tests.test_e2e import e2e  # noqa: F401  サーバーとブラウザの用意を、E2E と同じにする
from ui import memo


def test_write_fold_and_restore_a_memo(e2e):  # noqa: F811
    _gh, base, page = e2e
    page.goto(base + "/memo")
    page.wait_for_selector("#memolist >> text=まだメモはありません")
    page.fill("#memotext", "<b>思いつき</b> https://example.com/a")
    page.click("#memoadd")
    page.wait_for_selector("#memolist li >> text=<b>思いつき</b>")  # タグは、文字のまま出る
    assert page.input_value("#memotext") == ""
    assert "下見の返信は、まだありません" in page.inner_text("#memolist")
    assert_accessible(page, state="メモあり")

    page.click("#memolist >> role=button[name='済みにする']")
    page.wait_for_selector("#memoundo >> text=済みにしました")
    page.wait_for_selector("#memolist >> text=すべて済みました")
    assert page.evaluate("document.activeElement.id") == "memoback"
    page.click("#memoback")
    page.wait_for_selector("#memolist li >> text=思いつき")


def test_a_failed_send_keeps_the_text_and_the_draft(e2e):  # noqa: F811
    _gh, base, page = e2e
    page.goto(base + "/memo")
    page.wait_for_selector("#memolist >> text=まだメモはありません")
    page.route("**/api/memos", lambda r: r.fulfill(status=502, body="<html>", content_type="text/html"))
    page.fill("#memotext", "消えては困るメモ")
    page.click("#memoadd")
    page.wait_for_selector("#memoerr >> text=残せませんでした")
    assert page.input_value("#memotext") == "消えては困るメモ"
    page.reload()
    assert page.input_value("#memotext") == "消えては困るメモ"  # 書きかけは、ブラウザに残る
    page.wait_for_selector("#memolist >> text=メモを読み込めませんでした")
    page.unroute("**/api/memos")
    page.click("#memoreload")
    page.wait_for_selector("#memolist >> text=まだメモはありません")


def test_done_memos_are_shown_only_on_request(e2e):  # noqa: F811
    _gh, base, page = e2e
    memo.add("片づけたメモ")
    memo.set_done(memo.listing()["memos"][0]["id"], True)
    page.goto(base + "/memo")
    page.wait_for_selector("#memolist >> text=すべて済みました")
    page.click("#memoall")
    page.click("#memolist >> role=button[name='戻す（残っているメモへ）']")
    page.wait_for_selector("#memocount >> text=残っているメモ（1件）")

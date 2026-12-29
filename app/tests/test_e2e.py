"""画面の E2E テスト（Playwright。#76）。ブラウザの中の JS の動きを、本物のサーバーと偽の GitHub・Claude で確かめる。

- 偽物と作業場所は `ui_tour.py` と同じもの。差し替えは monkeypatch で行い、テストの後に元へ戻す
- Chromium が無いときは、飛ばす（初回だけ `uv run playwright install chromium`）
- CI（環境変数 CI）では、飛ばさずに落とす
- 動かし方: `app/` で `uv run pytest tests/test_e2e.py`（`uv run pytest` にも含まれる）
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest

import monitor
import start
import ui_tour
import web
import web_to_pdf
from tests.axe_helper import assert_accessible

NAME = ui_tour.SAMPLE.stem


@pytest.fixture
def e2e(tmp_path, monkeypatch):
    sync_api = pytest.importorskip("playwright.sync_api")
    pw = sync_api.sync_playwright().start()
    try:
        browser = pw.chromium.launch()
    except sync_api.Error:
        pw.stop()
        why = "Chromium が入っていません（uv run playwright install chromium）"
        if os.environ.get("CI"):  # CI で黙って飛ばすと、E2E テストが走っていないことに気づけない
            pytest.fail(why)
        pytest.skip(why)
    monkeypatch.setattr(web, "MONITOR", monitor.Monitor(remote=False))  # 見張りの状態を、テストごとに新しく
    gh = ui_tour.setup_sandbox(tmp_path / "sandbox", patch=monkeypatch.setattr)
    monkeypatch.setattr(web, "digest_issues", lambda: ([], False))  # 件数を数えるテストに、ツアーのダミーを混ぜない
    srv = ui_tour.serve(patch=monkeypatch.setattr)
    page = browser.new_page(viewport={"width": 1280, "height": 900}, locale="ja-JP")
    page.set_default_timeout(20000)
    try:
        yield gh, f"http://127.0.0.1:{srv.server_port}", page
    finally:
        for proc in web.MONITOR.running.values():
            proc.stop()
        browser.close()
        pw.stop()
        srv.shutdown()


def ready_to_answer(gh):
    """取り込みが終わって、回答待ちになった本を用意する（アップロードを飛ばす）。"""
    folder = start.OUTPUT / "pdf" / NAME
    folder.mkdir(parents=True)
    shutil.copy(ui_tour.SAMPLE, folder / f"{NAME}.pdf")
    return ui_tour.finish_plan(gh, NAME)


def test_a_failed_list_shows_the_reason_and_recovers_by_itself(e2e):
    """一覧の読み込みに失敗しても「読み込み中…」のまま止まらず、理由を出し、自動でやり直して回復する。"""
    _, base, page = e2e
    # JSON でない応答（ログインの画面・502 など）も、失敗として扱う
    bad_gateway = {"status": 502, "body": "<html>Bad Gateway</html>", "content_type": "text/html"}
    page.route("**/api/status", lambda r: r.fulfill(**bad_gateway))
    page.goto(base + "/progress")
    page.wait_for_selector("#list >> text=一覧を読み込めませんでした")
    assert "正しい応答がありませんでした" in page.inner_text("#list")
    assert "読み込み中" not in page.inner_text("#list")
    assert "自動でやり直します" in page.inner_text("#updt")
    page.unroute("**/api/status")
    page.wait_for_selector("#list .empty a")  # 5秒後のやり直しで、空の状態（次にやることへのリンク）になる
    assert page.inner_text("#updt").startswith("最終更新")


def test_an_unconfirmed_check_survives_redrawing_the_answer_panel(e2e):
    """回答パネルを描き直しても、書きかけのチェックは消えない。

    Issue 側で同じ項目が変わったら、Issue 側に合わせて知らせる。
    """
    gh, base, page = e2e
    ready_to_answer(gh)
    page.goto(base + "/progress")
    pane = page.locator(".pane")
    pane.locator(".fchk input").first.wait_for()
    unchecked = pane.locator(
        ".fchk:not(.fswitch) input[type=checkbox]:not(:checked)"
    )  # 丸は選び直しの連鎖があるので、チェックボックスで。「分け方を変えたい」は、後ろの項目を隠すので除く
    mine_text, theirs_text = unchecked.nth(0).get_attribute("data-text"), unchecked.nth(1).get_attribute("data-text")

    def box(text):  # 項目は名前で指す（「未チェックの何番目」は、チェックを付けるとずれる）
        return pane.locator(f'.fchk input[data-text="{text}"]')

    box(mine_text).check()
    box(theirs_text).check()

    number = gh.open[NAME]  # GitHub 側で、2つ目の項目だけを付ける（人がブラウザの外で答えた）
    gh.body[number] = re.sub(r"- \[ \] " + re.escape(theirs_text), "- [x] " + theirs_text, gh.body[number], count=1)
    page.evaluate(f"loadPanel(PANELS[{NAME!r}])")
    page.wait_for_selector(".pmsg >> text=Issue 側で変わった項目が 1 件")

    assert box(mine_text).is_checked()  # 書きかけのチェックは残る
    assert box(theirs_text).is_checked() and box(theirs_text).get_attribute("data-orig") == "1"  # Issue 側に合わせた


def test_from_upload_to_finished_files(e2e):
    """アップロード → 回答 → 確定 → 作業中（自動で更新）→ 完了で、ファイル一覧に「開く」「ダウンロード」が出る。"""
    gh, base, page = e2e
    page.goto(base + "/new")
    page.set_input_files("#file", str(ui_tour.SAMPLE))
    page.get_by_role("button", name="PDF を送る").click()
    page.locator("#msg.ok >> text=を受け取りました").wait_for()
    plan_path = ui_tour.finish_plan(gh, NAME)

    page.goto(base + "/progress")
    card = page.locator("article.book", has_text=NAME)
    card.locator(".fchk").first.wait_for()
    card.locator(".fchk", has_text="実務に使う").locator("input").check()
    card.locator(".fchk", has_text="3色（注意を積極的に）").locator("input").check()
    card.get_by_role("button", name="回答を確定して作業を始める").click()
    page.wait_for_selector("article.book[data-label='作業中']")
    page.wait_for_selector(".toast")  # 確定したことは、右下のお知らせに出る（画面の欄には残さない）
    page.wait_for_selector("#updt >> text=自動で更新")  # 進んでいる資料があるので、自動で更新する

    ui_tour.finish_work(gh, plan_path)
    page.evaluate("refresh()")  # 開いたまま更新する。完了しても、カードは消えず、「完了」と次の行き先（よむ）が出る
    done = page.locator("article.book[data-label='完了']", has_text=NAME)
    done.wait_for()
    title, go = done.locator(".bname"), done.get_by_role("link", name="よむ")
    assert done.locator(".donemark").inner_text() == "完了"
    assert go.get_attribute("href") == f"/chat?name={quote(NAME)}"  # 一覧ではなく、詳細のページへ
    assert done.locator(".stepper, .detail").count() == 0  # 1段で足りる: 工程の図も、同じことを言う文も出さない
    assert done.bounding_box()["height"] <= 80 and go.bounding_box()["x"] > title.bounding_box()["x"]
    page.goto(base + "/progress")  # 開き直すと、完了したものは出ない（「よむ」に移っている）
    page.wait_for_selector("#list .empty")
    assert page.locator("article.book").count() == 0
    page.goto(base + "/library")
    card = page.locator("article.book", has_text=NAME)
    title = card.get_by_role("link", name=NAME)
    title.wait_for()
    assert card.locator(".ctoggle, .dlist").count() == 0  # 一覧では開かない（成果物は、詳細のページ）
    assert card.locator(".src.src-pdf").is_visible()  # 出どころは、タイトルの下に出す
    title.click()
    rows = page.locator("#cfiles .dlist li")
    rows.first.wait_for()
    first = rows.first
    assert first.locator("a[download]").count() == 1  # ダウンロード
    assert first.locator('a[target="_blank"]').count() == 1  # 開く（新しいタブ）
    assert first.locator(".dname a").count() == 0  # ファイル名はリンクにしない
    assert page.get_by_role("link", name="まとめてダウンロード（zip）").is_visible()  # PC では zip を出す


def open_answer_panel(e2e):
    gh, base, page = e2e
    ready_to_answer(gh)
    page.goto(base + "/progress")
    pane = page.locator(".pane")
    pane.locator(".fchk input").first.wait_for()
    return gh, page, pane


def test_single_choice_groups_allow_only_one_and_show_what_is_missing(e2e):
    """「（1つ）」の群は、1つしか選べない丸になる。未回答は「未回答」と「あと n 問」で分かる。"""
    _, page, pane = open_answer_panel(e2e)
    groups = pane.locator("[role=radiogroup]")
    assert groups.count() >= 4  # 目的・使う色・日本語の要約・仕上がり
    for i in range(groups.count()):
        assert groups.nth(i).locator("input[type=checkbox]").count() == 0
        assert groups.nth(i).locator("input[type=radio]").count() >= 2
    assert pane.locator(".fsub", has_text="（1つ）").count() == groups.count()  # 「（1つ）」の群だけが、丸になる
    assert (
        pane.locator(".fsub", has_text="重点にする章").locator("xpath=following::input[1]").get_attribute("type")
        == "checkbox"
    )

    purpose = pane.locator("[role=radiogroup]").first
    purpose.locator("input").nth(0).check()
    purpose.locator("input").nth(1).check()  # 2つ目を選ぶと、1つ目は外れる
    assert purpose.locator("input:checked").count() == 1


def unmark_recommended(gh):
    """推奨のチェックを外す（推奨を最初からチェックする前に作った Issue、または、推奨の無い Issue）。"""
    number = next(iter(gh.body))
    gh.body[number] = re.sub(r"- \[x\] (.*← 推奨)", r"- [ ] \1", gh.body[number])


def assert_recommendations_are_selected(pane):
    """推奨のある丸の設問は、推奨が1つだけ選んである。推奨の無い設問は、選んでおかない。そろっていれば、何も出さず、押せる。"""
    groups = pane.locator("[role=radiogroup]")
    with_rec = 0
    for i in range(groups.count()):
        group = groups.nth(i)
        checked = group.locator(".fchk:has(input:checked)")
        if group.locator(".rec").count():
            with_rec += 1
            assert checked.count() == 1 and checked.locator(".rec").count() == 1
        else:
            assert checked.count() == 0
    assert with_rec >= 2  # 目的・使う色
    assert pane.locator(".miss:visible").count() == 0
    assert (
        pane.locator(".remain").is_hidden() and pane.locator(".go").is_enabled()
    )  # 足りないものが無いので、何も出さない
    return groups


def test_an_old_issue_without_checks_still_shows_the_recommendations_selected(e2e):
    """推奨のチェックが無い古い Issue でも、画面は推奨を選んで見せる。Issue は、確定を押すまで変わらない。"""
    gh, base, page = e2e
    ready_to_answer(gh)
    unmark_recommended(gh)
    before = dict(gh.body)
    page.goto(base + "/progress")
    pane = page.locator(".pane")
    pane.locator(".fchk input").first.wait_for()
    assert_recommendations_are_selected(pane)
    assert gh.body == before


def test_recommended_items_are_checked_in_the_issue_and_the_form(e2e):
    """推奨は、Issue でも画面でも、最初から選んである（スマホで Issue に答えても、PC の画面でも同じ）。"""
    gh, page, pane = open_answer_panel(e2e)
    assert len(re.findall(r"- \[x\] .*← 推奨", next(iter(gh.body.values())))) >= 2
    groups = assert_recommendations_are_selected(pane)
    assert_accessible(page, state="回答パネル（推奨を選んだ状態）")

    purpose = groups.first  # 別のものに選び直すと、推奨は外れる。描き直し（定期更新）でも、選び直しは消えない
    other = purpose.locator(".fchk:not(:has(.rec)) input").first
    other.check()
    page.evaluate("loadPanel(document.querySelector('.pane'))")
    page.wait_for_function("!document.querySelector('.pane').dataset.loading")
    assert other.is_checked() and purpose.locator("input:checked").count() == 1

    pane.locator(".go").click()
    page.wait_for_selector("article.book[data-label='作業中']")
    issue = next(iter(gh.body.values()))
    assert "- [x] 概要をつかむ" in issue  # 選び直した内容が写った（推奨の「実務に使う」は外れた）
    assert "- [x] 実務に使う" not in issue


def test_missing_answers_are_named_above_the_button_and_the_button_is_disabled(e2e):
    """足りない項目は、ボタンの上に具体的に出し、ボタンは押せない。そろえば、何も出さず、押せる。"""
    gh, base, page = e2e
    ready_to_answer(gh)
    number = next(iter(gh.body))
    gh.body[number] = re.sub(r"- \[x\] (.*) ← 推奨", r"- [ ] \1", gh.body[number])  # 推奨の無い質問
    page.goto(base + "/progress")
    pane = page.locator(".pane")
    pane.locator(".fchk input").first.wait_for()
    remain, go = pane.locator(".remain"), pane.locator(".go")
    assert "「目的」" in remain.inner_text() and "「使う色」" in remain.inner_text()  # 対象は、★が最初から付いている
    assert go.is_disabled() and pane.locator(".miss:visible").count() == 2
    assert_accessible(page, state="回答パネル（足りない項目を出した状態）")
    assert remain.bounding_box()["y"] < go.bounding_box()["y"]  # ボタンの上に出す
    pane.locator("[role=radiogroup]").first.locator("input").first.check()
    assert "「使う色」" in remain.inner_text() and "「目的」" not in remain.inner_text() and go.is_disabled()
    pane.locator("[role=radiogroup]").nth(3).locator(
        "input"
    ).first.check()  # 並びは、目的・仕上がり・日本語の要約・使う色
    assert remain.is_hidden() and go.is_enabled() and pane.locator(".miss:visible").count() == 0


def test_the_form_hides_internal_ids_and_explains_the_stars(e2e):
    _, page, pane = open_answer_panel(e2e)
    assert pane.locator(".form code").count() == 0  # 章の内部の名前（ID）は出さない
    assert re.search(r"[(（]`?[a-z]\d", pane.locator(".form").inner_text()) is None
    assert "★" in pane.locator(".aguide").inner_text() and "推奨" in pane.locator(".aguide").inner_text()
    card = page.locator("article.book")  # 状況は、説明文で伝える。工程の図も、右上の名前のタグも出さない
    assert page.locator(".tag").count() == 0 and card.get_attribute("data-label") == "回答待ち"
    assert card.locator(".stepper").count() == 0 and card.locator(".detail").is_visible()
    assert "コメントに書く" not in pane.locator(".form").inner_text()  # 画面では、「補足」と呼ぶ
    assert "下の補足に書く" not in pane.locator(".form").inner_text()  # スイッチを入れれば欄が出るので、場所は書かない


def test_asking_to_change_the_split_renames_the_button_and_needs_a_note(e2e):
    """「分け方を変えたい」を付けると、ボタンの名前が変わる。補足が空なら、送る前に知らせる（何も書き込まない）。"""
    gh, page, pane = open_answer_panel(e2e)
    go = pane.locator(".go")
    assert go.inner_text() == "回答を確定して作業を始める"
    before = dict(gh.body)
    pane.locator(".fchk", has_text="分け方を変えたい").locator("input").check()
    assert go.inner_text() == "分け方の変更を伝える"
    assert pane.locator(".miss:visible").count() == 0  # 変えたいときは、ほかの回答は要らない
    assert go.is_disabled() and pane.locator(".remain").is_hidden()  # 補足が空
    assert pane.get_by_role("textbox", name="希望する分け方").get_attribute("required") is not None
    assert pane.get_by_role("switch", name="分け方を変えたい").is_checked()  # ほかの設問と違い、スイッチ
    assert pane.locator("[role=radiogroup]:visible").count() == 0  # 2以降の設問は出さない
    assert_accessible(page, state="回答パネル（分け方を変えたい・補足が空）")
    assert gh.body == before  # Issue には、何も書いていない
    pane.locator("textarea.note").fill("2章と3章を1つにまとめたい")
    assert go.is_enabled()  # 書けば、伝えられる
    pane.locator("textarea.note").fill("")
    pane.locator(".fchk", has_text="分け方を変えたい").locator("input").uncheck()
    assert go.inner_text() == "回答を確定して作業を始める"
    assert pane.locator("[role=radiogroup]:visible").count() > 0  # 戻すと、設問もまた出る


def test_the_new_page_keeps_the_intake_open_while_importing(e2e):
    """取り込み中でも、続けて送れる（案づくりは2本まで並行する）。取り込み中のものが無いあいだは、その欄を出さない。"""
    gh, base, page = e2e
    page.goto(base + "/new")
    page.locator("#intake").wait_for()
    assert page.locator("#importsec").is_hidden()  # 取り込み中のものが無いあいだは、その欄を出さない
    assert page.locator("#nav-ask").is_hidden()  # 答えを待つ質問が無いあいだは、ナビの「こたえる」に件数を出さない
    assert "送ると" in page.locator("#nextstep").inner_text()  # 流れは全部並べず、次の一歩だけ
    page.set_input_files("#file", str(ui_tour.SAMPLE))
    page.get_by_role("button", name="PDF を送る").click()
    page.locator("article.book", has_text=NAME).wait_for()  # 受け取ると、取り込み中の欄が出る
    assert page.locator("#importsec").is_visible()
    assert page.locator("#intake").is_visible() and page.locator("#uploadbox").is_visible()
    assert page.locator("#file").is_enabled()
    assert page.locator("#msg.ok").is_visible()  # 送り終えたら、完了の文が出る（開き直すと消える）
    assert "「こたえる」に件数が出ます" in page.locator("#msg").inner_text()
    assert page.locator("#nav-ask").is_hidden()  # 質問を用意している最中は、件数を出さない
    assert "ここで待たなくても" in page.locator("#nextstep").inner_text()
    assert "続けて、次のものも送れます" in page.locator("#nextstep").inner_text()
    ui_tour.finish_plan(gh, NAME)  # 取り込みが終わる（質問の用意ができて、「こたえる」に件数が出る）
    page.goto(base + "/new")
    page.locator("#intake").wait_for()
    assert page.locator("#importsec").is_hidden()  # 完了後は、その欄は消える
    assert page.locator("#nextstep").inner_text() == ""
    assert page.locator("#msg").inner_text() == ""  # 開き直すと、完了の文は消える
    from playwright.sync_api import expect

    expect(page.locator("#nav-ask-n")).to_have_text("1")  # 代わりに、ナビの「こたえる」に、答えを待っている件数が出る
    assert "答えを待っているもの 1 件" in page.locator("#nav-ask-sr").text_content()
    assert page.locator('.tabs a[href="/progress"]').get_attribute("href") == "/progress"


def test_the_new_page_can_be_used_before_the_status_arrives(e2e):
    """送る欄は、状況の取得を待たない。待っているのは一覧だけだと分かるようにする。読み込めなくても、使える。"""
    _, base, page = e2e
    held = []
    page.route("**/api/status", lambda route: held.append(route))  # 応答を止めておく
    page.goto(base + "/new")
    page.locator("#boot").wait_for()
    assert "取り込み中のもの" in page.locator("#boot").inner_text()
    assert page.locator("#uploadbox").is_visible() and page.locator("#file").is_enabled()
    page.get_by_role("radio", name="テキスト").check()
    assert page.locator("#pane-text").is_visible()
    assert page.locator("#nextstep").inner_text() == ""  # 状況で変わる案内は、分かってから出す
    assert page.locator("#nav-ask-n").inner_text() == ""
    held[0].continue_()
    page.unroute("**/api/status")
    page.locator("#boot").wait_for(state="hidden")
    assert "送ると" in page.locator("#nextstep").inner_text()
    page.route("**/api/status", lambda route: route.abort())  # つながらないとき
    page.goto(base + "/new")
    page.locator("#boot").wait_for(state="hidden")  # 「確かめています」で止めない
    assert page.locator("#uploadbox").is_visible()
    page.unroute("**/api/status")


def test_something_sent_before_the_first_status_arrives_is_listed(e2e):
    """最初の取得の途中で送っても、送る前の古い状況のまま残らず、取り直して一覧に出す。"""
    _, base, page = e2e
    held = []

    def hold_first(route):
        if held:
            route.continue_()
        else:
            held.append((route, route.fetch()))  # 送る前の状況を取っておき、あとで返す

    page.route("**/api/status", hold_first)
    page.goto(base + "/new")
    page.set_input_files("#file", str(ui_tour.SAMPLE))
    page.get_by_role("button", name="PDF を送る").click()
    page.locator("#msg.ok").wait_for()
    route, stale = held[0]
    route.fulfill(response=stale)
    page.locator("article.book", has_text=NAME).wait_for(timeout=4000)


def test_the_notification_comes_after_the_screen_is_drawn(e2e):
    """通知を見て開いた画面が「読み込み中…」のまま、にならない。通知は、カードと回答の欄を描き終えてから出す。"""
    gh, base, page = e2e
    page.add_init_script(
        """
        window.__notes = [];
        class N { constructor(title, opt) { window.__notes.push({title, body: opt.body,
          cards: document.querySelectorAll('article.book').length,
          form: document.querySelectorAll('.pane .form input').length,
          loading: document.querySelectorAll('.pane .form .hint').length}); } }
        N.permission = 'granted'; N.requestPermission = async () => 'granted';
        window.Notification = N;
        """
    )
    page.goto(base + "/progress")
    page.wait_for_selector("#list .empty a")  # 何も無い状態で開いておく
    ready_to_answer(gh)
    page.evaluate("refresh()")  # 質問ができた
    page.wait_for_function("window.__notes.length > 0")
    note = page.evaluate("window.__notes[0]")
    assert note["cards"] == 1 and note["form"] > 0 and note["loading"] == 0  # 描き終えて、質問も読み込めてから
    assert "質問ができました" in note["body"]


def test_clicking_a_notification_opens_the_book(e2e):
    """通知を押すと、その資料のカードへ移る。入力欄に手を付けているときは、別のページへ切り替えない。"""
    gh, base, page = e2e
    page.add_init_script(
        """
        window.__notes = [];
        class N { constructor() { window.__notes.push(this); } close() {} }
        N.permission = 'granted'; N.requestPermission = async () => 'granted';
        window.Notification = N;
        """
    )
    page.goto(base + "/library")
    page.wait_for_selector("#list .empty")
    ready_to_answer(gh)
    page.evaluate("refresh()")
    page.wait_for_function("window.__notes.length > 0")
    page.evaluate("window.__notes[0].onclick()")  # 別のページの通知は、「こたえる」へ移る
    page.wait_for_url("**/progress*")
    page.wait_for_function("document.activeElement.matches('article.book')")
    assert page.url == base + "/progress"  # ?book= は残さない（読み込み直しで、もう一度移らない）

    page.locator(".pane textarea.note").fill("書きかけ")
    page.evaluate("openBook('別の資料', '完了')")
    page.get_by_role("link", name="この資料を開く（新しいタブ）").wait_for()
    assert page.url == base + "/progress" and page.locator(".pane textarea.note").input_value() == "書きかけ"


def test_the_notification_link_finds_a_finished_book_on_a_later_page(e2e):
    """通知の URL（?book=）は、絞り込みが残っていても、その資料のあるページを開き、中身を出す。"""
    _, base, page = e2e
    books = [
        {
            "name": f"本{i:02}",
            "label": "完了",
            "answered_at": f"2026-01-{30 - i:02}",
            "files": [{"name": "a.pdf", "url": "/files/a", "size": 1}],
        }  # 詳細のページが無く、一覧で開くもの
        for i in range(15)
    ]
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": books}))
    page.goto(base + "/library?q=%E7%84%A1%E3%81%84%E8%A8%80%E8%91%89&book=%E6%9C%AC12")
    page.wait_for_function("document.activeElement.matches('article.book')")
    card = page.locator("article.book:focus")
    assert "本12" in card.inner_text() and card.locator(".ctoggle").get_attribute("aria-expanded") == "true"
    assert page.inner_text("#pnum") == "2 / 2" and page.input_value("#q") == ""


def test_the_notification_of_a_finished_book_opens_its_detail_page(e2e):
    """完了の通知（URL の ?book=・画面の通知）は、一覧でなく、その資料の詳細のページを開く。選びかけは消さない。"""
    _, base, page = e2e
    books = [{"name": "本 1", "label": "完了", "chat": True, "issue_state": "open"}]
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": books}))
    detail = f"{base}/chat?name={quote('本 1')}"
    page.goto(f"{base}/library?book={quote('本 1')}")
    page.wait_for_url(detail)

    page.goto(base + "/library")
    page.locator("article.book").wait_for()
    page.evaluate("openBook('本 1', '完了')")  # 「よむ」を開いているときの通知
    page.wait_for_url(detail)

    page.goto(base + "/library")
    page.locator(".pickbox").check()
    page.evaluate("openBook('本 1', '完了')")
    page.get_by_role("link", name="この資料を開く（新しいタブ）").wait_for()
    assert page.url == base + "/library" and page.locator(".pickbox").is_checked()


def test_the_notification_text_does_not_name_a_pdf(e2e):
    """成果物が PDF とは限らない（サマリー Issue のみ）ので、通知の文言は成果物の名前を書かない。"""
    assert "PDF" not in web.NOTIFY_TEXT["完了"]
    _, base, page = e2e
    page.goto(base + "/progress")
    assert "PDF" not in page.evaluate("NOTIFY['完了']")


def _wait_muted(page, expected):
    """画面が伝えた通知のオン・オフが、サーバーに届くのを待つ。"""
    for _ in range(100):
        if web._notify_muted is expected:
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"サーバーの通知の設定が {expected} にならない")


def test_the_theme_and_notification_live_in_the_settings_panel(e2e):
    """テーマと通知は、歯車の下のパネルにスイッチでまとめる。通知が未設定のときだけ、歯車に点が付く。"""
    _, base, page = e2e
    page.add_init_script(
        """
        class N {}
        N.permission = 'default'; N.requestPermission = async () => { N.permission = 'granted'; return 'granted'; };
        window.Notification = N;
        """
    )
    page.goto(base + "/library")
    gear = page.get_by_role("button", name="設定（通知が未設定）")
    assert page.locator("#gear-dot").is_visible() and page.locator("#setpanel").is_hidden()
    assert page.locator("footer").is_hidden()  # 出すものが無ければ、画面の下の欄ごと出さない
    gear.click()
    assert page.get_by_role("switch", name="ダークモード").is_visible()
    assert_accessible(page, state="設定（通知が未設定）")
    switch = page.get_by_role("switch", name="通知")
    assert switch.get_attribute("aria-checked") == "false"
    switch.click()  # 初めてオンにすると、ブラウザの許可を聞く
    page.wait_for_selector("#notify-sw[aria-checked=true]")
    assert page.locator("#gear-dot").is_hidden()
    assert_accessible(page, state="設定（通知がオン）")
    switch.click()  # オフにすると、許可はそのまま、通知を出さない。サーバー（Windows の通知）にも伝える
    page.wait_for_function("localStorage.getItem('notify') === 'off'")
    assert switch.get_attribute("aria-checked") == "false" and page.locator("#gear-dot").is_hidden()
    _wait_muted(page, True)
    switch.click()
    _wait_muted(page, False)
    page.keyboard.press("Escape")
    assert page.locator("#setpanel").is_hidden()


def test_the_menu_shows_the_count_without_urging_to_answer(e2e):
    """答え待ちはナビの件数で分かる。「こたえる」へ進むように促す案内は出さない（必ず進むものではない）。"""
    from playwright.sync_api import expect

    gh, base, page = e2e
    ready_to_answer(gh)
    page.goto(base + "/")
    expect(page.locator("#nav-ask-n")).to_have_text("1")
    expect(page.get_by_text("進んでください")).to_have_count(0)


def test_pdf_is_checked_before_sending_like_the_url(e2e):
    """PDF も URL と同じく、選んだだけでは送らない。送る一覧で確かめて、「PDF を送る」を押したときだけ送る。"""
    gh, base, page = e2e
    page.goto(base + "/new")
    send = page.locator("#sendgo")
    assert send.is_hidden()  # 選ぶまでは、送るボタンを出さない
    page.set_input_files("#file", [str(ui_tour.SAMPLE)])
    page.locator("#staged").wait_for()
    assert ui_tour.SAMPLE.name in page.locator("#stagedlist").inner_text()
    assert "まだ送っていません" in page.locator("#staged-t").inner_text()
    assert_accessible(page, state="わたす（PDF を選んだ一覧）")
    assert (
        page.locator("article.book").count() == 0 and not (start.INBOX / ui_tour.SAMPLE.name).exists()
    )  # 送っていない
    page.get_by_role("button", name="選び直す").click()
    assert page.locator("#staged").is_hidden() and send.is_hidden()
    page.set_input_files("#file", {"name": "memo.txt", "mimeType": "text/plain", "buffer": b"x"})
    page.wait_for_selector("#msg >> text=PDF ではないので、選べません")
    assert page.locator("#staged").is_hidden()
    page.get_by_role("radio", name="Web ページの URL").check()
    assert send.is_visible() and send.inner_text() == "URL を送る"  # 送るボタンは1つ。名前だけ、取り込み方に合わせる
    page.get_by_role("radio", name="PDF", exact=True).check()
    assert send.is_hidden()


def test_the_chosen_mode_matches_the_form_after_back_and_forward(e2e):
    """戻る・進むでブラウザが取り込み方の選択を戻しても、出る欄と送るボタンは、選択に合う。"""
    gh, base, page = e2e
    page.goto(base + "/")
    page.goto(base + "/new")
    page.locator("#intake").wait_for()
    page.get_by_role("radio", name="Web ページの URL").check()
    page.go_back()
    page.go_forward()
    page.locator("#intake").wait_for()
    checked = page.locator("input[name=mode]:checked").get_attribute("value")
    assert page.locator("#urlform").is_visible() == (checked == "url")
    assert page.locator("#pane-pdf").is_visible() == (checked == "pdf")
    assert page.locator("#sendgo").is_visible() == (checked == "url")


def open_url_form(page, base):
    page.goto(base + "/new")
    page.locator("#intake").wait_for()
    page.get_by_role("radio", name="Web ページの URL").check()
    return page.locator("#urlform .urlrow:not([hidden])")


def test_up_to_three_urls_can_be_sent_at_once(e2e, monkeypatch):
    """URL は、1度に3つまで。欄は「URLを1つ追加」で増やし、1つずつ順に送って、受け付けた欄は空に戻る。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)  # 名前は引かない
    rows = open_url_form(page, base)
    add = page.get_by_role("button", name="URLを1つ追加")
    assert rows.count() == 1 and "あと2つ" in add.inner_text()
    add.click()
    add.click()
    assert rows.count() == 3 and add.is_hidden()
    assert "3つまで" in page.locator("#urlmax").inner_text()  # 増やせないときは、ボタンを隠して、理由を出す
    assert_accessible(page, state="わたす（URL 欄を3つ出した状態）")
    for i, field in enumerate(["#url", "#url2", "#url3"]):
        page.fill(field, f"https://example.com/posts/article-{i + 1}")
    page.get_by_role("button", name="URL を送る").click()
    page.locator("#msg.ok >> text=を受け付けました").wait_for()
    assert len(web_to_pdf.pending_requests(start.INBOX)) == 3
    assert "3件を受け付けました" in page.locator("#msg").inner_text()  # 完了の文は、画面に残る（開き直すと消える）
    # 読みやすいように、見出し・受け付けたものの一覧・このあとの流れ（1文ずつの行）に分けて出す
    assert page.locator("#msg .done-body > strong").inner_text() == "3件を受け付けました"
    assert page.locator("#msg li").all_inner_texts() == [f"article-{i}" for i in (1, 2, 3)]
    assert page.locator("#msg .done-body > p").count() == 2
    # 受け付けたら、欄は空に戻って、すぐ次を入れられる
    assert rows.count() == 1 and page.input_value("#url") == "" and page.input_value("#urlname") == ""
    assert page.locator("#url").is_enabled() and page.locator("#sendgo").is_enabled()
    # 変換に失敗したものは、一覧のカードに、どの URL かと理由が出る
    pending = {web_to_pdf.request_name(p): p for p in web_to_pdf.pending_requests(start.INBOX)}
    assert len(pending) == 3
    for path in pending.values():
        web_to_pdf.fail(start.INBOX, path, "ページを開けませんでした")
    for _ in range(15):  # 更新の途中で押すと、古い結果になることがある。反映されるまで、押し直す
        page.get_by_role("button", name="今すぐ更新").click()
        if page.locator("#list >> text=ページを開けませんでした").count() == 3:
            break
        page.wait_for_timeout(500)
    page.locator("#list >> text=URL: https://example.com/posts/article-1").wait_for()


def test_an_item_waiting_for_a_slot_says_so_without_a_spinner(e2e):
    """枠が埋まっていて順番を待つ資料は、そう書き、回る印は出さない。"""
    _, base, page = e2e

    def queued(route):
        data = route.fetch().json()
        data["books"] = [
            {
                "name": "待っている本",
                "label": "取り込み中",
                "queued": True,
                "detail": "順番待ちです。ほかの資料の案ができ次第、始めます",
            },
            {"name": "作成中の本", "label": "取り込み中", "detail": "PDF を受け取りました"},
        ]
        route.fulfill(json=data)

    page.route("**/api/status", queued)
    page.goto(base + "/new")
    waiting = page.locator("article.book", has_text="待っている本")
    waiting.wait_for()
    assert "順番待ちです" in waiting.inner_text()
    other = page.locator("article.book", has_text="作成中の本")
    assert waiting.locator(".bar").count() == 0 and other.locator(".bar").count() == 1
    page.unroute("**/api/status")


def test_the_url_field_tells_a_malformed_url_right_below_it_on_blur(e2e):
    """URL の形でないまま欄を離れると、欄のすぐ下に知らせる。空欄と正しい URL には出さない。"""
    _, base, page = e2e
    open_url_form(page, base)
    bad = page.locator("#url-bad")
    page.fill("#url", "example.com/a")
    assert bad.inner_text() == ""  # 入力している間は出さない
    page.locator("#url").blur()
    assert "URL の形になっていません" in bad.inner_text()
    assert page.locator("#url").get_attribute("aria-invalid") == "true"
    color = "getComputedStyle(document.querySelector('#url')).backgroundColor"
    assert page.evaluate(color) != page.evaluate(color.replace("#url", "#urlname"))  # 欄の地も、薄い赤になる
    assert_accessible(page, state="わたす（URL の形が違う状態）")
    page.fill("#url", "https://example.com/a")
    page.locator("#url").blur()
    assert bad.inner_text() == "" and page.locator("#url").get_attribute("aria-invalid") is None
    page.fill("#url", "")
    page.locator("#url").blur()
    assert bad.inner_text() == ""
    page.fill("#url", "abc")
    page.get_by_role("button", name="URLを1つ追加").click()  # 文が出てボタンがずれても、クリックは効く
    page.locator("#url-bad >> text=URL の形になっていません").wait_for()  # ボタンを離したあとに出る
    assert page.locator("#url2").is_visible()


def test_the_url_file_switch_is_off_by_default_and_off_means_the_file_is_not_used(e2e):
    """URL のファイルは、スイッチを ON にしたときだけ出して使う。入力欄は、ON の間は出さない。"""
    _, base, page = e2e
    open_url_form(page, base)
    switch = page.get_by_role("switch", name="URL を書いたファイルで、まとめて送る")
    assert not switch.is_checked() and page.locator("#urlfile-l").is_hidden()
    switch.check()
    assert page.locator("#urlfile-l").is_visible()
    for hidden in ("#url", "#urlname", "#addurl"):
        assert page.locator(hidden).is_hidden()
    page.get_by_role("button", name="URL を送る").click()
    assert "ファイルを選んでください" in page.locator("#urlerr").inner_text()
    page.set_input_files(
        "#urlfile", files=[{"name": "list.txt", "mimeType": "text/plain", "buffer": b"https://example.com/a\n"}]
    )
    page.locator("#urlstaged").wait_for()
    assert_accessible(page, state="わたす（URL のファイルを選んだ状態）")
    switch.uncheck()
    assert page.locator("#urlstaged").is_hidden() and page.locator("#url").is_visible()
    switch.check()
    assert page.locator("#urlstaged").is_visible()  # 選んだものは、残っている


def test_the_url_form_checks_the_input_before_sending_and_lets_you_undo(e2e, monkeypatch):
    """空・名前だけ・同じ URL は、送る前に断る。追加した欄は、消して戻せる。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    open_url_form(page, base)
    send = page.get_by_role("button", name="URL を送る")
    err = page.locator("#urlerr")
    send.click()
    assert "URL を入れてください" in err.inner_text()
    page.fill("#urlname", "名前だけ")
    send.click()
    assert "URL を入れてください" in err.inner_text()
    page.fill("#url", "https://example.com/a")
    page.get_by_role("button", name="URLを1つ追加").click()
    send.click()
    assert "2つ目の URL を入れてください" in err.inner_text()  # 出している欄は、どれも必須（空のままでは送らない）
    assert (
        "必須" in page.locator("label[for=url2]").inner_text()
        and page.locator("#url2").get_attribute("required") is not None
    )
    page.fill("#url2", "https://example.com/a")
    send.click()
    assert "同じ URL が2つあります" in err.inner_text()
    assert not web_to_pdf.pending_requests(start.INBOX)  # 断ったので、何も送っていない
    remove, field = page.get_by_role("button", name="この URL を消す（2つ目）"), page.locator("#url2")
    assert remove.bounding_box()["y"] < field.bounding_box()["y"]  # 「追加」の近く（組の下）には置かない
    page.get_by_role("button", name="この URL を消す（2つ目）").click()
    assert page.locator("#url2").is_hidden() and page.locator("#url").input_value() == "https://example.com/a"
    assert (
        page.evaluate("document.activeElement.id") == "addurl"
    )  # 消したあとは、「追加」に戻る（フォーカスを失わない）


def test_a_url_batch_that_stops_halfway_says_how_far_it_got(e2e, monkeypatch):
    """途中で受け付けられない URL があっても、そこまでの結果を書き、受け付けていない欄の入力は残す。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    open_url_form(page, base)
    page.get_by_role("button", name="URLを1つ追加").click()
    page.fill("#url", "https://example.com/first")
    page.fill("#urlname", "同じ名前")
    page.fill("#url2", "https://example.com/second")
    page.fill("#urlname2", "同じ名前")  # 2つ目は、名前が重なるので、受け付けられない
    page.get_by_role("button", name="URL を送る").click()
    page.locator("#replacedlg").wait_for()  # 同じ名前があるので、画面の中央に警告が出る
    assert "同じ名前" in page.locator("#replacedlg-t").inner_text()
    page.get_by_role("button", name="キャンセル").click()
    page.wait_for_selector("#msg >> text=受け付けられませんでした")
    text = page.locator("#msg").inner_text()
    assert "（2/2件目）" in text and "https://example.com/second" in text  # どの URL かを書く
    assert "受け付けたもの: 同じ名前" in text and "入力に残してあります" in text
    # 受け付けた欄は消えて、断られた欄だけが、上に詰まって残る
    assert page.input_value("#url") == "https://example.com/second" and page.locator("#url2").is_hidden()
    assert "受け付けられませんでした" in page.locator("#url-fail").inner_text()
    assert len(web_to_pdf.pending_requests(start.INBOX)) == 1


def test_a_taken_url_name_asks_and_replaces_on_rerun(e2e, monkeypatch):
    """同じ名前の URL を送ると警告が出て、「再実行」で取り込み直す（先に受け付けた取り込み待ちは、置き換わる）。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    open_url_form(page, base)
    page.get_by_role("button", name="URLを1つ追加").click()
    page.fill("#url", "https://example.com/old")
    page.fill("#urlname", "同じ名前")
    page.fill("#url2", "https://example.com/new")
    page.fill("#urlname2", "同じ名前")
    page.get_by_role("button", name="URL を送る").click()
    page.locator("#replacedlg").wait_for()
    assert_accessible(page, "#replacedlg", state="置き換えの確認ダイアログ")
    page.get_by_role("button", name="再実行").click()
    page.wait_for_selector("#msg >> text=受け付けました")
    request = json.loads(web_to_pdf.request_path(start.INBOX, "同じ名前").read_text(encoding="utf-8"))
    assert request["url"] == "https://example.com/new"


def open_replace_dialog(page, base):
    """取り込み済みの名前と同じ URL を送って、置き換えの確認ダイアログを開く。送るボタンを返す。"""
    folder = start.OUTPUT / "pdf" / "同じ名前"  # 完了した本（作業中だと、入力欄が隠れる）
    (folder / "highlights").mkdir(parents=True)
    plan = {"split": {"approved": ["p1-9"]}, "articles": [{"id": "p1-9", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "highlights" / "p1-9.json").write_text("{}", encoding="utf-8")
    (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
    (folder / "digest.json").write_text(json.dumps({"issue": 7, "repo": "me/books"}), encoding="utf-8")
    open_url_form(page, base)
    page.fill("#url", "https://example.com/new")
    page.fill("#urlname", "同じ名前")
    send = page.get_by_role("button", name="URL を送る")
    send.click()
    page.locator("#replacedlg").wait_for()
    return send


def test_the_replace_dialog_starts_on_cancel_and_keeps_the_focus_inside(e2e, monkeypatch):
    """確認ダイアログは、安全な「キャンセル」にフォーカスして開く。Tab を押し続けても、ダイアログの外に出ない。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    open_replace_dialog(page, base)
    # 最後のボタンの次の Tab は、ブラウザ本体に出る（body）。背景のページの要素には、決して移らない
    inside = "document.activeElement === document.body || document.activeElement.closest('#replacedlg') !== null"
    assert page.evaluate("document.activeElement.id") == "rep-no"
    seen = set()
    for _ in range(6):  # ボタンは2つ。何周しても、外の要素には出ない
        page.keyboard.press("Tab")
        assert page.evaluate(inside)
        seen.add(page.evaluate("document.activeElement.id"))
    assert {"rep-no", "rep-yes"} <= seen  # 2つのボタンの間を行き来する
    for _ in range(3):
        page.keyboard.press("Shift+Tab")
        assert page.evaluate(inside)


def test_escape_closes_the_replace_dialog_sends_nothing_and_returns_the_focus(e2e, monkeypatch):
    """Esc は「キャンセル」と同じ（1本も送らない・入力は残る）。閉じたあと、フォーカスは押したボタンに戻る。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    send = open_replace_dialog(page, base)
    page.keyboard.press("Escape")
    page.wait_for_function("!document.querySelector('#replacedlg').open")
    page.wait_for_selector("#msg >> text=キャンセルしました")  # 文は、閉じた直後でなく、close の処理のあとに出る
    assert page.locator("#msg").inner_text().startswith("キャンセルしました")
    assert page.input_value("#url") == "https://example.com/new"  # 入力は残る
    assert page.evaluate("document.activeElement.textContent.trim()") == send.inner_text().strip()
    assert page.evaluate("document.activeElement.closest('#replacedlg')") is None
    assert len(web_to_pdf.pending_requests(start.INBOX)) == 0  # 1本も送っていない


def test_the_cancel_button_and_escape_do_the_same_thing(e2e, monkeypatch):
    """マウスの「キャンセル」も、Esc と同じ結果（閉じて、送らず、フォーカスが戻る）。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    send = open_replace_dialog(page, base)
    page.get_by_role("button", name="キャンセル").click()
    page.wait_for_function("!document.querySelector('#replacedlg').open")
    page.wait_for_selector("#msg >> text=キャンセルしました")  # 文は、閉じた直後でなく、close の処理のあとに出る
    assert page.locator("#msg").inner_text().startswith("キャンセルしました")
    assert page.evaluate("document.activeElement.textContent.trim()") == send.inner_text().strip()


def test_the_library_lists_the_most_recently_answered_first(e2e):
    """「よむ」は、答えた順の新しいものが上。PDF を作らない仕上がり（サマリー Issue のみ）も、同じ基準で並ぶ。"""
    _, base, page = e2e

    def finished(name, answered, *, pdf_at=None):
        folder = start.OUTPUT / "pdf" / name
        (folder / "highlights").mkdir(parents=True)
        plan = {"split": {"approved": ["p1-9"]}, "articles": [{"id": "p1-9", "title": "A", "target": True}]}
        (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
        (folder / "highlights" / "p1-9.json").write_text("{}", encoding="utf-8")
        if pdf_at:  # 古い本: 答えの記録が無く、PDF の更新日時だけが完了の目安
            (folder / f"{name}.pdf").write_bytes(b"%PDF")  # 元の PDF（これが無い作業フォルダは、一覧に出ない）
            (folder / "マーカー付き").mkdir()
            pdf = folder / "マーカー付き" / "A.pdf"
            pdf.write_bytes(b"%PDF")
            os.utime(pdf, (pdf_at, pdf_at))
            return
        # 「サマリーIssueのみ」は、仕上げたあと PDF を消す。PDF が無くても、一覧に出る
        (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
        (folder / "digest.json").write_text(json.dumps({"issue": 7, "repo": "me/books"}), encoding="utf-8")
        os.utime(folder / "reading.json", (answered, answered))

    day = 86400
    now = time.time()
    finished("サマリーだけの少し前の本", now - 4 * day)
    finished("サマリーだけの新しい本", now - 1 * day)
    finished("PDF で作った古い本", 0, pdf_at=now - 10 * day)
    page.goto(base + "/library")
    page.locator("article.book").first.wait_for()
    names = page.locator("article.book .bname").all_inner_texts()
    assert_accessible(page, state="よむ（完了した本の一覧）")
    assert names == ["サマリーだけの新しい本", "サマリーだけの少し前の本", "PDF で作った古い本"]
    newest = page.locator("article.book").first
    assert page.locator("#list .ctoggle").count() == 0  # 詳細のページがある資料は、一覧で開かない
    newest = page.locator("article.book").first
    title = newest.get_by_role("link", name="サマリーだけの新しい本", exact=True)  # タイトルは、詳細を確認するページへ
    assert title.get_attribute("href").startswith("/chat?name=") and title.get_attribute("target") is None
    assert newest.get_by_role("link", name="サマリー Issue").count() == 0  # 詳細のページから開くので、一覧には出さない


def test_the_library_card_has_no_fold_and_the_detail_page_has_the_results(e2e):
    """詳細のページがある資料は、一覧で開かない。要約・参考文献・PDF・利用費の目安は、詳細のページで見る。"""
    _, base, page = e2e
    folder = start.OUTPUT / "pdf" / "詳しい本"
    (folder / "summaries").mkdir(parents=True)
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "p1.json").write_text("{}", encoding="utf-8")
    summary = {"title": "税率", "summary": "本文"}
    (folder / "summaries" / "p1.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    (folder / "マーカー付き").mkdir()
    (folder / "詳しい本.pdf").write_bytes(b"%PDF-")
    (folder / "マーカー付き" / "詳しい本_p1.pdf").write_bytes(b"%PDF-")
    run = {"kind": "work", "seconds": 90, "cost_usd": 0.5}
    (folder / "usage.json").write_text(json.dumps([run]), encoding="utf-8")
    page.route("**/api/status", lambda r: r.continue_())
    page.goto(base + "/library")
    card = page.locator("article.book", has_text="詳しい本")
    card.wait_for()
    assert card.locator(".ctoggle, .summ, .deliver, .usage, .bbody").count() == 0
    card.get_by_role("link", name="詳しい本").click()
    page.locator("#cmain").wait_for()
    assert page.locator("#cfiles").get_by_role("link", name="詳しい本_p1.pdf をダウンロード").is_visible()
    assert page.locator("#cuse summary", has_text="利用費の目安").is_visible()
    assert page.locator("#csum").inner_text().strip()
    assert_accessible(page, state="詳細（成果物と利用費の目安）")
    order = page.locator("#cdtabs [role=tab]").evaluate_all("els => els.map(e => e.firstChild.data)")
    assert order == ["質問", "動画", "過去の資料"]


def test_the_hover_areas_of_a_library_card_match(e2e):
    """左のチェック・タイトルの帯・右のピンは、ポインターを載せたときに色が付く範囲の、上下の高さと端からの余白がそろう。"""
    _, base, page = e2e
    url = "https://github.com/me/books/issues/1"
    book = {"name": "そろえる本", "label": "完了", "chat": True, "source": "URL", "digest_url": url,
            "issue_state": "open", "answered_at": "2026-01-02", "output": "issue"}  # fmt: skip
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": [book]}))
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 800})
        page.goto(base + "/library")
        card = page.locator("article.book").first
        card.wait_for()
        parts = (card, card.locator(".pick"), card.locator(".bttl"), card.locator(".cpin"))
        c, pick, band, pin = (x.bounding_box() for x in parts)
        gaps = [pick["y"] - c["y"], pick["x"] - c["x"], band["y"] - c["y"], pin["y"] - c["y"]]
        gaps += [c["y"] + c["height"] - b["y"] - b["height"] for b in (pick, band, pin)]
        gaps.append(c["x"] + c["width"] - pin["x"] - pin["width"])  # 右端は、ピンのボタン
        assert max(gaps) - min(gaps) <= 1, (width, gaps)


def test_the_library_pages_ten_at_a_time_and_disables_the_buttons_at_the_ends(e2e):
    """「よむ」は10件ずつ。端のページでは、そちらへ進むボタンが押せない。更新しても、いまのページは変わらない。"""
    _, base, page = e2e

    def finished(i):
        folder = start.OUTPUT / "pdf" / f"本{i:02d}"
        (folder / "highlights").mkdir(parents=True)
        plan = {"split": {"approved": ["p1-9"]}, "articles": [{"id": "p1-9", "title": "A", "target": True}]}
        (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
        (folder / "highlights" / "p1-9.json").write_text("{}", encoding="utf-8")
        (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
        (folder / "digest.json").write_text(json.dumps({"issue": i, "repo": "me/books"}), encoding="utf-8")
        at = time.time() - i * 3600  # 番号が小さいほど新しい
        os.utime(folder / "reading.json", (at, at))

    for i in range(1, 11):
        finished(i)
    page.goto(base + "/library")
    page.locator("article.book").first.wait_for()
    pager = page.locator("#pager")
    assert page.locator("article.book").count() == 10
    assert pager.is_hidden()  # 1ページに収まるときは、出さない

    for i in range(11, 24):
        finished(i)
    page.evaluate("refresh()")
    pager.wait_for()
    names = page.locator("article.book .bname")
    first, prev, nxt, last = (pager.get_by_role("button", name=n) for n in ("最初へ", "前へ", "次へ", "最後へ"))

    def enabled():
        return [b.get_attribute("aria-disabled") == "false" for b in (first, prev, nxt, last)]

    assert names.count() == 10 and names.first.inner_text() == "本01"
    assert enabled() == [False, False, True, True]
    assert page.locator("#pnum").inner_text() == "1 / 3"
    assert page.inner_text("#scount") == "全23件"  # 件数は、検索の下の1か所だけ
    assert_accessible(page, state="よむ（ページ送り）")

    nxt.click()
    assert names.first.inner_text() == "本11" and enabled() == [True, True, True, True]
    assert page.evaluate("document.activeElement.id") == "list" and page.evaluate("scrollY") == 0
    page.evaluate("refresh()")
    page.wait_for_load_state("networkidle")
    assert names.first.inner_text() == "本11"  # 更新しても、いまのページのまま

    last.click()
    assert names.all_inner_texts() == ["本21", "本22", "本23"] and enabled() == [True, True, False, False]
    nxt.focus()
    page.keyboard.press("Enter")  # 押せないボタンは、何もしない
    assert names.first.inner_text() == "本21"
    prev.click()
    assert names.first.inner_text() == "本11"
    first.click()
    assert names.first.inner_text() == "本01" and enabled() == [False, False, True, True]


def test_turning_the_page_drops_the_selection(e2e, monkeypatch):
    """ページを移ると、選択は外れる（見えていない資料を、気づかず閉じないように）。"""
    _, base, page = e2e
    for i in range(1, 12):
        folder = web.start.OUTPUT / "pdf" / f"本{i:02}"
        (folder / "highlights").mkdir(parents=True)
        (folder / "articles.json").write_text(json.dumps({"articles": [{"id": "a", "target": True}]}), "utf-8")
        (folder / "reading.json").write_text(json.dumps({"output": "issue"}), "utf-8")
        (folder / "highlights" / "a.json").write_text("{}", "utf-8")
        (folder / "digest.json").write_text(json.dumps({"issue": i, "repo": "me/books"}), "utf-8")
    url = "https://github.com/me/books/issues/"
    monkeypatch.setattr(web, "issue_states", lambda: ({f"{url}{i}": "open" for i in range(1, 12)}, False))
    page.goto(base + "/library")
    page.get_by_role("checkbox", name="このページをすべて選ぶ").check()
    assert page.inner_text("#pickn") == "10件を選択中"
    for button in ("次へ", "前へ"):
        page.locator("#pager").get_by_role("button", name=button).click()
        assert page.locator(".pickbox:checked").count() == 0 and page.inner_text("#pickn") == ""
        assert not page.locator("#bclose").is_visible()


def test_a_queued_book_says_only_that_it_is_waiting(e2e):
    """回答を送ったあとの順番待ち: することは無いので、回答の欄も出さず、「順番待ち」と中断だけにする。"""
    gh, base, page = e2e
    plan_path = ready_to_answer(gh)
    web.MONITOR._queued.add(plan_path)  # 回答は揃ったが、ほかの本の作業が終わるのを待っている
    page.goto(base + "/progress")
    card = page.locator("article.book[data-label='順番待ち']")
    card.wait_for()
    assert card.locator(".qtag").inner_text() == "順番待ち"
    assert card.locator(".pane, .answer, .detail, .links, .src").count() == 0
    # 止まって見えないよう、動いている帯（実線）とは違う「待機中」の帯（点線）を出し、待つ理由を1行で書く
    assert card.locator(".bar.wait").count() == 1 and card.locator(".bar:not(.wait)").count() == 0
    assert "終わり次第、自動で始めます" in card.locator(".qwhy").inner_text()
    assert "quiet" in card.get_by_role("button", name="順番待ちをやめる").get_attribute(
        "class"
    )  # 緑の塗りにしない（進める操作に見えるため）
    card.get_by_role("button", name="順番待ちをやめる").click()  # 1回目は、確認に変わるだけ
    assert card.get_by_role("button", name="もう一度押すと順番待ちをやめます").is_visible()


def test_a_monitor_failure_is_shown_in_a_red_alert_box_and_clears_when_it_recovers(e2e):
    """見張りの失敗は、背景色つきの欄に出る（文字だけで済ませない）。直ったら消える。"""
    _, base, page = e2e
    page.goto(base + "/new")
    page.locator("#intake").wait_for()
    assert page.locator("#monerr").is_hidden()
    web.MONITOR.error = "Issue の確認に失敗しました。自動でやり直します（gh issue view が失敗）"
    try:
        page.get_by_role("button", name="今すぐ更新").click() if page.get_by_role(
            "button", name="今すぐ更新"
        ).is_visible() else page.reload()
        box = page.locator("#monerr")
        box.wait_for(state="visible")
        assert "自動でやり直します" in box.inner_text() and "分ごとに確かめ直します" in box.inner_text()
        assert box.get_attribute("role") == "alert"
        assert_accessible(page, state="わたす（見張りの失敗の警告）")
        assert box.evaluate("e => getComputedStyle(e).backgroundColor") != "rgba(0, 0, 0, 0)"  # 背景色がある
    finally:
        web.MONITOR.error = ""
    page.reload()
    page.locator("#intake").wait_for()
    assert page.locator("#monerr").is_hidden()


def test_color_is_disabled_when_the_output_is_summary_issue_only(e2e):
    """仕上がりが「サマリーIssueのみ」のときは、使う色を選べなくする（どれも選ばない）。戻したら、推奨の色が選ばれる。"""
    _, page, pane = open_answer_panel(e2e)
    colors = pane.locator('input[data-grp="color"]')
    go = pane.locator(".go")
    assert colors.first.is_enabled() and pane.locator('input[data-grp="color"]:checked').count() == 1
    pane.locator("label.fchk", has_text="サマリーIssueのみ").locator("input").check()
    assert all(not colors.nth(i).is_enabled() for i in range(colors.count()))
    assert pane.locator('input[data-grp="color"]:checked').count() == 0  # どれも選ばない
    assert pane.locator(".miss:visible").count() == 0 and go.is_enabled()  # 色が未回答でも、確定できる
    pane.locator("label.fchk", has_text="PDFにマーカー").locator("input").check()
    assert all(colors.nth(i).is_enabled() for i in range(colors.count()))
    assert pane.locator('input[data-grp="color"]:checked').count() == 1  # 推奨の色に戻る


def test_text_can_be_pasted_or_sent_as_a_file_but_not_over_the_limit(e2e):
    """テキスト: 貼り付けは上限を超えると送らず知らせる。ファイル（Shift_JIS も）を選ぶと、貼り付ける欄は使えない。"""
    _, base, page = e2e
    page.goto(base + "/new")
    page.get_by_role("radio", name="テキスト", exact=True).check()
    page.fill("#textbody", "あ" * 10001)
    assert "1字オーバー" in page.inner_text("#textcount")
    assert page.locator("#textfile").is_disabled()
    page.get_by_role("button", name="テキストを送る").click()
    page.wait_for_selector("#urlerr >> text=本文が長すぎます")
    assert web_to_pdf.pending_requests(start.INBOX) == []
    assert len(page.input_value("#textbody")) == 10001  # 入力は、切り詰めない
    page.evaluate("scrollTo(0, 0)")  # 固定のヘッダーに重なった部品を、狭いと数えないように、先頭で確かめる
    assert_accessible(page)

    page.fill("#textbody", "")
    memo = {"name": "memo.txt", "mimeType": "text/plain", "buffer": "まとめ\r\n本文".encode("cp932")}
    page.set_input_files("#textfile", memo)
    page.wait_for_selector("#textstaged >> text=memo.txt")
    assert page.locator("#textbody").is_disabled()
    page.get_by_role("button", name="テキストを送る").click()
    page.wait_for_selector("text=を受け付けました", state="attached")
    sent = json.loads(web_to_pdf.request_path(start.INBOX, "memo").read_text(encoding="utf-8"))
    assert (sent["kind"], sent["from"], sent["text"].replace("\r", "")) == ("text", "file", "まとめ\n本文")


def test_the_library_title_row_leads_to_a_chat_that_can_leave_a_note_on_the_summary_issue(e2e, monkeypatch):
    """「よむ」のタイトルから詳細を開き、要約を読んで Claude に聞き、下書きを確かめてサマリー Issue に残す（#143）。"""
    from ui import chat

    _, base, page = e2e
    folder = start.OUTPUT / "pdf" / "消費税の本"
    (folder / "summaries").mkdir(parents=True)
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "p1.json").write_text("{}", encoding="utf-8")
    summary = {"title": "税率", "summary": "一体資産は、税抜1万円以下なら1%です。"}
    (folder / "summaries" / "p1.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    (folder / "references").mkdir()
    link = {"title": "国税庁の解説", "url": "https://www.nta.go.jp/", "status": "ok"}
    refs = {"title": "税率", "references": [link]}
    (folder / "references" / "p1.json").write_text(json.dumps(refs, ensure_ascii=False), encoding="utf-8")
    (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
    (folder / "digest.json").write_text(json.dumps({"issue": 7, "repo": "me/books"}), encoding="utf-8")
    asked, posted = [], []
    monkeypatch.setattr(
        chat, "ask", lambda title, material, messages: asked.append(messages) or "**1万円以下**なら1%です"
    )
    gate = threading.Event()  # 下書きを作っている途中の画面を確かめるため、答えを待たせる
    monkeypatch.setattr(chat, "draft", lambda title, messages: gate.wait(10) and "### 一体資産の税率\n1万円以下なら1%")
    url = "https://github.com/me/books/issues/7#issuecomment-1"
    monkeypatch.setattr(
        web, "chat_comment", lambda name, body, images=None: posted.append(body) or {"ok": True, "url": url}
    )

    page.goto(base + "/library")
    title_link = page.get_by_role("link", name="消費税の本", exact=True)
    title_link.wait_for()
    assert page.locator("#list .cissue").count() == 0  # 詳細のページがある資料は、一覧に Issue のリンクを出さない
    title_link.click()
    page.wait_for_selector("#cmain:not([hidden])")
    # 見出しは資料名と、サマリー Issue の番号のリンク（何のページかは、上の小さなラベル）
    assert page.get_by_role("heading", level=1).inner_text().split() == ["消費税の本", "#7"]
    number = page.get_by_role("link", name="サマリー Issue #7（新しいタブ）")
    assert number.get_attribute("target") == "_blank"
    assert page.locator("#csum").get_by_text("一体資産は").is_visible()  # 要約は、開閉せずに読める
    lead = page.inner_text("#clead")  # 冒頭のひとことで、ページの中身が分かる
    assert "要点と参考文献" in lead and "さらに理解する" in lead and page.locator("#clead a").count() == 0
    ref = page.locator("#crefs").get_by_role("link", name="国税庁の解説（新しいタブ）")
    assert ref.is_visible() and ref.get_attribute("target") == "_blank"  # 広い幅では、要約の右に開いて出す
    assert page.locator("#crefs .stitle").count() == 0  # 章が1つなら、章題はくり返さない
    summary_box, ref_box = page.locator("#csum").bounding_box(), page.locator("#crefs").bounding_box()
    assert ref_box["x"] >= summary_box["x"] + summary_box["width"]
    page.set_viewport_size({"width": 390, "height": 800})  # 狭い幅では、要約の下に閉じて出す
    page.reload()
    page.wait_for_selector("#cmain:not([hidden])")
    assert ref.is_hidden()
    page.locator("#crefs summary", has_text="参考文献（1件）").click()
    assert ref.is_visible()
    page.set_viewport_size({"width": 1280, "height": 900})
    assert page.get_by_label("聞きたいこと").is_hidden()  # 任意の欄は、閉じて出す
    page.locator("#cqa > summary").click()
    assert_accessible(page, state="詳細を確認（開いたところ）")
    page.get_by_role("button", name="聞く", exact=True).click()  # 空のまま送ると、その場で知らせる
    assert "入力してください" in page.inner_text("#cmsg")
    page.get_by_label("聞きたいこと").fill("一体資産が分からない")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.wait_for_selector(".cmsg.assistant strong")
    assert asked[0][-1] == {"role": "user", "text": "一体資産が分からない"}
    page.reload()  # 開き直しても、やり取りは残る
    page.wait_for_selector(".cmsg.assistant")
    log = page.locator("#clog")  # 長くなっても、やり取りの欄の中だけでスクロールできる（キーボードでも）
    assert log.evaluate("e => getComputedStyle(e).overflowY") == "auto" and log.get_attribute("tabindex") == "0"
    page.get_by_role("button", name="コメントの下書きを作る").click()
    page.wait_for_selector("#cdwait:not([hidden])")  # 作っている間は、作るボタンを隠し、進み具合だけを出す
    assert page.locator("#cpost-go").is_hidden()
    gate.set()
    page.wait_for_selector("#cdbox:not([hidden])")
    draft = page.get_by_label("コメントの下書き（Markdown）")
    assert draft.input_value().startswith("### 一体資産の税率")
    draft.fill("### 一体資産\n**直した**メモ")
    assert_accessible(page, state="質問して確かめる（下書きを確かめるところ）")
    page.get_by_role("tab", name="Preview").click()  # GitHub と同じく、Markdown とプレビューを切り替える
    page.wait_for_selector("#cprev strong")
    assert page.get_by_role("tab", name="Preview").get_attribute("aria-selected") == "true"
    assert draft.is_hidden()
    assert_accessible(page, state="質問して確かめる（下書きのプレビュー）")
    page.keyboard.press("ArrowLeft")  # 矢印キーで、Markdown へ戻る
    assert draft.is_visible()
    cancel, post = page.locator("#cdcancel"), page.get_by_role("button", name="Issueにコメントする")
    assert "danger" in cancel.get_attribute("class") and "primary" in post.get_attribute("class")
    assert page.locator("#cqa .btn.primary:visible").count() == 1  # 下書きがある間の主役は、コメントするボタンだけ
    left, right = cancel.bounding_box(), post.bounding_box()
    assert abs(left["y"] - right["y"]) <= 1 and right["x"] - (left["x"] + left["width"]) >= 24  # 同じ行の両端に離す
    page.get_by_role("button", name="コメントしない").click()  # 確かめずに消す。押し間違いは、元に戻せる
    assert draft.is_hidden() and "primary" in page.locator("#cask").get_attribute("class")
    page.get_by_role("button", name="下書きを元に戻す").click()
    assert draft.input_value() == "### 一体資産\n**直した**メモ"
    post.click()
    toast = page.locator("#toasts .toast")  # 成功は、右下のお知らせに出す（欄の中には残さない）
    toast.get_by_text("サマリー Issue にコメントしました").wait_for()
    assert toast.get_by_role("link", name="コメントを開く（新しいタブ）").get_attribute("href") == url
    assert page.inner_text("#cpmsg") == ""
    page.evaluate("window.scrollTo(0,0)")  # 固定の見出し帯の下に隠れたリンクを、押す的の小ささと数えないように
    assert_accessible(page, state="質問して確かめる（コメントしたあとのお知らせ）")
    toast.get_by_role("button", name="お知らせを閉じる").click()
    assert not toast.count()
    assert posted == ["### 一体資産\n**直した**メモ"]
    assert page.locator("#cdbox").is_hidden()  # 同じものを2回送らないよう、下書きは消える
    # どこまでコメントしたかを、やり取りの中の区切りで残す（開き直しても出る）
    order = "els => els.map(e => e.className)"
    assert page.locator("#clog > *").evaluate_all(order) == ["cmsg user", "cmsg assistant", "cdone"]
    page.reload()
    page.wait_for_selector("#cmain:not([hidden]) .cdone")
    assert page.inner_text(".cdone") == "ここまで、サマリー Issue にコメント済み"
    assert_accessible(page, state="詳細を確認（コメント済みの区切り）")
    reset = page.locator("#creset")  # やり取りを消すのは、戻せない操作の色（赤）で、2回押し。消したあとも「元に戻す」
    assert "danger" in reset.get_attribute("class")
    reset.click()
    assert "すべて消します" in reset.inner_text() and page.locator(".cmsg").count() == 2  # 1回目では消えない
    reset.click()
    assert page.locator(".cmsg").count() == 0
    page.get_by_role("button", name="元に戻す").click()
    assert page.locator(".cmsg").count() == 2


def test_the_library_search_filters_by_title_summary_and_kind(e2e):
    """「よむ」の検索（#144）: タイトル・要約の部分一致と種別で絞り込む。更新や開き直しでも、条件は消えない。"""
    _, base, page = e2e

    def finished(kind, name, summary):
        folder = start.OUTPUT / kind / name
        (folder / "summaries").mkdir(parents=True)
        (folder / "highlights").mkdir()
        plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
        (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
        (folder / "highlights" / "p1.json").write_text("{}", encoding="utf-8")
        (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
        (folder / "digest.json").write_text(json.dumps({"issue": 1, "repo": "me/books"}), encoding="utf-8")
        data = {"title": "章", "summary": summary}
        (folder / "summaries" / "p1.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    finished("pdf", "消費税の本", "一体資産は、**税率1%**です。")
    finished("url", "Git の記事", "ストレージの設計を扱います。")
    page.goto(base + "/library")
    names = page.locator("article.book .bname")
    page.locator("#search").wait_for()
    assert names.count() == 2
    assert page.get_by_role("radio", name="テキスト").count() == 0  # その資料が無い種別は、出さない
    box = page.get_by_label("タイトル・要約で検索")
    box.fill("git")  # タイトル。大文字・小文字は区別しない
    assert names.all_inner_texts() == ["Git の記事"]
    box.fill("税率１％")  # 要約。全角でも、Markdown の記号をまたいでも、一致する
    assert names.all_inner_texts() == ["消費税の本"]
    assert page.inner_text("#scount") == "1 / 2 件"
    assert_accessible(page, state="よむ（検索で絞り込んだところ）")
    page.get_by_role("radio", name="URL").check()
    assert names.count() == 0 and "条件に合う資料はありません" in page.inner_text("#list")
    assert "sr-only" in page.locator("#scount").get_attribute("class")  # 0件のときは、件数を出さず、案内だけ
    assert_accessible(page, state="よむ（検索で0件）")
    page.reload()  # 条件は URL にあるので、開き直しても残る
    page.wait_for_selector("#list >> text=条件に合う資料はありません")
    assert box.input_value() == "税率１％" and page.get_by_role("radio", name="URL").is_checked()
    box.fill("")
    page.get_by_role("radio", name="すべて").check()
    assert names.count() == 2 and page.url == f"{base}/library"  # 条件が無ければ、URL に何も付けない
    page.get_by_role("radio", name="PDF").check()
    box.fill("消費税")
    assert names.all_inner_texts() == ["消費税の本"]
    page.get_by_role("link", name="消費税の本", exact=True).click()
    page.wait_for_selector("#cmain:not([hidden])")
    page.get_by_role("link", name="よむに戻る").click()  # 詳細から戻ると、同じ条件
    page.wait_for_selector("article.book")
    assert box.input_value() == "消費税" and page.get_by_role("radio", name="PDF").is_checked()
    page.goto(f"{base}/library?kind=URL&issue=closed")  # URL を指定すれば、その条件で開く
    page.wait_for_selector("#list >> .empty")
    assert page.get_by_role("radio", name="URL").is_checked()
    assert page.get_by_role("radio", name="クローズ済み").is_checked() and box.input_value() == ""
    page.goto(f"{base}/library?kind=%E7%84%A1%E3%81%84&issue=x")  # 知らない値は、無かったことにする
    page.wait_for_selector("article.book")
    assert names.count() == 2 and page.get_by_role("radio", name="すべて").is_checked()


def test_the_library_links_to_the_summary_issue_after_the_work_data_expired(e2e, monkeypatch):
    """作業フォルダが無くなっても、「よむ」にサマリー Issue への入口が出る。一覧が取れないときは、そう書く。"""
    _, base, page = e2e
    url = "https://github.com/me/books/issues/7"
    gone = {"number": 7, "title": "サマリー: 消えた資料", "url": url, "createdAt": "2026-01-02T00:00:00Z", "body": ""}
    monkeypatch.setattr(web, "digest_issues", lambda: ([gone], False))
    page.goto(f"{base}/library")
    assert page.get_by_role("link", name="サマリー Issue: 消えた資料（新しいタブ）").get_attribute("href") == url
    page.get_by_role("button", name="消えた資料", exact=True).click()
    assert page.get_by_text("この資料の作業データは、残っていません").is_visible()
    assert not page.get_by_text("マーカー付きPDFは、保存期間を過ぎた").count()
    monkeypatch.setattr(web, "digest_issues", lambda: ([], True))
    page.reload()
    page.get_by_text("サマリー Issue の一覧を、取得できませんでした").wait_for()


def test_the_question_thread_renders_markdown_and_scrolls_by_itself(e2e):
    """「Claude からの質問」は、Markdown の記号のままにせず、長いやり取りは欄の中だけでスクロールする。"""
    gh, base, page = e2e
    ready_to_answer(gh)
    number = max(gh.comments)
    table = "## 読み取った分け方\n\n| # | 章 |\n| --- | --- |\n| 1 | 第1章 |\n\n"
    table += "1. **数が合いません。**\n    - **A**: 7分割\n"
    long = "\n\n".join(f"確認 {i}" for i in range(40))
    gh.comments[number].append({"body": f"<!-- claude -->\n{table}\n\n{long}", "createdAt": "2026-01-01T00:00:00Z"})
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(base + "/progress")
    thread = page.locator(".pane .thread").filter(has=page.locator("table")).first
    thread.wait_for(state="attached")
    assert thread.locator("strong").count() == 2 and thread.locator("li ul li").count() == 1
    assert "**" not in thread.text_content() and "| ---" not in thread.text_content()
    assert thread.evaluate("e => getComputedStyle(e).overflowY") == "auto"
    assert thread.get_attribute("tabindex") == "0"


def test_answered_questions_are_folded_in_the_thread(e2e):
    """返事をしたやり取りは1行に畳み、いま答える質問だけを開いて出す。"""
    gh, base, page = e2e
    ready_to_answer(gh)
    number = max(gh.comments)
    for body in ("<!-- claude -->\n前の質問", "A でお願いします", "<!-- claude -->\n次の質問"):
        gh.comments[number].append({"body": body, "createdAt": "2026-01-01T00:00:00Z"})
    page.goto(base + "/progress")
    thread = page.locator(".pane .nthread")
    old = thread.locator("li.old details")
    old.wait_for(state="attached")
    assert old.get_attribute("open") is None and "（2件）" in old.locator("summary").text_content()
    assert "前の質問" in old.text_content() and "次の質問" not in old.text_content()
    assert thread.locator("> li.claude").count() == 1


def test_the_answer_form_is_hidden_while_a_question_waits_for_a_reply(e2e):
    """質問あり: 返事の欄だけを見せる（返事と回答の確定を取り違えない）。「回答を直す」で、回答の欄を開ける。"""
    gh, base, page = e2e
    ready_to_answer(gh)
    number = max(gh.comments)
    gh.comments[number].append({"body": "<!-- claude -->\nどちらにしますか", "createdAt": "2026-01-01T00:00:00Z"})
    page.goto(base + "/progress")
    pane = page.locator(".pane")
    pane.locator(".fchk input").first.wait_for(state="attached")
    asking = pane.locator(".ask")
    if asking.is_hidden():  # 質問ありは、見張りが決める。ここでは、その状態の画面だけを確かめる
        page.evaluate("(() => {const e=document.querySelector('.pane'); e.dataset.label='質問あり'; arrange(e);})()")
    assert asking.is_visible() and pane.locator(".afold").is_hidden() and pane.locator(".go").is_hidden()
    edit = pane.locator(".editans")  # 開くと、名前は「回答を閉じる」に変わる
    edit.click()
    assert pane.locator(".afold").is_visible() and edit.get_attribute("aria-expanded") == "true"
    assert_accessible(page, state="質問あり（回答を直す）")
    edit.click()
    assert pane.locator(".afold").is_hidden()


def test_the_detail_page_makes_a_script_edits_it_and_exports_a_video(e2e, monkeypatch):
    """詳細を確認するページで、長さを選んで台本を作り、直して保存し、書き出した動画を再生できる（#139）。"""
    from ui import explainer, explainer_render

    _, base, page = e2e
    folder = start.OUTPUT / "pdf" / "丸の表"
    (folder / "summaries").mkdir(parents=True)
    (folder / "highlights").mkdir()
    (folder / "articles.json").write_text(
        json.dumps({"articles": [{"id": "p1", "title": "A", "target": True}]}), encoding="utf-8"
    )
    (folder / "highlights" / "p1.json").write_text("{}", encoding="utf-8")
    (folder / "summaries" / "p1.json").write_text(
        json.dumps({"title": "丸", "summary": "塗った面積が度合い。"}, ensure_ascii=False), encoding="utf-8"
    )
    (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
    example = (
        Path(__file__).resolve().parents[2]
        / ".claude"
        / "skills"
        / "material-video"
        / "examples"
        / "harvey-balls.json"
    )
    made = []
    monkeypatch.setattr(
        explainer,
        "generate",
        lambda title, material, length, direction="", runner=None: (
            made.append((length, direction))
            or explainer.check_script({**json.loads(example.read_text(encoding="utf-8")), "length": length})
        ),
    )
    done = threading.Event()

    def encode(script, out, **kw):
        done.wait(10)  # 書き出している間の画面を確かめるため、待たせる
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"not a real mp4")
        return 44.0

    monkeypatch.setattr(explainer_render, "encode", encode)

    page.goto(base + "/chat?name=" + quote("丸の表"))
    page.wait_for_selector("#cmain:not([hidden])")
    page.locator("#cqa > summary").click()
    page.get_by_role("tab", name="動画").click()
    assert page.get_by_label("短め").is_checked() or page.locator("input[name=vlen]").first.is_checked()
    rows = [r.bounding_box() for r in page.locator("#vlen label").all()]  # 3つは縦に、詰めて並ぶ
    assert len(rows) == 3 and len({r["x"] for r in rows}) == 1
    assert all(24 <= b["y"] - a["y"] <= 30 for a, b in zip(rows, rows[1:], strict=False))
    page.get_by_label("広げたい方向").fill("使い分けで")
    page.get_by_role("button", name="台本を作る").click()
    page.wait_for_selector("#vscript:not([hidden])")
    assert made == [("short", "使い分けで")]
    assert "約44秒" in page.inner_text("#vtotal")
    assert page.locator(".vscene").count() == 5 and page.get_by_text("資料の外の説明").first.is_visible()
    assert_accessible(page, state="詳細を確認（台本を確かめるところ）")
    page.get_by_label("場面2の吹き出し1", exact=True).fill(
        "塗った面積で、度合いを表す"
    )  # 直すと、長さは保存で更新される
    assert "保存すると" in page.inner_text("#vtotal")
    page.get_by_role("button", name="場面5を消す").click()
    page.get_by_role("button", name="保存して動画に書き出す").click()
    page.wait_for_selector("#vprog:not([hidden])")  # 書き出している間は、進み具合を出す
    saved = explainer.load_script(folder)
    assert len(saved["scenes"]) == 4 and saved["scenes"][1]["bubbles"][0]["text"] == "塗った面積で、度合いを表す"
    buttons = [page.get_by_role("button", name=n, exact=True) for n in ("台本を保存", "保存して動画に書き出す")]

    def assert_blocked():  # 書き出している間は、保存も書き出しもできない。理由は、進み具合の文で分かる
        for b in buttons:
            assert b.get_attribute("aria-disabled") == "true" and b.get_attribute("aria-describedby") == "vprog"

    page.wait_for_timeout(300)  # 受け付けのあと、ロックを解く処理が済むのを待つ
    assert_blocked()
    page.reload()  # 開き直しても、書き出し中なら押せないまま
    page.wait_for_selector("#vprog:not([hidden])")
    assert_blocked()
    done.set()
    page.wait_for_selector("#vout:not([hidden])")
    for b in buttons:
        assert b.get_attribute("aria-disabled") == "false" and b.get_attribute("aria-describedby") is None
    assert page.get_by_role("link", name="動画をダウンロード").get_attribute("href").endswith("?download=1")
    assert page.locator("#vvideo").get_attribute("src").startswith("/explainer/")
    res = page.request.get(base + page.locator("#vvideo").get_attribute("src"), headers={"Range": "bytes=0-3"})
    assert res.status == 206 and res.body() == b"not "
    assert_accessible(page, state="詳細を確認（動画ができたところ）")


def _chat_book(digest=True):
    """部品のテスト用の資料（要約と、ページ付きの重要箇所）。"""
    folder = start.OUTPUT / "pdf" / "消費税の本"
    (folder / "summaries").mkdir(parents=True)
    (folder / "highlights").mkdir()
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    rows = {"highlights": [{"text": "税抜1万円以下のものは1%", "page": 12, "reason": "基準"}]}
    (folder / "highlights" / "p1.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    summary = {"title": "税率", "summary": "一体資産は、税抜1万円以下なら1%です。"}
    (folder / "summaries" / "p1.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
    if digest:
        (folder / "digest.json").write_text(json.dumps({"issue": 7, "repo": "me/books"}), encoding="utf-8")


def _answer_with_parts(monkeypatch):
    from ui import chat

    items = [
        {"kind": "conclusion", "text": "1万円以下なら<script>1%</script>です"},
        {"kind": "evidence", "quote": "税抜1万円以下のものは1%"},
        {"kind": "example", "text": "9,000円の備品は1%"},
    ]
    block = "<<<候補\n" + json.dumps(items, ensure_ascii=False) + "\n候補>>>"
    monkeypatch.setattr(chat, "ask", lambda title, material, messages: "答えです。\n" + block)


def _open_chat_and_ask(page, base):
    page.goto(base + "/library")
    page.get_by_role("link", name="消費税の本", exact=True).click()
    page.wait_for_selector("#cmain:not([hidden])")
    page.locator("#cqa > summary").click()
    page.get_by_label("聞きたいこと").fill("一体資産が分からない")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.wait_for_selector(".cmsg.assistant .cpart")


def test_chat_parts_build_a_comment_draft_and_come_off_again(e2e, monkeypatch):
    """答えの下の候補を足していくと、下書きが組み上がる。外すと、その部品だけが消える。"""
    _, base, page = e2e
    _chat_book()
    _answer_with_parts(monkeypatch)
    _open_chat_and_ask(page, base)
    assert page.locator(".cpart").count() == 3
    assert "<script>" in page.inner_text(".cpart.conclusion p") and page.locator(".cpart script").count() == 0
    assert_accessible(page, state="質問して確かめる（部品の候補が出たところ）")
    page.get_by_role("button", name="根拠（税抜1万円以下のものは1%）を下書きに足す").click()
    page.get_by_role("button", name="具体例（9,000円の備品は1%）を下書きに足す").click()
    draft = page.get_by_label("コメントの下書き（Markdown）")
    assert draft.input_value() == (
        "> 税抜1万円以下のものは1%\n> （資料 p.12）\n\n例（Claude が作った例）: 9,000円の備品は1%"
    )
    assert "足しました" in page.inner_text("#cpmsg")
    assert_accessible(page, state="質問して確かめる（部品を足した下書き）")
    page.get_by_role("button", name="根拠（税抜1万円以下のものは1%）を下書きから外す").click()
    assert draft.input_value() == "例（Claude が作った例）: 9,000円の備品は1%"
    page.reload()  # 開き直しても、足している・いないは下書きから読み直される
    page.wait_for_selector(".cpart")
    assert page.get_by_role("button", name="具体例（9,000円の備品は1%）を下書きから外す").is_visible()
    assert page.get_by_role("button", name="根拠（税抜1万円以下のものは1%）を下書きに足す").is_visible()


def test_chat_part_that_was_edited_in_the_draft_goes_back_to_add_and_the_edit_stays(e2e, monkeypatch):
    _, base, page = e2e
    _chat_book()
    _answer_with_parts(monkeypatch)
    _open_chat_and_ask(page, base)
    add = page.get_by_role("button", name="具体例（9,000円の備品は1%）を下書きに足す")
    add.click()
    draft = page.get_by_label("コメントの下書き（Markdown）")
    draft.fill("直した例: 9,000円の備品は1%")  # 下書きで直すと、元の形では見つからなくなる
    # 足した扱いでなくなるので、もう一度足せる
    page.get_by_role("button", name="具体例（9,000円の備品は1%）を下書きに足す").click()
    assert draft.input_value().count("9,000円の備品は1%") == 2
    assert draft.input_value().startswith("直した例")  # 直した文は消えていない


def test_chat_stacked_draft_can_be_rewritten_by_claude_and_undone(e2e, monkeypatch):
    """部品を積んだあと、Claude にまとめ直させる。結果は下書きに入り、直前の下書きに戻せる。"""
    from ui import chat

    _, base, page = e2e
    _chat_book()
    _answer_with_parts(monkeypatch)
    sent = []
    monkeypatch.setattr(
        chat, "redraft", lambda title, messages, current: sent.append(current) or "### まとめ直し\n\n整えた本文"
    )
    _open_chat_and_ask(page, base)
    page.get_by_role("button", name="具体例（9,000円の備品は1%）を下書きに足す").click()
    draft = page.get_by_label("コメントの下書き（Markdown）")
    stacked = draft.input_value()
    page.get_by_role("button", name="まとめ直す", exact=True).click()
    page.wait_for_function("document.querySelector('#cdtext').value.startsWith('### まとめ直し')")
    assert sent == [stacked]  # 人が積んだ下書きが、そのまま Claude に渡る
    assert_accessible(page, state="質問して確かめる（まとめ直した下書き）")
    page.get_by_role("button", name="まとめ直す前に戻す").click()
    assert draft.input_value() == stacked


def test_chat_rewrite_failure_keeps_the_stacked_draft(e2e, monkeypatch):
    from ui import chat

    _, base, page = e2e
    _chat_book()
    _answer_with_parts(monkeypatch)

    def refuse(title, messages, current):
        raise ValueError("Claude が、根拠の引用を変えてしまいました。もう一度まとめ直してください")

    monkeypatch.setattr(chat, "redraft", refuse)
    _open_chat_and_ask(page, base)
    page.get_by_role("button", name="具体例（9,000円の備品は1%）を下書きに足す").click()
    draft = page.get_by_label("コメントの下書き（Markdown）")
    stacked = draft.input_value()
    page.get_by_role("button", name="まとめ直す", exact=True).click()
    page.wait_for_function("document.querySelector('#cpmsg').textContent.includes('まとめ直せませんでした')")
    assert "引用を変えてしまいました" in page.inner_text("#cpmsg")
    assert draft.input_value() == stacked  # 失敗しても、積んだ下書きは消えない


def test_chat_answers_without_parts_or_without_a_summary_issue_show_no_cards(e2e, monkeypatch):
    from ui import chat

    _, base, page = e2e
    _chat_book(digest=False)
    _answer_with_parts(monkeypatch)
    page.goto(base + "/chat?name=" + quote("消費税の本"))  # Issue が無いと、一覧にはリンクが出ないので、直接開く
    page.wait_for_selector("#cmain:not([hidden])")
    page.locator("#cqa > summary").click()
    page.get_by_label("聞きたいこと").fill("質問")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.wait_for_selector(".cmsg.assistant")
    assert page.locator(".cpart").count() == 0  # サマリー Issue が無いと、下書きに足す先が無い
    monkeypatch.setattr(chat, "ask", lambda title, material, messages: "ただの答え")
    page.get_by_label("聞きたいこと").fill("もう1つ")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.locator(".cmsg.assistant").nth(1).wait_for()
    assert page.locator(".cparts").count() == 0


def _open_detail(page, base):
    page.goto(base + "/chat?name=" + quote("消費税の本"))
    page.wait_for_selector("#cmain:not([hidden])")


def test_the_question_panel_floats_beside_the_summary(e2e):
    """質問は、右下のボタンから開くパネル。要約に重ならず、開いたまま要約を選べる。Esc で閉じても、書きかけは残る。"""
    _, base, page = e2e
    _chat_book()
    _open_detail(page, base)
    assert "「さらに理解する」" in page.inner_text("#clead")
    button = page.locator("#cqa > summary")
    assert button.inner_text().strip() == "さらに理解する"
    box = button.bounding_box()
    assert box["x"] + box["width"] > 1200 and box["y"] + box["height"] > 840  # 右下
    assert_accessible(page, state="詳細（質問のパネルを閉じたところ）")
    size = "e => getComputedStyle(e).fontSize"
    assert button.evaluate(size) == "14px"
    button.click()
    question = page.get_by_label("聞きたいこと")
    page.wait_for_function("document.activeElement.id === 'cq'")  # 開いたら、すぐ書ける
    inside = [question, page.locator("#cdtitle"), page.locator("#cask"), page.locator("#dtab-q")]
    assert [e.evaluate(size) for e in inside] == ["12px"] * 4  # パネルの中は、ページより1段階小さい字
    assert page.locator("#csum .md").evaluate(size) == "14px"  # パネルの外は、そのまま
    ems = "e => parseFloat(getComputedStyle(e).height) / parseFloat(getComputedStyle(e).fontSize)"
    assert question.evaluate(ems) == 8
    panel = page.locator("#cqa")
    for width in (1280, 1024):
        page.set_viewport_size({"width": width, "height": 800})
        text = page.locator("#csum .md").bounding_box()
        assert panel.bounding_box()["x"] >= text["x"] + min(text["width"], 588)  # 要約の1行は、長くて 42em（588px）
    for width, height in ((1920, 1000), (1280, 900)):  # 画面の幅の3分の1、高さの半分
        page.set_viewport_size({"width": width, "height": height})
        box = panel.bounding_box()
        assert abs(box["width"] - width / 3) <= 2 and abs(box["height"] - height / 2) <= 2
        pane = page.locator("#dpane-q").bounding_box()
        assert pane["y"] + pane["height"] <= box["y"] + box["height"]  # 中身が、パネルの下にはみ出さない
    page.locator("#csum").get_by_text("一体資産は").click(click_count=3)  # モーダルではない: 開いたまま、要約を選べる
    assert "一体資産は" in page.evaluate("getSelection().toString()") and question.is_visible()
    before = panel.bounding_box()["width"]
    page.get_by_role("button", name="広げる", exact=True).click()
    for width, height in ((1920, 1000), (1280, 900)):  # 幅も高さも、ふだんの1.5倍（幅は画面の2分の1、高さは4分の3）
        page.set_viewport_size({"width": width, "height": height})
        box, pane = panel.bounding_box(), page.locator("#dpane-q").bounding_box()
        assert abs(box["width"] - width / 2) <= 2 and abs(box["height"] - height * 3 / 4) <= 2
        assert 0 <= box["y"] + box["height"] - (pane["y"] + pane["height"]) <= 4  # 中身も、いっしょに伸びる
    assert_accessible(page, state="詳細（質問のパネルを広げたところ）")
    page.get_by_role("button", name="縮める", exact=True).click()
    assert panel.bounding_box()["width"] == before
    question.fill("書きかけ")
    page.keyboard.press("Escape")
    assert question.is_hidden() and page.evaluate("document.activeElement === document.querySelector('#cqa>summary')")
    button.click()
    assert question.input_value() == "書きかけ"


def test_the_question_panel_is_a_bottom_sheet_on_a_phone(e2e, monkeypatch):
    """狭い幅では、下から出る。やり取りがあっても、開いた直後は要約を覆わない。"""
    from ui import chat

    _, base, page = e2e
    _chat_book()
    monkeypatch.setattr(chat, "ask", lambda title, material, messages: "答えです")
    page.set_viewport_size({"width": 390, "height": 800})
    _open_detail(page, base)
    page.locator("#cqa > summary").click()
    box = page.locator("#cqa").bounding_box()
    assert box["x"] == 0 and box["width"] == 390 and round(box["y"] + box["height"]) == 800 and box["y"] >= 300
    assert page.locator("#cwide").is_hidden()
    page.locator("#csum .md").evaluate("e => scrollTo(0, e.getBoundingClientRect().top + scrollY - 80)")
    seen = "e => {const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.x+20, r.y+10));}"
    assert page.locator("#csum .md").evaluate(seen)  # 開いたまま送っても、見出しの枠やパネルに隠れず、要約を読める
    page.evaluate("window.scrollTo(0,0)")  # 上のナビに半分隠れたボタンを、押す的の小ささと数えないように
    assert_accessible(page, state="詳細（スマホ幅で質問のパネルを開いたところ）")
    page.get_by_label("聞きたいこと").fill("質問")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.locator(".cmsg.assistant").wait_for()
    page.reload()
    page.wait_for_selector("#cmain:not([hidden])")
    assert page.get_by_label("聞きたいこと").is_hidden()
    page.locator("#cqa > summary").click()
    assert page.locator(".cmsg.assistant").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= 390


def test_an_answer_that_arrives_while_the_panel_is_closed_shows_on_the_button(e2e, monkeypatch):
    from ui import chat

    _, base, page = e2e
    _chat_book()
    gate = threading.Event()
    monkeypatch.setattr(chat, "ask", lambda title, material, messages: gate.wait(10) and "答えです")
    _open_detail(page, base)
    button = page.locator("#cqa > summary")
    button.click()
    page.get_by_label("聞きたいこと").fill("質問")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.keyboard.press("Escape")
    assert button.inner_text().strip() == "作業中…"
    gate.set()
    button.get_by_text("返事を確かめる").wait_for()
    button.click()
    assert page.locator(".cmsg.assistant").is_visible()
    page.keyboard.press("Escape")
    assert button.inner_text().strip() == "さらに理解する"


def test_the_dock_switches_between_question_video_and_past_material(e2e, monkeypatch):
    """右下のパネルは、質問・動画・過去の資料をタブで切り替える。見ていない間に届いた結果は、ボタンとタブで分かる。"""
    from ui import chat, related

    _, base, page = e2e
    _chat_book()
    monkeypatch.setattr(chat, "ask", lambda title, material, messages: "答えです")
    gate = threading.Event()
    found = {"results": [], "judged": True, "total": 9, "candidates": 0}
    monkeypatch.setattr(related, "find", lambda *a, **k: gate.wait(10) and found)
    _open_detail(page, base)
    button = page.locator("#cqa > summary")
    button.click()
    tabs = page.locator("#cdtabs [role=tab]:visible")
    assert tabs.all_inner_texts() == ["質問", "動画", "過去の資料"]
    page.get_by_label("聞きたいこと").fill("書きかけ")
    page.get_by_role("tab", name="質問").focus()
    page.keyboard.press("ArrowRight")
    assert page.get_by_role("button", name="台本を作る").is_visible() and page.locator("#cq").is_hidden()
    assert_accessible(page, state="詳細（右下のパネルの、動画のタブ）")
    page.keyboard.press("End")
    page.get_by_role("button", name="過去の資料を探す").click()
    page.get_by_role("tab", name="質問").click()
    assert page.get_by_label("聞きたいこと").input_value() == "書きかけ"
    gate.set()
    page.locator("#dtab-r .cnew").wait_for()  # 別のタブを見ている間に届いた
    page.keyboard.press("Escape")
    assert button.inner_text().strip() == "結果を確かめる"
    button.click()
    assert page.locator("#crel").is_visible() and page.locator("#dtab-r .cnew").is_hidden()


def test_toasts_do_not_cover_the_question_button_or_panel(e2e):
    _, base, page = e2e
    _chat_book()
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 800})
        _open_detail(page, base)
        page.evaluate("void toast('お知らせ',[],[],null)")  # void: 返る関数（閉じる）を、Playwright に呼ばせない
        for _state in ("閉じている", "開いている"):
            t, d = page.locator("#toasts .toast").bounding_box(), page.locator("#cqa").bounding_box()
            assert t["y"] + t["height"] <= d["y"] and t["y"] >= 57
            page.locator("#cqa > summary").click()


def test_the_chat_takes_images_and_keeps_them_in_the_browser(e2e, monkeypatch):
    """画像を選んで聞くと、Claude に渡り、開き直しても残る。消すと消え、元に戻せる（#152）。"""
    import pymupdf

    from ui import chat

    _, base, page = e2e
    folder = start.OUTPUT / "pdf" / "図の本"
    (folder / "summaries").mkdir(parents=True)
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "summaries" / "p1.json").write_text(json.dumps({"title": "図", "summary": "要約"}), encoding="utf-8")
    (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
    (folder / "digest.json").write_text(json.dumps({"issue": 7, "repo": "me/books"}), encoding="utf-8")
    asked, sent = [], []

    def comment(name, body, images=None):
        sent.append(images)
        if len(sent) == 1:
            raise ValueError("コメントできませんでした")
        return {"ok": True, "url": "https://github.com/me/books/issues/7#issuecomment-1"}

    monkeypatch.setattr(web, "chat_comment", comment)
    monkeypatch.setattr(chat, "draft", lambda title, messages: "### 図の見方")

    def ask(title, material, messages):
        asked.append(messages)
        if len(asked) == 1:
            raise ValueError("Claude を呼び出せませんでした")
        return "赤い四角です"

    monkeypatch.setattr(chat, "ask", ask)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 2000, 1000))
    pix.clear_with(200)
    big = {"name": "big.png", "mimeType": "image/png", "buffer": pix.tobytes("png")}

    page.goto(base + "/chat?name=図の本")
    page.wait_for_selector("#cmain:not([hidden])")
    page.locator("#cqa > summary").click()
    page.set_input_files("#cfile", [big, {"name": "memo.txt", "mimeType": "text/plain", "buffer": b"x"}])
    page.wait_for_selector("#cthumbs img")
    page.wait_for_selector("#cmsg >> text=PNG・JPEG・WebP ではありません")
    size = page.locator("#cthumbs img").evaluate("e => [e.naturalWidth, e.naturalHeight]")
    assert size == [1568, 784]  # 送る前に縮める
    assert_accessible(page, state="詳細を確認（画像を添付したところ）")
    page.get_by_role("button", name="画像1を取り消す").click()
    assert page.locator("#cthumbs img").count() == 0
    page.set_input_files("#cfile", [big])
    page.wait_for_selector("#cthumbs img")
    page.get_by_label("聞きたいこと").fill("この図は？")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.wait_for_selector("#cmsg >> text=聞きたいことと画像は入力欄に戻しました")  # 失敗しても、画像は失わない
    assert page.locator("#cthumbs img").count() == 1 and page.locator(".cmsg").count() == 0
    page.get_by_role("button", name="聞く", exact=True).click()
    page.wait_for_selector(".cmsg.assistant")
    assert asked[-1][-1]["images"][0].startswith("data:image/png;base64,")
    assert page.locator("#cthumbs img").count() == 0 and page.locator(".cmsg.user img").count() == 1
    page.reload()
    page.wait_for_selector(".cmsg.user img")
    page.get_by_label("聞きたいこと").fill("右側は？")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.wait_for_function("document.querySelectorAll('.cmsg.assistant').length === 2")
    assert "images" in asked[-1][0] and "images" not in asked[-1][-1]  # 前の図も、いっしょに送る
    page.get_by_role("button", name="コメントの下書きを作る").click()
    pick = page.locator("#cpicks input")
    pick.wait_for()
    assert not pick.is_checked()  # はじめは、どれも選ばない
    pick.check()
    assert "Git の履歴に残り" in page.inner_text("#cpick-w")
    page.evaluate("scrollTo(0, 0)")  # 固定のヘッダーがボタンに重なった位置では、押せる大きさの検査が誤る
    assert_accessible(page, state="詳細を確認（残す画像を選んだところ）")
    post = page.get_by_role("button", name="Issueにコメントする")
    post.click()
    page.wait_for_selector("#cpmsg >> text=画像の選択は残してあります")
    assert pick.is_checked()
    post.click()
    page.wait_for_selector("text=サマリー Issue にコメントしました")
    assert sent[-1][0].startswith("data:image/png;base64,")
    reset = page.locator("#creset")
    reset.click()
    reset.click()
    page.get_by_role("button", name="元に戻す").click()
    page.wait_for_function(  # ブラウザへの書き込みが終わるのを待つ
        "new Promise(ok => { const r = DB.transaction('img').objectStore('img').count();"
        " r.onsuccess = () => ok(r.result > 0) })"
    )
    page.reload()
    page.wait_for_selector(".cmsg.user img")  # 元に戻した画像は、開き直しても残る


def test_the_library_and_the_detail_page_close_and_reopen_summary_issues(e2e, monkeypatch):
    """「よむ」で複数を選んで閉じる。チェックは残るので、そのまま再オープンできる。詳細のページからも閉じられる。"""
    _, base, page = e2e
    url = "https://github.com/me/books/issues/"
    state = {"本A": "open", "本B": "open"}
    for number, name in enumerate(state, start=1):
        folder = web.start.OUTPUT / "pdf" / name
        (folder / "highlights").mkdir(parents=True)
        (folder / "articles.json").write_text(json.dumps({"articles": [{"id": "a", "target": True}]}), "utf-8")
        (folder / "reading.json").write_text(json.dumps({"output": "issue"}), "utf-8")
        (folder / "highlights" / "a.json").write_text("{}", "utf-8")
        (folder / "digest.json").write_text(json.dumps({"issue": number, "repo": "me/books"}), "utf-8")
    monkeypatch.setattr(
        web, "issue_states", lambda: ({f"{url}{i}": s for i, s in enumerate(state.values(), start=1)}, False)
    )

    def change(names, to):
        state.update(dict.fromkeys(names, to))
        return {"ok": True, "done": names, "failed": []}

    monkeypatch.setattr(web, "set_issue_state", change)
    page.goto(f"{base}/library")
    # 箱の外（カード左端の帯の角）を押しても選べる。箱は、カードの上下の中央
    page.locator(".pick").first.click(position={"x": 4, "y": 4})
    box = page.locator(".pickbox").first
    assert box.is_checked()
    middle = lambda el: (b := el.bounding_box())["y"] + b["height"] / 2  # noqa: E731
    assert abs(middle(box) - middle(page.locator("article.book").first)) <= 2
    page.locator(".pick").first.click(position={"x": 4, "y": 4})  # いったん外す
    merge, help_text = page.get_by_role("button", name="選んだものをまとめる"), page.locator("#bmerge-h")
    assert not merge.is_visible() and not page.locator("#bclose").is_visible()  # 選ぶまで、操作は出さない
    top = page.locator("article.book").first.bounding_box()["y"]
    page.get_by_role("checkbox", name="このページをすべて選ぶ").check()
    assert merge.is_visible() and page.locator("article.book").first.bounding_box()["y"] == top  # 一覧は動かない
    # 操作は「すべて選ぶ」の下の段。まとめるは、閉じると区切って置く
    assert middle(merge) > middle(page.locator("#pickall")) and help_text.is_hidden()
    info = page.get_by_role("button", name="まとめる機能の説明")

    def assert_bubble():  # 説明は、アイコンの上の吹き出し（画面からはみ出さず、一覧も動かさない）
        info.click()
        bubble, icon = help_text.bounding_box(), info.bounding_box()
        assert bubble["y"] + bubble["height"] <= icon["y"] and bubble["x"] + bubble["width"] > icon["x"] + icon["width"]
        assert bubble["x"] >= 0 and bubble["x"] + bubble["width"] <= page.viewport_size["width"]

    assert_bubble()
    assert page.locator("article.book").first.bounding_box()["y"] == top
    assert_accessible(page, state="よむ（資料を選んで、まとめる説明を開いたところ）")
    page.keyboard.press("Escape")
    assert help_text.is_hidden() and info.evaluate("e => e === document.activeElement")
    info.click()
    page.locator("h1").click()  # 外を押しても閉じる
    assert help_text.is_hidden()
    size = page.viewport_size
    page.set_viewport_size({"width": 360, "height": 800})
    assert_bubble()
    info.click()
    page.set_viewport_size(size)
    page.get_by_role("button", name="Close（2件）").click()
    page.locator("#toasts .toast").get_by_text("2件のIssueを閉じました").wait_for()
    assert page.inner_text("#bmsg") == ""  # 成功は、欄に残さない
    assert page.evaluate("!document.activeElement.closest('#toasts')")  # お知らせに、フォーカスを移さない

    background = lambda: page.eval_on_selector("#toasts .toast", "e => getComputedStyle(e).backgroundColor")  # noqa: E731
    page.evaluate("document.documentElement.dataset.theme='light'")  # お知らせは、画面と反対の色のカード
    assert background() == "rgb(38, 38, 38)"
    assert_accessible(page, state="よむ（ライトモードのお知らせ）")
    page.evaluate("document.documentElement.dataset.theme='dark'")
    assert background() == "rgb(255, 255, 255)"
    assert_accessible(page, state="よむ（ダークモードのお知らせ）")
    page.evaluate("delete document.documentElement.dataset.theme")
    assert set(state.values()) == {"closed"}
    # 閉じた資料は、チェックを付けたまま残るので、すぐ再オープンできる
    assert page.get_by_role("button", name="元に戻す").count() == 0
    assert page.locator(".pickbox:checked").count() == 2 and page.locator(".moved").count() == 2
    assert_accessible(page, state="よむ（Issue を閉じたところ）")
    page.get_by_role("button", name="Reopen（2件）").click()
    page.get_by_text("2件のIssueを再オープンしました").wait_for()
    assert set(state.values()) == {"open"}
    assert page.locator(".pickbox:checked").count() == 2 and page.locator(".moved").count() == 0
    page.get_by_role("button", name="Close（2件）").click()
    page.get_by_text("2件のIssueを閉じました").wait_for()
    # 条件を選び直すと、閉じた資料はオープンの一覧から消える
    page.get_by_role("radio", name="クローズ済み").check()
    page.get_by_role("radio", name="オープン").check()
    page.get_by_text("オープンの資料はありません").wait_for()
    state.update({"本A": "closed", "本B": "open"})
    page.reload()
    page.get_by_role("checkbox", name="本B を選ぶ").wait_for()
    assert page.get_by_role("checkbox", name="本A を選ぶ").count() == 0
    assert page.inner_text("#scount") == "1 / 2 件"
    assert page.locator("input[name=qstate]").count() == 2  # 混ぜて出す選択肢は無いので、閉じた印も要らない
    # 種別と Issue の状態は別の行で、選択肢の左端がそろう
    kinds, states = (page.locator(s).bounding_box() for s in (".skind label >> nth=0", ".seg"))
    assert abs(kinds["x"] - states["x"]) <= 1 and states["y"] >= kinds["y"] + kinds["height"]
    assert page.get_by_text("Issue（クローズ済み）").count() == 0
    page.get_by_role("radio", name="クローズ済み").check()
    assert page.locator("article.book").count() == 1 and "クローズ済み" not in page.inner_text("#list")
    assert_accessible(page, state="よむ（クローズ済みだけを表示）")
    page.get_by_role("checkbox", name="本A を選ぶ").check()
    page.get_by_role("button", name="Reopen（1件）").click()
    page.get_by_text("1件のIssueを再オープンしました").wait_for()
    assert state["本A"] == "open"
    page.goto(f"{base}/chat?name={quote('本A')}")
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_text("1件のIssueを閉じました").wait_for()
    assert state["本A"] == "closed"
    page.get_by_role("button", name="Reopen", exact=True).wait_for()
    assert_accessible(page, state="詳細を確認（Issue を閉じたところ）")
    page.get_by_role("button", name="Reopen", exact=True).click()
    page.get_by_role("button", name="Close", exact=True).wait_for()
    assert state["本A"] == "open"


def test_while_issues_are_closing_other_actions_wait_but_the_detail_page_opens(e2e, monkeypatch):
    """閉じている間は、ほかの操作を押せない。詳細のページへは移れて、移っても、閉じる処理は最後まで進む。"""
    _, base, page = e2e
    folder = web.start.OUTPUT / "pdf" / "本A"
    (folder / "highlights").mkdir(parents=True)
    (folder / "articles.json").write_text(json.dumps({"articles": [{"id": "a", "target": True}]}), "utf-8")
    (folder / "reading.json").write_text(json.dumps({"output": "issue"}), "utf-8")
    (folder / "highlights" / "a.json").write_text("{}", "utf-8")
    (folder / "digest.json").write_text(json.dumps({"issue": 1, "repo": "me/books"}), "utf-8")
    monkeypatch.setattr(web, "issue_states", lambda: ({"https://github.com/me/books/issues/1": "open"}, False))
    release, finished = threading.Event(), threading.Event()

    def slow(names, to):
        release.wait(20)
        finished.set()
        return {"ok": True, "done": names, "failed": []}

    monkeypatch.setattr(web, "set_issue_state", slow)
    try:
        page.goto(f"{base}/library")
        page.get_by_role("checkbox", name="本A を選ぶ").check()
        page.get_by_role("button", name="Close（1件）").click()
        page.get_by_text("Issueを閉じています…").wait_for()
        for selector in ("#bclose", "#bmerge", "#updnow"):
            assert page.get_attribute(selector, "aria-disabled") == "true", selector
        assert page.locator("#pickall").is_disabled() and page.locator(".pickbox").is_disabled()
        for selector in ("#bclose", "#bmerge"):  # 押せないボタンも、読める濃さのまま（半透明にしない）
            assert page.eval_on_selector(selector, "e => getComputedStyle(e).opacity") == "1", selector
        assert_accessible(page, state="よむ（Issue を閉じているところ）")
        page.locator("a.tlink").click()
        page.get_by_role("button", name="Close", exact=True).wait_for()  # 詳細は、待たされずに開く
        assert not finished.is_set()
    finally:
        release.set()
    assert finished.wait(5)


def test_reference_urls_can_be_added_only_when_one_pdf_is_chosen(e2e):
    """参考資料の URL は、PDF が1件のときだけ添えられる（スイッチは最初 OFF）。複数のときは、隠して理由を出す。"""
    _, base, page = e2e
    page.goto(base + "/new")
    page.locator("#intake").wait_for()
    pdf = {"name": "a.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4\n"}
    page.set_input_files("#file", files=[pdf])
    switch = page.get_by_role("switch", name="参考資料の URL を添える")
    assert switch.is_visible() and not switch.is_checked() and page.locator("#ref1").is_hidden()
    switch.check()
    assert page.locator("#ref1").is_visible()
    page.fill("#ref1", "example.com")
    page.get_by_role("button", name="PDF を送る").click()
    assert "URL の形になっていません" in page.locator("#refbad").inner_text()  # 送らずに、欄の下で知らせる
    page.set_input_files("#file", files=[{**pdf, "name": "b.pdf"}])
    assert switch.is_hidden() and "1件ずつ" in page.locator("#refmulti").inner_text()


def test_the_link_banner_lists_the_books_to_merge_and_can_be_dropped(e2e):
    """「選んだものをまとめる」から来ると、まとめる先が帯に並ぶ。2件以上なら「新しい情報なしで、まとめる」も出る。「つなぐのをやめる」で消える。"""
    _, base, page = e2e
    page.goto(base + "/new?link=" + "元の資料1" + "&link=" + "元の資料2")
    page.locator("#intake").wait_for()
    assert "2件のサマリー Issue につなぎます" in page.locator("#link-t").inner_text()
    assert (
        page.locator("#linklist li").count() == 2
        and page.get_by_role("button", name="新しい情報なしで、まとめる").is_visible()
    )
    assert_accessible(page, state="わたす（複数のサマリー Issue につなぐ帯）")
    page.get_by_role("button", name="つなぐのをやめる").click()
    assert page.locator("#linkbox").is_hidden() and page.url.endswith("/new")


def test_find_page_searches_past_issues_and_survives_failure(e2e, monkeypatch):
    """過去の Issue を言葉で探す（#173）。探している間は進み具合、失敗しても入力を残して、やり直せる。"""
    from ui import related

    _, base, page = e2e
    item = {
        "number": 12,
        "title": "減価償却の基礎",
        "state": "closed",
        "url": "https://github.com/me/books/issues/12",
        "repo": "me/books",
        "updated": "2026-01-02",
        "relevance": "high",
        "reason": "費用を期間に分ける考え方を扱っている",
        "where": "コメント",
        "passage": "定額法と定率法がある",
    }
    calls = []

    def find(topic, exclude=lambda d: False, runner=None, docs=None, **kw):
        calls.append(topic)
        if len(calls) == 1:
            raise ValueError("過去の Issue を読み込めませんでした")
        if len(calls) == 2:
            return {"results": [item], "judged": True, "total": 40, "candidates": 5}
        return {"results": [], "judged": True, "total": 40, "candidates": 0}

    monkeypatch.setattr(related, "find", find)
    page.goto(base + "/find")
    page.get_by_role("button", name="探す").click()  # 空のまま押すと、理由を出して入力欄へ
    assert "探したい言葉を入力してください" in page.inner_text("#fmsg")
    page.get_by_label("探したい言葉").fill("償却")
    page.get_by_role("button", name="探す").click()
    page.wait_for_selector("#fmsg.err")  # 失敗: 入力は残り、やり直しを案内する
    assert page.get_by_label("探したい言葉").input_value() == "償却" and "もう一度" in page.inner_text("#fmsg")
    page.get_by_role("button", name="探す").click()
    page.wait_for_selector(".ritem")
    assert "#12 減価償却の基礎" in page.inner_text(".rtitle") and "クローズ済み" in page.inner_text(".ritem")
    assert "関連が強い" in page.inner_text(".ritem") and "定額法と定率法がある" in page.inner_text(".rpass")
    assert page.locator(".rtitle").get_attribute("target") == "_blank"
    assert "1件（40件の中から探しました）" in page.inner_text("#fcount")
    assert_accessible(page, state="過去の資料から探す（結果が出たところ）")
    page.get_by_label("探したい言葉").fill("量子")
    page.get_by_role("button", name="探す").click()
    page.wait_for_selector(".rempty >> text=見つかりませんでした")
    assert page.locator(".ritem").count() == 0 and "40件を調べました" in page.inner_text(".rempty")


def test_chat_page_finds_related_issues_when_the_fold_is_opened(e2e, monkeypatch):
    """詳細を確認ページの「過去の資料とつなげる」は、開いただけでは探さず、ボタンを押したときに探す。失敗したら、ボタンでやり直せる（#173）。"""
    from ui import related

    _, base, page = e2e
    folder = start.OUTPUT / "pdf" / "関連の本"
    (folder / "summaries").mkdir(parents=True)
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "summaries" / "p1.json").write_text(json.dumps({"title": "税", "summary": "要約"}), encoding="utf-8")
    calls = []

    def find(topic, exclude=lambda d: False, runner=None, docs=None, **kw):
        calls.append(topic)
        if len(calls) == 1:
            raise ValueError("過去の Issue を読み込めませんでした")
        item = {
            "number": 3,
            "title": "前の資料",
            "state": "open",
            "url": "https://github.com/me/books/issues/3",
            "repo": "me/books",
            "updated": "",
            "relevance": "",
            "reason": "",
            "where": "本文",
            "passage": "税の話",
        }
        return {"results": [item], "judged": False, "total": 9, "candidates": 1}

    monkeypatch.setattr(related, "find", find)
    page.goto(base + "/chat?name=" + quote("関連の本"))
    page.wait_for_selector("#cmain:not([hidden])")
    assert calls == []  # 開くまでは、Claude を呼ばない
    assert page.locator("#crfind").is_hidden()  # 右下のパネルの中に、閉じて置く
    page.locator("#cqa > summary").click()
    page.get_by_role("tab", name="過去の資料").click()
    assert page.get_by_role("button", name="過去の資料を探す").is_visible()
    page.wait_for_timeout(300)
    assert calls == []  # 開いただけでは、探さない
    page.get_by_role("button", name="過去の資料を探す").click()
    page.wait_for_selector("#crbody .msg.err")
    page.get_by_role("button", name="もう一度探す").click()
    page.wait_for_selector("#crbody .ritem")
    assert page.locator("#crfind").is_hidden()  # 探し終えたら、ボタンは出さない
    assert "#3 前の資料" in page.inner_text("#crbody") and "言葉が一致した順" in page.inner_text("#crbody")
    assert_accessible(page, state="詳細を確認（過去の資料とつなげる）")
    page.get_by_role("tab", name="質問").click()
    page.get_by_role("tab", name="過去の資料").click()  # 別のタブを見て戻っても、結果は残り、探し直さない
    assert len(calls) == 2


def test_url_merge_choice_appears_only_with_a_second_url(e2e):
    """「１つのよみものにまとめる」と説明は、URL が2つ以上入っているときだけ出す。"""
    _, base, page = e2e
    page.goto(base + "/new")
    page.locator("label", has=page.locator("input[name=mode][value=url]")).click()
    merge, hint = page.locator("#urlmerge").locator(".."), page.locator("#urlmerge-h")
    assert merge.is_hidden() and hint.is_hidden()
    page.locator("#url").fill("https://example.com/a")
    page.get_by_role("button", name="URLを1つ追加").click()
    assert merge.is_hidden() and hint.is_hidden()  # 欄を出しただけでは、出さない
    page.locator("#url2").fill("https://example.com/b")
    assert merge.is_visible() and hint.is_visible()
    page.get_by_role("button", name="この URL を消す（2つ目）").click()
    assert merge.is_hidden() and hint.is_hidden()


def test_the_nav_count_shows_loading_until_status_arrives(e2e):
    """ナビの「こたえる」の件数は、状況が届くまで「読み込み中」と分かる印を出す。"""
    from playwright.sync_api import expect

    _, base, page = e2e
    held = []
    page.route("**/api/status", lambda route: held.append(route))
    page.goto(base + "/")
    expect(page.locator("#nav-ask .spin")).to_be_visible()
    for route in held:
        route.continue_()
    page.unroute("**/api/status")
    expect(page.locator("#nav-ask .spin")).to_have_count(0)


def test_the_nav_count_stops_loading_when_status_fails(e2e):
    """読み込めなかったら、回り続けずに、理由とやり直すことを出す。"""
    from playwright.sync_api import expect

    _, base, page = e2e
    bad = {"status": 502, "content_type": "text/html", "body": "<html></html>"}
    page.route("**/api/status", lambda route: route.fulfill(**bad))
    page.goto(base + "/")
    expect(page.locator("#hmsg")).to_contain_text("読み込めませんでした")
    expect(page.locator("#hmsg")).to_contain_text("自動でやり直します")
    expect(page.locator("#nav-ask")).to_be_hidden()


def test_done_cards_line_up_in_two_columns_whatever_the_title_length(e2e):
    """完了のカードは、広い画面で2列。長いタイトルは1行で「…」にして、高さをそろえる。"""
    _, base, page = e2e
    long = "とても長いタイトルの資料" * 8
    books = [{"name": n, "label": "作業中", "detail": "", "working": True, "stoppable": True} for n in ("短い本", long)]
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": books}))
    page.goto(base + "/progress")
    page.locator("article.book.run").nth(1).wait_for()
    for book in books:
        book.update(label="完了", working=False, stoppable=False)
    page.evaluate("refresh()")
    done = page.locator(".donegrid article.book")
    done.nth(1).wait_for()
    a, b = done.nth(0).bounding_box(), done.nth(1).bounding_box()
    assert a["y"] == b["y"] and a["x"] < b["x"] and a["height"] == b["height"] and a["width"] == b["width"]
    title = done.nth(1).locator(".bname")
    assert title.evaluate("e => e.scrollWidth > e.clientWidth") and title.get_attribute("title") == long
    page.set_viewport_size({"width": 390, "height": 800})
    a, b = done.nth(0).bounding_box(), done.nth(1).bounding_box()
    assert a["x"] == b["x"] and b["y"] > a["y"] and a["height"] == b["height"]  # 狭い幅では1列
    assert page.evaluate("document.documentElement.scrollWidth") <= 390


def test_choosing_the_answers_again_is_offered_only_after_stopping(e2e):
    """「回答を選び直す」も作業を止める操作。動いている間は「中断」だけにして、止めたあとに出す。"""
    _, base, page = e2e
    busy = {"detail": "", "working": True, "stoppable": True, "reopenable": True}
    running = {"name": "動く本", "label": "作業中", **busy}
    queued = {"name": "待つ本", "label": "順番待ち", **busy}
    stopped = {"name": "止めた本", "label": "中断", "detail": "作業を中断しました", "reopenable": True}
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": [running, queued, stopped]}))
    page.goto(base + "/progress")
    page.locator("article.book").nth(2).wait_for()

    def reopen(name):
        return page.locator("article.book", has_text=name).get_by_role("button", name="回答を選び直す")

    assert reopen("動く本").count() == 0 and reopen("待つ本").count() == 0 and reopen("止めた本").count() == 1
    reopen("止めた本").click()
    assert "作業を止めて" not in page.locator("article.book", has_text="止めた本").inner_text()


def test_the_bottom_of_the_page_does_not_repeat_the_working_names(e2e):
    """作業中の資料は、一覧のカードで分かる。画面の下に、名前を並べ直さない。"""
    _, base, page = e2e
    monitor = {"working": ["進行中の本"], "error": "", "interval": 120}
    book = {"name": "進行中の本", "label": "作業中", "detail": "", "working": True, "stoppable": True}
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": [book], "monitor": monitor}))
    page.goto(base + "/progress")
    page.locator("article.book.run").wait_for()
    assert page.locator("footer").is_hidden() and "作業中: " not in page.inner_text("body")


def test_working_cards_are_slim_and_come_first_on_the_answer_page(e2e):
    """「作業中」と「回答受付中」に分ける。作業中のカードは、工程・説明・URL・いまの作業を出さない。"""
    _, base, page = e2e
    ask = {"name": "これから答える本", "label": "回答待ち", "detail": "下で答えてください", "source": "PDF"}
    work = {
        "name": "進行中の本",
        "label": "参考文献を確認中",
        "detail": "確認済み 29/29本",
        "urls": ["https://example.com/a"],
        "working": True,
        "stoppable": True,
        "source": "URL",
    }
    waiting = {"name": "順番待ちの本", "label": "順番待ち", "detail": "自動で始めます", "source": "PDF"}
    books = [ask, work, waiting]
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": books}))
    page.goto(base + "/progress")
    cards = page.locator("article.book")
    cards.first.wait_for()

    def names():
        return page.locator("article.book .bname").all_inner_texts()

    assert names() == ["進行中の本", "順番待ちの本", "これから答える本"]
    assert page.locator("#list h2.section-title").all_inner_texts() == ["作業中", "回答受付中"]

    def section(name):
        return page.get_by_role("region", name=name, exact=True)

    assert section("作業中").locator("article.book").count() == 2
    assert section("回答受付中").locator("article.book").count() == 1
    slim = cards.nth(0)
    assert slim.locator(".stepper, .detail, .srcurls, .mblock, .src, .links").count() == 0
    assert cards.nth(1).locator(".qtag").inner_text() == "順番待ち"
    assert cards.nth(1).locator(".qwhy").inner_text() == "自動で始めます"  # 待つ理由（サーバーの説明文）
    assert cards.nth(1).locator(".bar.wait").count() == 1 and cards.nth(0).locator(".bar.wait").count() == 0

    def box(locator):
        return locator.bounding_box()

    title, stop = box(slim.locator(".bname")), box(slim.get_by_role("button", name="作業を中断"))
    assert stop["x"] > title["x"] and stop["y"] < title["y"] + title["height"]  # 見出しの右に並ぶ
    assert box(slim)["height"] <= 80 and box(slim.locator(".bar"))["y"] > stop["y"] + stop["height"]  # バーは下の縁
    page.set_viewport_size({"width": 390, "height": 800})
    title, stop = box(slim.locator(".bname")), box(slim.get_by_role("button", name="作業を中断"))
    assert stop["y"] >= title["y"] + title["height"]  # 狭い幅では、ボタンは下の段
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.set_viewport_size({"width": 1280, "height": 720})
    assert page.locator(".stepper").count() == 0  # 工程の図は、どのカードにも出さない
    assert_accessible(page, state="こたえる（進行中のカード）")
    slim.get_by_role("button", name="作業を中断").click()  # 1回目は、確認に変わるだけ
    assert slim.get_by_role("button", name="もう一度押すと作業を中断します").is_visible()

    work.update(label="完了", working=False)
    page.evaluate("refresh()")  # 完了しても、上に残り、中身の形はこれまでどおり
    done = page.locator("article.book[data-label='完了']")
    done.wait_for()  # 完了は、見出しの外の、いちばん上
    assert section("作業中").locator("article.book").count() == 1
    assert names()[0] == "進行中の本" and done.locator(".donemark").inner_text() == "完了"


def ask_and_hold(page, base, monkeypatch, summary):
    """要約を持つ資料の詳細のページで質問し、答えを返さずに待たせる。返る Event を set すると、答える。"""
    folder = start.OUTPUT / "pdf" / "待つ本"
    (folder / "summaries").mkdir(parents=True)
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "p1.json").write_text("{}", encoding="utf-8")
    (folder / "summaries" / "p1.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    (folder / "待つ本.pdf").write_bytes(b"%PDF-")
    release = threading.Event()
    monkeypatch.setattr(web.chat, "ask", lambda *a, **k: release.wait(30) and "答え")
    page.clock.install()
    page.goto(base + "/chat?name=" + quote("待つ本"))
    page.locator("#cqa > summary").click()
    page.locator("#cq").fill("これは何ですか")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.locator("#cwait:not([hidden])").wait_for()
    return release


def test_waiting_for_an_answer_reviews_the_summary_points_one_at_a_time(e2e, monkeypatch):
    """質問の答えを待つ間は、その資料の要点を1つずつ、マーカーを引いて出す。切り替えは止められる。"""
    _, base, page = e2e
    points = ["境目の値を選んで確かめる", "再現する手順を固定する"]
    release = ask_and_hold(page, base, monkeypatch, {"title": "税率", "summary": "本文", "points": points})
    wait = page.locator("#cwait")
    quote_ = wait.locator(".cpoint .mk")
    # 見出しの行と経過の秒数は、画面に出さない（読み上げにだけ、何を待っているかを伝える）
    assert wait.locator(".sr-only").inner_text() == "Claude が考えています。その間に、この資料のおさらい"
    assert wait.locator(".csec").count() == 0 and "30秒〜2分" in wait.inner_text()
    assert quote_.inner_text() == points[0] and wait.locator(".spin").count() == 0
    assert_accessible(page, state="詳細を確認（答えを待ちながら、おさらい）")
    page.clock.run_for(10_000)
    assert quote_.inner_text() == points[1]
    wait.get_by_role("button", name="切り替えを止める").click()
    page.clock.run_for(10_000)
    assert quote_.inner_text() == points[1]
    wait.get_by_role("button", name="切り替えを再開").click()
    page.clock.run_for(10_000)
    assert quote_.inner_text() == points[0]  # 最後まで出たら、はじめに戻る
    release.set()
    wait.wait_for(state="hidden")


def test_waiting_without_summary_points_shows_the_marker_lines(e2e, monkeypatch):
    """要点が無い資料では、本文に蛍光ペンを引く絵にする（切り替えるものが無いので、ボタンも出さない）。"""
    _, base, page = e2e
    release = ask_and_hold(page, base, monkeypatch, {"title": "税率", "summary": "本文"})
    wait = page.locator("#cwait")
    assert wait.locator(".sr-only").inner_text() == "Claude が読み返しています"
    assert wait.locator(".csec").count() == 0
    assert wait.locator(".cmarks i").count() == 3
    assert wait.locator("button, .spin").count() == 0
    release.set()
    wait.wait_for(state="hidden")


def test_the_commented_divider_stays_before_what_was_asked_after_the_draft(e2e):
    """下書きを作ったあとに聞いた分は、コメントに入っていないので、区切りより後ろに出す。"""
    _, base, page = e2e
    folder = start.OUTPUT / "pdf" / "区切りの本"
    (folder / "summaries").mkdir(parents=True)
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "p1.json").write_text("{}", encoding="utf-8")
    summary = {"title": "税率", "summary": "本文"}
    (folder / "summaries" / "p1.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    (folder / "digest.json").write_text(json.dumps({"issue": 7, "repo": "me/books"}), encoding="utf-8")
    (folder / "区切りの本.pdf").write_bytes(b"%PDF-")
    page.route("**/api/chat-comment", lambda route: route.fulfill(json={"ok": True}))
    url = base + "/chat?name=" + quote("区切りの本")
    page.goto(url)
    talk = [{"role": r, "text": t} for r, t in [("user", "1"), ("assistant", "2"), ("user", "3"), ("assistant", "4")]]
    kept = {"messages": talk, "draft": "メモ", "draftUpto": 2}
    page.evaluate("v => localStorage.setItem('chat:区切りの本', v)", json.dumps(kept))
    page.reload()
    page.get_by_role("button", name="Issueにコメントする").click()
    page.wait_for_selector(".cdone")
    classes = page.locator("#clog > *").evaluate_all("els => els.map(e => e.className)")
    assert classes == ["cmsg user", "cmsg assistant", "cdone", "cmsg user", "cmsg assistant"]


def test_an_open_page_keeps_working_after_the_server_restarts_and_draft_failures_say_to_wait(e2e, monkeypatch):
    """サーバーが立ち上がり直して合言葉が変わっても、開いたままの画面から送れる。下書きの失敗は、時間をおく案内にする。"""
    _, base, page = e2e
    folder = start.OUTPUT / "pdf" / "長く開いた本"
    (folder / "summaries").mkdir(parents=True)
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "p1.json").write_text("{}", encoding="utf-8")
    summary = {"title": "税率", "summary": "本文"}
    (folder / "summaries" / "p1.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    (folder / "digest.json").write_text(json.dumps({"issue": 7, "repo": "me/books"}), encoding="utf-8")
    monkeypatch.setattr(web.chat, "ask", lambda *a, **k: "答えです")

    def broken(*a, **k):
        raise ValueError("Claude の呼び出しに失敗しました")

    monkeypatch.setattr(web.chat, "draft", broken)
    page.goto(base + "/chat?name=" + quote("長く開いた本"))
    page.locator("#cqa > summary").click()
    monkeypatch.setattr(web, "TOKEN", "after-restart")  # 画面を開いたあとに、サーバーが立ち上がり直した
    page.locator("#cq").fill("これは何ですか")
    page.get_by_role("button", name="聞く", exact=True).click()
    page.locator(".cmsg.assistant", has_text="答えです").wait_for()
    page.get_by_role("button", name="コメントの下書きを作る").click()
    error = page.locator("#cpmsg.err")
    error.wait_for()
    assert error.inner_text() == (
        "下書きを作れませんでした。数分時間をおいて、「コメントの下書きを作る」を押してください。"
    )


def choose_url_file(page, text):
    page.set_input_files("#urlfile", files=[{"name": "list.txt", "mimeType": "text/plain", "buffer": text.encode()}])


def test_a_url_file_with_delimiters_sends_one_material_per_group(e2e, monkeypatch):
    """「===」で区切った URL のファイルは、まとまりごとに1つの資料にする。4つ以上のまとまりは、断る。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    open_url_form(page, base)
    page.get_by_role("switch", name="URL を書いたファイルで、まとめて送る").check()
    a = [f"https://example.com/posts/a-{i}" for i in (1, 2)]
    b = [f"https://example.com/posts/b-{i}" for i in (1, 2, 3, 4)]
    choose_url_file(page, "\n".join([*a, "===", "https://example.com/posts/c"]))
    page.locator("#urlstaged").wait_for()
    assert "2件の資料" in page.locator("#urlstaged-t").inner_text()
    assert page.locator("#urlmerge").is_hidden()  # 区切りがあるファイルは、区切りを優先する
    choose_url_file(page, "\n".join([*a, "===", *b]))
    page.locator("#msg.err >> text=2つ目のまとまりに4つ").wait_for()
    assert page.locator("#urlstaged").is_hidden()  # 前に選んだものを、そのまま送らない
    page.get_by_role("button", name="URL を送る").click()
    assert not web_to_pdf.pending_requests(start.INBOX)
    choose_url_file(page, "\n".join([*a, "===", "https://example.com/posts/c"]))
    page.locator("#urlstaged").wait_for()
    assert_accessible(page, state="わたす（区切った URL のファイルを選んだ状態）")
    page.get_by_role("button", name="URL を送る").click()
    page.locator("#msg.ok >> text=2件を受け付けました").wait_for()
    sent = [json.loads(p.read_text(encoding="utf-8")) for p in web_to_pdf.pending_requests(start.INBOX)]
    assert sorted(r.get("urls") or [r["url"]] for r in sent) == sorted([a, ["https://example.com/posts/c"]])


@pytest.mark.parametrize("by_file", [False, True])
def test_merged_urls_are_acknowledged_in_the_heading_with_only_the_name(e2e, monkeypatch, by_file):
    """1つにまとめて送ったときは、まとめたことを見出しに書き、下には名前だけを出す（画面の欄でも、ファイルでも）。"""
    _, base, page = e2e
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    rows = open_url_form(page, base)
    urls = [f"https://example.com/posts/m-{i}" for i in (1, 2, 3)]
    if by_file:
        page.get_by_role("switch", name="URL を書いたファイルで、まとめて送る").check()
        choose_url_file(page, "\n".join(urls))
        page.locator("#urlstaged").wait_for()
    else:
        for i, url in enumerate(urls):
            if i:
                page.get_by_role("button", name="URLを1つ追加").click()
            rows.nth(i).locator("input").first.fill(url)
    page.locator("#urlmerge").check()
    page.get_by_role("button", name="URL を送る").click()
    page.locator("#msg.ok >> text=を受け付けました").wait_for()
    assert page.locator("#msg .done-body > strong").inner_text() == "1件を受け付けました（3つの URL を1つにまとめる）"
    assert page.locator("#msg li").all_inner_texts() == ["m-1"]
    assert page.locator("#msg .done-body > p").count() == 0


def test_the_chat_page_shows_the_shared_urls_next_to_the_source_badge(e2e):
    """詳細を確認ページ: 共有した URL を、バッジの右に出す（1件はドメイン、複数は一覧、4件以上は3件＋「他N件」）。"""
    _, base, page = e2e
    folder = start.OUTPUT / "url" / "共有の本"
    (folder / "summaries").mkdir(parents=True)
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (folder / "summaries" / "p1.json").write_text(json.dumps({"title": "税", "summary": "要約"}), encoding="utf-8")
    urls = [f"https://www.site{i}.example/blog/post-{i}" for i in range(1, 6)]
    shown = {"urls": urls[:1], "digest_url": "https://github.com/me/books/issues/9"}

    def patch(route):
        data = route.fetch().json()
        route.fulfill(json={**data, **shown})

    page.route("**/api/chat?*", patch)

    def load():
        page.goto(base + "/chat?name=" + quote("共有の本"))
        page.wait_for_selector("#cmain:not([hidden])")
        return page.locator(".csrcrow")

    row = load()
    assert row.locator(".csrc a").count() == 1 and row.locator(".csrc a").inner_text().startswith("site1.example")
    assert row.locator(".csrchead").count() == 0 and row.locator(".csrmore").count() == 0
    assert row.locator(".csrc a").get_attribute("href") == urls[0]
    assert row.locator(".csrc a").get_attribute("target") == "_blank"
    shown["urls"] = urls[:3]
    row = load()
    assert row.locator(".csrchead").inner_text() == "元の記事（3件）"
    assert row.locator(".csrlist a").count() == 3 and row.locator(".csrmore").count() == 0
    assert "site2.example" in row.locator(".csrlist li").nth(1).inner_text() and "post-2" in row.inner_text()
    shown["urls"] = urls
    row = load()
    assert row.locator(".csrchead").inner_text() == "元の記事（5件）"
    assert row.locator(".csrlist a").count() == 3
    more = row.locator(".csrmore a")
    assert more.inner_text().startswith("他2件は Issue #9") and more.get_attribute("href").endswith("/issues/9")
    shown["urls"] = []
    assert load().locator(".csrc").count() == 0  # PDF の資料は、何も出さない
    assert_accessible(page, state="詳細を確認（共有した URL）")


def _pin_books(n=7):
    return [
        {"name": f"本{i}", "title": f"資料{i}", "label": "完了", "answered_at": f"2026-01-{30 - i:02}", "source": "PDF"}
        for i in range(n)
    ]


def test_pinned_books_show_in_the_bar_whatever_the_search_and_stop_at_five(e2e):
    """ピン止め（#216）: 検索・ページに関係なく上の欄に出る。付けた直後に見た目が変わる。"""
    _, base, page = e2e
    books = _pin_books(12)
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": books, "pins": ["本11", "本3"]}))
    saved = []

    def api_pin(route):
        body = json.loads(route.request.post_data)
        saved.append(body)
        route.fulfill(json={"ok": True, "pins": ["本11", "本3", body["name"]] if body["pinned"] else ["本3"]})

    page.route("**/api/pin", api_pin)
    page.goto(
        base + "/library?q=%E8%B3%87%E6%96%990"
    )  # 「資料0」だけに絞る（ピンの資料は、絞り込みにも1ページ目にも無い）
    page.wait_for_selector("#pinbar:not([hidden])")
    assert (
        page.locator("#pinlist .pinttl").all_inner_texts() == ["資料11", "資料3"]
        and page.inner_text("#pinn") == "2 / 5"
    )
    assert page.locator("#list .cpin").count() == 1
    assert page.inner_text("#pinh").startswith("Pinned")
    page.get_by_role("button", name="Pin: 資料0").click()
    page.get_by_text("ピン止めしました: 資料0").wait_for()
    assert saved == [{"name": "本0", "pinned": True}]
    assert page.locator("#list").get_by_role("button", name="Unpin: 資料0").get_attribute("aria-pressed") == "true"
    assert page.locator("#pinlist .pinttl").all_inner_texts()[-1] == "資料0"
    # 外すと「元に戻す」が出る（押し間違いに気づける）
    page.locator("#pinlist").get_by_role("button", name="Unpin: 資料11").click()
    page.get_by_text("ピンを外しました: 資料11").wait_for()
    assert page.locator("#pinundo").count() == 1


def test_a_sixth_pin_is_refused_and_a_failed_save_restores_the_view(e2e):
    _, base, page = e2e
    books = _pin_books(7)
    five = [f"本{i}" for i in range(5)]
    page.route("**/api/status", lambda r: r.fulfill(json={"ok": True, "books": books, "pins": five}))
    page.goto(base + "/library")
    page.wait_for_selector("#pinbar:not([hidden])")
    full = page.get_by_role("button", name="Pin: 資料5")
    assert full.get_attribute("aria-disabled") == "true"
    full.click(force=True)  # aria-disabled のボタンも、押せる（理由を出す）
    page.get_by_text("ピンは5件までです").wait_for()
    assert page.locator("#pinlist .pinrow").count() == 5
    # 保存に失敗したら、元に戻して理由を出す
    page.route("**/api/pin", lambda r: r.fulfill(status=500, body="boom"))
    page.locator("#pinlist").get_by_role("button", name="Unpin: 資料0").click()
    page.get_by_text("元の状態に戻しました").wait_for()
    assert page.locator("#pinlist .pinrow").count() == 5


def test_the_detail_page_pins_and_unpins(e2e):
    gh, base, page = e2e
    ready_to_answer(gh)
    info = {
        "ok": True,
        "title": "資料",
        "source": "PDF",
        "digest_url": "",
        "issue_state": "",
        "pins": [],
        "summaries": [],
        "references": [],
        "explainer": False,
        "images": False,
        "usage": None,
    }
    page.route("**/api/chat?*", lambda r: r.fulfill(json=info))
    page.route("**/api/pin", lambda r: r.fulfill(json={"ok": True, "pins": [NAME]}))
    page.goto(base + "/chat?name=" + quote(NAME))
    btn = page.locator("#cpin")
    btn.wait_for()
    assert btn.inner_text() == "Pin"  # 文言は、押すと起きること
    btn.click()
    page.wait_for_function("document.querySelector('#cpin').textContent==='Unpin'")
    assert btn.get_attribute("aria-pressed") is None and "on" in btn.get_attribute("class").split()


def test_an_empty_title_stops_the_confirm_before_anything_is_sent(e2e):
    """タイトルが空なら、補足のコメントも投稿せずに止める（投稿だけが先に進むと、返事として読まれる）。"""
    gh, base, page = e2e
    ready_to_answer(gh)
    page.goto(base + "/progress")
    card = page.locator("article.book", has_text=NAME)
    card.locator(".fchk").first.wait_for()
    card.locator(".fchk", has_text="実務に使う").locator("input").check()
    card.locator(".fchk", has_text="3色（注意を積極的に）").locator("input").check()
    card.locator(".note").fill("補足です")
    card.locator(".ttl").fill("  ")
    card.get_by_role("button", name="回答を確定して作業を始める").click()
    page.wait_for_selector(".pmsg >> text=タイトルが空です")
    assert gh.comments[gh.open[NAME]] == []
    assert card.locator(".note").input_value() == "補足です"

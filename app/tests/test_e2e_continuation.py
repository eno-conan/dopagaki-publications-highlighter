"""続きの資料（#225）の画面: 詳細のボタンと「つながり」、わたすの帯、一覧のカード。"""

from __future__ import annotations

from urllib.parse import quote

from tests import test_e2e
from tests.axe_helper import assert_accessible

NAME = test_e2e.NAME
ready_to_answer = test_e2e.ready_to_answer
e2e = test_e2e.e2e  # 部品（fixture）は、test_e2e.py のものをそのまま使う

INFO = {
    "ok": True,
    "name": NAME,
    "title": "資料",
    "source": "URL",
    "digest_url": "https://github.com/me/books/issues/12",
    "issue_state": "open",
    "pins": [],
    "visits": 0,
    "summaries": [],
    "references": [],
    "explainer": False,
    "images": False,
    "usage": None,
    "family": {"parent": None, "children": []},
}


def open_detail(page, base, **over):
    page.route("**/api/chat?*", lambda r: r.fulfill(json={**INFO, **over}))
    page.route("**/api/visit", lambda r: r.fulfill(json={"ok": True, "visits": 1}))
    page.goto(base + "/chat?name=" + quote(NAME))
    page.locator("#cpin").wait_for()


def test_detail_has_a_button_right_of_the_issue_button_that_opens_the_new_page_with_the_parent(e2e):
    gh, base, page = e2e
    ready_to_answer(gh)
    open_detail(page, base)
    row = page.locator(".cissuerow")
    assert [b.inner_text().strip() for b in row.locator(".btn").all()] == ["Close", "SubIssue"]
    go = row.get_by_role("link", name="SubIssueを作成")
    # 印は、文言の前に1つだけ（後ろの矢印は、意味が分からないので置かない）
    assert go.locator("svg").count() == 1 and go.evaluate("e => e.firstChild === e.querySelector('svg')")
    assert go.get_attribute("href") == "/new?parent=" + quote(NAME)
    assert page.locator("#cfamily").is_hidden()  # つながりが無いときは、欄ごと出さない


def test_detail_hides_the_button_without_a_summary_issue(e2e):
    gh, base, page = e2e
    ready_to_answer(gh)
    open_detail(page, base, digest_url="", issue_state="")
    assert page.get_by_role("link", name="SubIssueを作成").count() == 0


def test_detail_shows_the_parent_and_the_children(e2e):
    gh, base, page = e2e
    ready_to_answer(gh)
    family = {
        "parent": {"title": "元の資料", "url": "https://github.com/me/books/issues/3", "name": "元"},
        "children": [
            {"title": "続きA", "url": "https://github.com/me/books/issues/20", "name": "続きA"},
            {"title": "GitHub だけの続き", "url": "https://github.com/me/books/issues/21"},
        ],
    }
    open_detail(page, base, family=family)
    box = page.locator("#cfamily")
    box.wait_for()
    assert box.get_by_role("link", name="元の資料").get_attribute("href") == "/chat?name=" + quote("元")
    assert "続き（2件）" in box.inner_text()
    other = box.get_by_role("link", name="GitHub だけの続き（新しいタブ）")  # よむに無いものは、GitHub へ
    assert other.get_attribute("target") == "_blank"
    assert_accessible(page, state="詳細（つながり）")


def test_detail_says_so_when_the_family_could_not_be_read_and_retries(e2e):
    gh, base, page = e2e
    ready_to_answer(gh)
    open_detail(page, base, family={"parent": None, "children": [], "error": True})
    assert "つながりを読み込めませんでした" in page.locator("#cfambody").inner_text()
    page.unroute("**/api/chat?*")
    page.route(
        "**/api/chat?*",
        lambda r: r.fulfill(
            json={**INFO, "family": {"parent": None, "children": [{"title": "続きA", "url": "u", "name": "続きA"}]}}
        ),
    )
    page.get_by_role("button", name="もう一度読み込む").click()
    page.get_by_role("link", name="続きA").wait_for()


def test_new_page_shows_the_parent_banner_and_it_can_be_dropped(e2e):
    gh, base, page = e2e
    page.route("**/api/chat?*", lambda r: r.fulfill(json={**INFO, "title": "元の資料"}))
    page.goto(base + "/new?parent=" + quote("元の資料") + "&link=x")
    page.locator("#intake").wait_for()
    assert "『元の資料』の続きとしてわたします" in page.locator("#parent-t").inner_text()
    assert page.locator("#linkbox").is_hidden()  # 「まとめる」とは、同時に使えない
    assert_accessible(page, state="わたす（続きの帯）")
    page.get_by_role("button", name="続きにしない").click()
    assert page.locator("#parentbox").is_hidden() and page.url.endswith("/new")


def test_new_page_drops_a_parent_that_cannot_be_found_and_says_why(e2e):
    gh, base, page = e2e
    page.route("**/api/chat?*", lambda r: r.fulfill(json={"ok": False, "error": "資料が見つかりません"}))
    page.goto(base + "/new?parent=nothing")
    page.locator("#intake").wait_for()
    assert page.locator("#parentbox").is_hidden()
    assert "続きにする先のよみものを読み込めませんでした" in page.locator("#msg").inner_text()


def test_the_parent_rides_along_when_text_is_sent(e2e):
    gh, base, page = e2e
    page.route("**/api/chat?*", lambda r: r.fulfill(json={**INFO, "title": "元の資料"}))
    seen = []
    page.route(
        "**/api/text", lambda r: (seen.append(r.request.post_data_json), r.fulfill(json={"ok": True, "name": "子"}))
    )
    page.goto(base + "/new?parent=" + quote("元の資料"))
    page.locator("#intake").wait_for()
    page.get_by_role("radio", name="テキスト", exact=True).check()
    page.locator("#textbody").fill("本文です。" * 20)
    page.locator("#textname").fill("子")
    page.get_by_role("button", name="テキストを送る").click()
    page.wait_for_function("document.querySelector('#msg').innerText.includes('受け付けました')")
    assert seen and seen[0]["parent"] == "元の資料" and "links" not in seen[0]


def test_list_card_shows_the_parent_and_the_number_of_children(e2e):
    gh, base, page = e2e
    done = {
        "name": "子",
        "title": "子の題",
        "label": "完了",
        "source": "URL",
        "chat": True,
        "visits": 2,
        "parent": {"title": "親の題", "url": "https://github.com/me/books/issues/3", "name": "親"},
    }
    parent = {"name": "親", "title": "親の題", "label": "完了", "source": "URL", "chat": True, "children": 3}
    page.route(
        "**/api/status",
        lambda r: r.fulfill(
            json={
                "books": [done, parent],
                "pins": [],
                "repo_url": "",
                "monitor": {"ok": True, "working": [], "queued": []},
            }
        ),
    )
    page.goto(base + "/library")
    page.locator("article.book").first.wait_for()
    cards = page.locator("article.book")
    assert cards.filter(has_text="子の題").get_by_role("link", name="『親の題』の続き").get_attribute("href") == (
        "/chat?name=" + quote("親")
    )
    kids = cards.get_by_role("link", name="続き 3件")
    assert kids.get_attribute("href") == "/chat?name=" + quote("親") + "#cfamily"
    # 出どころのバッジと回数は、同じ行に並ぶ
    meta = cards.filter(has_text="子の題").locator(".bmeta")
    assert meta.locator(".src").bounding_box()["y"] == meta.locator(".vis").bounding_box()["y"]
    # つながりの印（鎖）は、バッジと回数の間に、同じ行で並ぶ。親のリンクも、文字は出さず印だけ
    fam = meta.locator(".fam")
    assert fam.bounding_box()["y"] == meta.locator(".vis").bounding_box()["y"]
    assert meta.locator(".src").bounding_box()["x"] < fam.bounding_box()["x"] < meta.locator(".vis").bounding_box()["x"]

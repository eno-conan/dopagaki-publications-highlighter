"""全文の和訳の画面: 回答のスイッチ（確定ボタンのすぐ上）と、「よむ」の詳細の「要約／全文」のタブ。"""

import json
import re

import ask_issue
import read_answers
import start
from tests import test_e2e
from tests.axe_helper import assert_accessible

NAME = test_e2e.NAME
ready_to_answer = test_e2e.ready_to_answer
e2e = test_e2e.e2e  # 部品（fixture）は、test_e2e.py のものをそのまま使う

SWITCH = "全文の和訳も作る"


def _open(e2e, *, offer=True, line=f"- [ ] {ask_issue.TRANSLATE}"):
    gh, base, page = e2e
    ready_to_answer(gh)
    number = gh.open[NAME]
    body = "".join(x for x in gh.body[number].splitlines(keepends=True) if ask_issue.TRANSLATE not in x)
    start_line = f"- [ ] {ask_issue.START}"
    gh.body[number] = body.replace(start_line, f"{line}\n{start_line}") if offer else body
    page.goto(base + "/progress")
    pane = page.locator(".pane")
    pane.locator(".form .fchk input").first.wait_for()
    return gh, number, page, pane


def test_the_switch_is_off_and_right_above_the_start_button(e2e):
    _, _, page, pane = _open(e2e)
    sw, go = pane.get_by_role("switch", name=SWITCH), pane.locator(".go")
    assert sw.is_visible() and not sw.is_checked()
    assert pane.locator(".form", has_text=SWITCH).count() == 0  # 設問の中に、もう1つ出さない
    box, btn = pane.locator(".transbox").bounding_box(), go.bounding_box()
    assert 0 <= btn["y"] - (box["y"] + box["height"]) <= 16  # 間に、ほかのものを挟まない
    assert_accessible(page, state="回答（和訳のスイッチ）")
    pane.get_by_role("switch", name="分け方を変えたい").check()
    assert not sw.is_visible()  # 作業が始まらないので、選ばせない


def test_the_choice_survives_redrawing_and_reaches_the_issue(e2e):
    gh, number, page, pane = _open(e2e)
    pane.get_by_role("switch", name=SWITCH).check()
    page.evaluate(f"loadPanel(PANELS[{NAME!r}])")
    page.wait_for_function(f"!PANELS[{NAME!r}].dataset.loading")
    assert pane.get_by_role("switch", name=SWITCH).is_checked()
    pane.locator(".go").click()
    page.wait_for_selector("article.book[data-label='作業中']")
    assert f"- [x] {ask_issue.TRANSLATE}" in gh.body[number]
    assert read_answers.parse_body(gh.body[number]).translate


def test_a_recommended_translation_starts_on_and_can_be_turned_off(e2e):
    """原文が日本語でない資料（最初からチェックと「← 推奨」が付く）では、スイッチがオンで出て、オフにもできる。"""
    line = f"{ask_issue.TRANSLATE}{ask_issue.RECOMMENDED}"
    gh, number, page, pane = _open(e2e, line=f"- [x] {line}")
    sw = pane.get_by_role("switch", name=SWITCH)
    assert sw.is_visible() and sw.is_checked()
    assert pane.locator(".form", has_text=SWITCH).count() == 0
    sw.uncheck()
    pane.locator(".go").click()
    page.wait_for_selector("article.book[data-label='作業中']")
    assert f"- [ ] {line}" in gh.body[number] and not read_answers.parse_body(gh.body[number]).translate


def test_an_issue_without_the_item_shows_no_switch_and_can_be_answered(e2e):
    gh, number, page, pane = _open(e2e, offer=False)
    assert not pane.locator(".transbox").is_visible()
    pane.locator(".go").click()
    page.wait_for_selector("article.book[data-label='作業中']")
    assert f"- [x] {ask_issue.START}" in gh.body[number]


def _finished(name, translation=None):
    folder = start.OUTPUT / "url" / name
    (folder / "summaries").mkdir(parents=True)
    (folder / "highlights").mkdir()
    plan = {"split": {"approved": ["p1"]}, "articles": [{"id": "p1", "title": "A", "target": True}]}
    (folder / "articles.json").write_text(json.dumps(plan), "utf-8")
    (folder / "highlights" / "p1.json").write_text("{}", "utf-8")
    (folder / "summaries" / "p1.json").write_text('{"title": "要約の題", "summary": "要約の本文"}', "utf-8")
    if translation:
        (folder / "translations").mkdir()
        (folder / "translations" / "p1.md").write_text(translation, "utf-8")


def test_the_detail_page_switches_between_the_summary_and_the_full_text(e2e):
    _, base, page = e2e
    code = "x = '" + "a" * 300 + "'"
    _finished("eng", f"# 訳した題\n\n## 節\n\n訳文。\n\n> [!WARNING]\n> 注意点\n\n```\n{code}\n```\n")
    page.goto(base + "/chat?name=eng")
    summary, full = page.get_by_role("tab", name="要約"), page.get_by_role("tab", name="全文")
    full.wait_for()
    assert summary.get_attribute("aria-selected") == "true"
    assert page.locator("#csum").is_visible() and not page.locator("#cfull").is_visible()
    full.click()
    assert page.locator("#cfull").is_visible() and not page.locator("#csum").is_visible()
    assert page.locator("#cfull .malert-warning").inner_text().split() == ["警告", "注意点"]
    assert_accessible(page, state="詳細（全文）")
    page.set_viewport_size({"width": 375, "height": 800})  # 長いコードで、ページごと横にずれない
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    full.press("ArrowLeft")
    assert page.locator("#csum").is_visible() and page.evaluate("document.activeElement.id") == "rtab-s"


def test_without_a_translation_the_detail_page_has_no_tabs(e2e):
    _, base, page = e2e
    _finished("plain")
    page.goto(base + "/chat?name=plain")
    page.locator("#csum .md").wait_for()
    assert page.locator("#rtabs").is_hidden() and not page.locator("#cfull").is_visible()
    assert page.get_by_role("heading", name=re.compile("^要約$")).is_visible()


def test_the_list_does_not_carry_the_full_text(e2e):
    _, base, page = e2e
    _finished("eng", "# 題\n\nとても長い訳文\n")
    assert "とても長い訳文" not in page.request.get(base + "/api/status").text()

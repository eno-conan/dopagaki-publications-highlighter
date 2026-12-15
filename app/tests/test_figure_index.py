"""figure_index（図・表・コード例の数と見出し）と、plan_issue・ask_issue への組み込みのテスト。"""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf

import ask_issue as ask
import figure_index as fi
import plan_issue
import read_answers

PAGES = {
    1: "第1章 はじめに\n図1-1 脆弱性と脅威と資産の関係\n表1-1 用語の一覧\nリスト1-1 ログを読むコード\n"
    "図1-1 は再掲。図1-2 のように考えます。\n第2章の図2-1を参照してください。",
    2: "▼図1-2 攻撃の流れ\nFigure 3 Overview of logs\n代表1の例は表1-1を参照。",
}


def make_pdf(path: Path, pages: dict[int, str], toc: list | None = None) -> Path:
    doc = pymupdf.open()
    font = pymupdf.Font("cjk")
    for n in range(1, max(pages) + 1):
        page = doc.new_page()
        page.insert_font(fontname="cjk", fontbuffer=font.buffer)
        page.insert_textbox(pymupdf.Rect(30, 30, 560, 800), pages.get(n, ""), fontname="cjk", fontsize=9)
    if toc:
        doc.set_toc(toc)
    doc.save(path)
    return path


def scan(tmp_path: Path, pages: dict[int, str]) -> list[dict]:
    doc = pymupdf.open(make_pdf(tmp_path / "a.pdf", pages))
    try:
        return fi.scan_pages(doc, [[1, len(pages)]])
    finally:
        doc.close()


def test_captions_are_read_with_titles(tmp_path):
    items = scan(tmp_path, PAGES)
    by = {(i["kind"], i["number"]): i for i in items}
    assert by[("figure", "1-1")]["title"] == "脆弱性と脅威と資産の関係"
    assert by[("figure", "1-1")]["source"] == "caption"
    assert by[("table", "1-1")]["title"] == "用語の一覧"
    assert by[("code", "1-1")]["title"] == "ログを読むコード"
    assert by[("figure", "1-2")]["title"] == "攻撃の流れ"  # ▼ つき
    assert by[("figure", "1-2")]["page"] == 2
    assert by[("figure", "3")]["title"] == "Overview of logs"  # Figure N


def test_sentence_start_is_not_a_caption_and_mentions_of_captioned_kinds_are_ignored(tmp_path):
    items = scan(tmp_path, PAGES)
    # 「図1-2 のように考えます」は見出しではない。図の見出しがあるので、言及（第2章の図2-1）も数えない
    assert [(i["kind"], i["number"]) for i in items if i["kind"] == "figure"] == [
        ("figure", "1-1"),
        ("figure", "1-2"),
        ("figure", "3"),
    ]
    assert all(i["source"] == "caption" for i in items)
    assert len(items) == 5


def test_mentions_are_used_when_no_caption(tmp_path):
    pages = {
        1: "二つの方式を比較します（表1）。結果は図1のとおりです。代表1の例は数えません。",
        2: "表1 を再び見ます。リスト2の設定が必要です。",
    }
    items = scan(tmp_path, pages)
    assert {(i["kind"], i["number"]) for i in items} == {("table", "1"), ("figure", "1"), ("code", "2")}
    assert all(i["source"] == "mention" for i in items)
    table = next(i for i in items if i["kind"] == "table")
    assert table["page"] == 1
    assert "比較します" in table["title"]
    assert fi.estimated_kinds(items) == ["figure", "table", "code"]


def test_no_figures(tmp_path):
    assert scan(tmp_path, {1: "図表はありません。ただの本文です。"}) == []
    assert fi.count_line({"figure": 0, "table": 0, "code": 0}, []) == "図表の言及なし"


def test_count_line_and_detail():
    assert fi.count_line({"figure": 12, "table": 5, "code": 0}, []) == "図12 / 表5"
    assert fi.count_line({"figure": 1, "table": 0, "code": 3}, ["code"]) == "図1 / コード例3（推定）"
    items = [
        {"kind": "figure", "number": "1-1", "title": "A <b>", "page": 1, "source": "caption"},
        {"kind": "code", "number": "2", "title": "B", "page": 2, "source": "mention"},
    ]
    detail = fi.detail_html(items)
    assert detail.startswith("<details>") and detail.endswith("</details>")
    assert "図1-1 A &lt;b&gt;" in detail  # HTML は無害にする
    assert "コード例（推定）: リスト2 B" in detail


def test_plan_issue_writes_counts_and_figures_json_and_keeps_edits(tmp_path):
    pdf = make_pdf(tmp_path / "book.pdf", PAGES, toc=[[1, "第1章 はじめに", 1]])
    assert plan_issue.main(["--pdf", str(pdf), "--unit", "book"]) == 0
    plan = json.loads((tmp_path / "articles.json").read_text(encoding="utf-8"))
    assert plan["articles"][0]["figures"] == {"figure": 3, "table": 1, "code": 1}
    assert "figures_estimated" not in plan["articles"][0]
    index = json.loads((tmp_path / "figures.json").read_text(encoding="utf-8"))
    entry = index["articles"]["p1-2"]
    assert entry["pages"] == [[1, 2]]
    # 人が直した題は、再実行で消えない（--rescan-figures で数え直す）
    entry["items"][0]["title"] = "直した題"
    (tmp_path / "figures.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    assert plan_issue.main(["--pdf", str(pdf), "--unit", "book"]) == 0
    assert (
        json.loads((tmp_path / "figures.json").read_text(encoding="utf-8"))["articles"]["p1-2"]["items"][0]["title"]
        == "直した題"
    )
    assert plan_issue.main(["--pdf", str(pdf), "--unit", "book", "--rescan-figures"]) == 0
    assert (
        json.loads((tmp_path / "figures.json").read_text(encoding="utf-8"))["articles"]["p1-2"]["items"][0]["title"]
        != "直した題"
    )


def test_issue_lists_counts_and_stays_readable_by_read_answers(tmp_path):
    pdf = make_pdf(tmp_path / "book.pdf", PAGES, toc=[[1, "第1章 はじめに", 1]])
    plan_issue.main(["--pdf", str(pdf), "--unit", "book"])
    plan = json.loads((tmp_path / "articles.json").read_text(encoding="utf-8"))
    index = fi.load_index(tmp_path / "figures.json")
    body = ask.render_body(plan, "本", purpose="実務に使う", recommend=["p1-2"], emphasis=[], figures=index)
    assert "  図3 / 表1 / コード例1" in body
    assert "<details><summary>題を見る</summary>" in body
    assert "図1-1 脆弱性と脅威と資産の関係" in body
    # 重点にする章の一覧には、数を出さない
    assert body.count("図3 / 表1 / コード例1") == 1
    # 数を添えても、チェックの読み取りは変わらない
    answers = read_answers.parse_body(body)
    assert answers.target_ids == ["p1-2"]
    assert answers.plan_ids == ["p1-2"]


def test_issue_without_figures_is_unchanged():
    plan = {"articles": [{"id": "p1-9", "title": "章", "name": "章", "first": 1, "last": 9}]}
    body = ask.render_body(plan, "本", purpose="実務に使う", recommend=["p1-9"], emphasis=[])
    assert "コード例" not in body and "図表の言及なし" not in body and "本文から数えた図表の数" not in body
    assert "題を見る" not in body


def test_count_line_with_images():
    figs = {"figure": 12, "table": 5, "code": 0}
    assert fi.count_line(figs, [], 8) == "図12 / 表5 / 画像8枚"
    assert fi.count_line({"figure": 0, "table": 0, "code": 0}, [], 3) == "図表の言及なし / 画像3枚"
    assert fi.count_line(figs, [], 0) == "図12 / 表5"  # 0枚は出さない
    # 本文が読めず図表を数えていない記事は、画像の数だけ
    assert fi.summary_line({"images": 4}) == "画像4枚"
    assert fi.summary_line({}) == ""


def test_tiny_images_are_skipped(tmp_path):
    big = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), False)
    tiny = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), False)
    doc = pymupdf.open()
    doc.new_page().insert_image(pymupdf.Rect(50, 50, 150, 150), pixmap=big)
    doc.new_page().insert_image(pymupdf.Rect(50, 50, 60, 60), pixmap=tiny)  # 小さい飾りは数えない
    try:
        assert fi.count_images(doc, [[1, 1]]) == 1
        assert fi.count_images(doc, [[2, 2]]) == 0
    finally:
        doc.close()


def test_issue_and_digest_show_image_counts():
    import digest

    plan = {
        "articles": [
            {
                "id": "p1-9",
                "title": "章",
                "name": "章",
                "first": 1,
                "last": 9,
                "target": True,
                "figures": {"figure": 2, "table": 0, "code": 0},
                "images": 5,
            },
        ]
    }
    body = ask.render_body(plan, "本", purpose="実務に使う", recommend=["p1-9"], emphasis=[])
    assert "図2 / 画像5枚" in body and "「画像○枚」" in body
    assert "図2 / 画像5枚" in digest.render_body(plan, None)

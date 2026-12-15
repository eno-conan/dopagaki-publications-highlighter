"""テキストの貼り付け・テキストファイルの取り込み（`text_to_pdf.py` と、その前後）。PDF 化は、偽物に差し替える。"""

from __future__ import annotations

import json
import re

import pymupdf
import pytest

import ask_issue
import digest
import start
import video_to_pdf
import web
import web_to_pdf
from core import layout
from ingest import text_to_pdf
from ui import web_pages


def fake_render(pages=1):
    def render(page_html, dest):
        with pymupdf.open() as doc:
            for _ in range(pages):
                doc.new_page()
            doc.save(dest)

    return render


@pytest.mark.parametrize(("source", "limit"), [("paste", text_to_pdf.MAX_PASTE), ("file", text_to_pdf.MAX_FILE_CHARS)])
def test_text_over_the_limit_is_refused_not_cut(source, limit):
    assert len(text_to_pdf.check_text("あ" * limit, source)) == limit
    with pytest.raises(ValueError, match="長すぎます"):
        text_to_pdf.check_text("あ" * (limit + 1), source)


def test_check_text_normalizes_and_refuses_what_is_not_text():
    assert text_to_pdf.check_text("\ufeff\r\n  字下げ\r\n次の行\r\n\r\n", "paste") == "  字下げ\n次の行"
    for bad, why in (("  \n ", "空です"), ("a\x00b", "テキストではない"), ("a\ud800", "読めない文字")):
        with pytest.raises(ValueError, match=why):
            text_to_pdf.check_text(bad, "paste")
    with pytest.raises(ValueError, match="送り方"):
        text_to_pdf.check_text("本文", "other")


def test_default_name_comes_from_the_file_then_the_first_line():
    assert text_to_pdf.default_name("本文", "C:\\tmp\\打合せ メモ.md") == "打合せ-メモ"
    assert text_to_pdf.default_name("\n## 今週の まとめ\n本文") == "今週の-まとめ"
    assert re.fullmatch(r"text-\d{8}-\d{6}", text_to_pdf.default_name("---\n"))


def test_html_escapes_the_text_and_turns_markdown_headings_into_bookmarks():
    page = text_to_pdf.build_html("名前", "# 章1\n<script>x</script>\n\n```\n# コメント\n```\n### C# の話 ###", "paste")
    assert "<h2>章1</h2>" in page and "<h4>C# の話</h4>" in page
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "<p>```\n# コメント\n```</p>" in page  # コードの中の # は、見出しにしない


def test_a_sent_text_becomes_a_pdf_under_output_text(tmp_path, monkeypatch):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    monkeypatch.setattr(video_to_pdf, "render_pdf", fake_render())
    name = web.save_text("## 見出し\n本文", "file", filename="dir/memo.md", inbox=inbox, output=output)
    assert name == "memo"
    mark = web_to_pdf.request_path(inbox, name)
    assert web_to_pdf.request_kind(mark) == "text"
    assert web_to_pdf.convert_pending(inbox, output) == [("memo", None)]
    source = json.loads((output / "text" / "memo" / "source.json").read_text(encoding="utf-8"))
    assert (source["kind"], source["from"], source["filename"]) == ("text", "file", "memo.md")
    assert "text" not in source  # 本文は、出どころの記録に残さない
    assert not mark.exists()
    moved = start.move_to_output(inbox / "memo.pdf", output)
    assert layout.book_kind(moved.parent) == "text" and layout.LABELS["text"] == "テキスト"


def test_a_taken_name_asks_before_replacing(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web.save_text("1回目", "paste", "同じ名前", inbox=inbox, output=output)
    with pytest.raises(web.NameTaken):
        web.save_text("2回目", "paste", "同じ名前", inbox=inbox, output=output)


def test_too_many_pages_fails_with_a_reason(tmp_path, monkeypatch):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    monkeypatch.setattr(video_to_pdf, "render_pdf", fake_render(web_to_pdf.MAX_PAGES + 1))
    web.save_text("本文", "paste", "長い", inbox=inbox, output=output)
    [(_, error)] = web_to_pdf.convert_pending(inbox, output)
    assert "ページ数が多すぎます" in (error or "") and not (output / "text").exists()


def test_question_issue_offers_only_the_summary_issue_for_text():
    plan = {"articles": [{"id": "a1", "title": "メモ", "first": 1, "last": 2, "target": True}]}
    body = ask_issue.render_body(
        plan, "メモ", purpose="実務に使う", recommend=["a1"], emphasis=[], output="サマリーIssueのみ", pasted=True
    )
    assert "- [x] サマリーIssueのみ" in body
    assert "] PDFにマーカー" not in body and "] 両方" not in body


def test_summary_issue_says_where_the_text_came_from():
    plan = {"articles": []}
    pasted = digest.render_body(plan, {"kind": "text", "from": "paste", "chars": 1234})
    assert "貼り付けたテキスト（1,234字）" in pasted
    filed = digest.render_body(plan, {"kind": "text", "from": "file", "filename": "a.md", "chars": 5})
    assert "テキストファイル `a.md`" in filed


@pytest.mark.parametrize("remote", [False, True])
def test_the_page_offers_text_everywhere_with_the_same_limits_as_the_server(monkeypatch, remote):
    monkeypatch.setattr(web_pages.repo_guard, "is_remote", lambda: remote)
    page = web_pages.render_page("/new", "t") or ""
    assert 'value="text"' in page
    assert (
        f"const MAXPASTE={text_to_pdf.MAX_PASTE}, MAXTEXTFILE={text_to_pdf.MAX_FILE_CHARS}, "
        f"MAXTEXTBYTES={text_to_pdf.MAX_FILE_BYTES};"
    ) in page

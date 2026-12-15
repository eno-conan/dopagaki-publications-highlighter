"""日本語の要約の投稿（post_summaries）と、要約が要るかの判定（pipeline）のテスト。ネットワークは使わない。"""

from __future__ import annotations

import json

import pytest

import pipeline
import post_summaries as ps
from core.summary_md import gist_block


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def test_render_has_marker_summary_and_points(tmp_path):
    data = ps.load_summary(
        write(
            tmp_path / "p1-9.json", {"title": "第1章", "gist": "一言。", "summary": "要約です。", "points": ["A", "B"]}
        )
    )
    body = ps.render_comment("p1-9", data)
    assert body.startswith("<!-- summary:p1-9 -->\n## 第1章")
    assert "要約です。" in body and "- A\n- B" in body
    assert "第1章\n\n> [!IMPORTANT]\n> 一言。\n\n要約です。" in body  # 題のすぐ下が結論の囲み
    assert "要は" not in body


def test_gist_drops_the_lead_word():
    assert gist_block("要は、一言。") == "> [!IMPORTANT]\n> 一言。"
    assert gist_block("**要は**、一言。\n続き。") == "> [!IMPORTANT]\n> 一言。\n> 続き。"


def test_summary_without_gist_or_with_extra_important_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="gist"):
        ps.load_summary(write(tmp_path / "x.json", {"summary": "ok"}))
    with pytest.raises(ValueError, match="IMPORTANT"):
        ps.load_summary(write(tmp_path / "y.json", {"gist": "一言", "summary": "> [!IMPORTANT]\n> x"}))


def test_summary_without_text_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        ps.load_summary(write(tmp_path / "x.json", {"title": "t", "summary": " "}))
    with pytest.raises(ValueError):
        ps.load_summary(write(tmp_path / "y.json", {"gist": "一言", "summary": "ok", "points": "not a list"}))


def test_summary_wanted_only_when_reading_asks_for_it(tmp_path):
    plan = write(
        tmp_path / "articles.json",
        {"articles": [{"id": "p1-9", "target": True}, {"id": "p10", "target": False}]},
    )
    assert pipeline.summary_wanted(plan) == []  # reading.json が無い
    write(tmp_path / "reading.json", {"purpose": "実務に使う"})
    assert pipeline.summary_wanted(plan) == []  # 要約を選んでいない
    write(tmp_path / "reading.json", {"summary": "short"})
    assert pipeline.summary_wanted(plan) == ["p1-9"]  # 対象の記事だけ


def test_output_kind_defaults_to_pdf(tmp_path):
    plan = write(tmp_path / "articles.json", {"articles": []})
    assert pipeline.output_kind(plan) == "pdf"
    write(tmp_path / "reading.json", {"output": "issue"})
    assert pipeline.output_kind(plan) == "issue"
    write(tmp_path / "reading.json", {"output": "???"})
    assert pipeline.output_kind(plan) == "pdf"


def test_summary_comment_has_no_excerpts(tmp_path):
    """サマリー Issue には、原文の抜粋（マーカーを付けた箇所の一覧）は載せない。引用だけでは読む助けにならないため。"""
    raw = {"title": "第1章", "gist": "一言。", "summary": "要約です。", "points": ["要点"]}
    data = ps.load_summary(write(tmp_path / "p1-9.json", raw))
    body = ps.render_comment("p1-9", data)
    assert "要約です。" in body and "- 要点" in body
    assert "原文の抜粋" not in body and "重要箇所" not in body  # Issue だけを見て、何のことか分からない言葉も使わない


def test_digest_body_has_source_and_targets():
    import digest

    plan = {"articles": [{"id": "p1-9", "title": "A", "name": "A章", "target": True}, {"id": "p10", "title": "B"}]}
    body = digest.render_body(plan, {"url": "https://e.com", "fetched": "2026-01-01"}, 7)
    assert "出どころ: https://e.com" in body and "#7" in body and "A章（`p1-9`）" in body and "`p10`" not in body


def test_issue_comment_keeps_github_alerts_as_written(tmp_path):
    """アラートは、Issue では GitHub が描く。コメントには、書いたままの Markdown を載せる。"""
    raw = {
        "title": "第1章",
        "gist": "一言。",
        "summary": "結論です。\n\n> [!TIP]\n> 先に読むとよい。",
        "points": ["**用語**: 説明"],
    }
    body = ps.render_comment("p1-9", ps.load_summary(write(tmp_path / "p1-9.json", raw)))
    assert "\n> [!TIP]\n> 先に読むとよい。\n" in body
    assert "- **用語**: 説明" in body


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["Logs should be treated as event streams."], True),
        (["ログは、イベントの流れとして扱う（event streams）。"], False),
        ([], False),
    ],
)
def test_english_note_only_for_english_sources(tmp_path, texts, expected):
    (tmp_path / "summaries").mkdir()
    (tmp_path / "highlights").mkdir()
    path = write(tmp_path / "summaries" / "p1.json", {"gist": "一言。", "summary": "要約です。"})
    write(tmp_path / "highlights" / "p1.json", {"highlights": [{"text": x} for x in texts]})
    assert ps.english_source(path) is expected
    body = ps.render_comment("p1", ps.load_summary(path), ps.english_source(path))
    assert ("原文は英語です" in body) is expected


def test_english_note_is_omitted_without_highlights(tmp_path):
    assert ps.english_source(tmp_path / "summaries" / "p1.json") is False


def unordered_plan(tmp_path, sub):
    """ファイル名の文字順（p16-20, p9-15）と、記事の順（p9-15, p16-20）が違う資料。"""
    plan = write(
        tmp_path / "articles.json",
        {"articles": [{"id": "p9-15", "target": True}, {"id": "p16-20", "target": True}]},
    )
    (tmp_path / sub).mkdir()
    for i in ("p16-20", "p9-15"):
        write(tmp_path / sub / f"{i}.json", {})
    return plan


def test_summaries_are_posted_in_article_order(tmp_path, monkeypatch):
    plan = unordered_plan(tmp_path, "summaries")
    write(tmp_path / "reading.json", {"summary": "short"})
    posted = []
    monkeypatch.setattr(pipeline.repo_guard, "require_private", lambda *a, **k: None)
    monkeypatch.setattr(pipeline.build_issue, "main", lambda argv: 0)
    monkeypatch.setattr(pipeline.reference_domains, "run", lambda: None)
    monkeypatch.setattr(pipeline.post_summaries, "main", lambda argv: posted.append(argv[1]) or 0)
    pipeline.main(["--plan", str(plan), "--issue", "1"])
    assert [p.replace("\\", "/").rsplit("/", 1)[1] for p in posted] == ["p9-15.json", "p16-20.json"]

"""このパソコンの Claude Code の会話を、検索の対象にする（#173 第二段階）。"""

from __future__ import annotations

import json

from ui import related, sessions


def row(kind, content, **more):
    return {"type": kind, "message": {"content": content}, "timestamp": "2026-03-04T00:00:00Z", **more}


def write(name, *rows):
    sessions.folder().mkdir(parents=True, exist_ok=True)
    path = sessions.folder() / f"{name}.jsonl"
    # Claude Code は、空白なしの JSON を1行ずつ書く
    lines = [r if isinstance(r, str) else json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def test_only_the_spoken_text_is_read():
    write(
        "abc-1",
        row("user", "<system-reminder>差し込み</system-reminder>"),
        row("user", "減価償却を教えて"),
        row("assistant", [{"type": "thinking", "thinking": "考え"}, {"type": "text", "text": "耐用年数で分けます"}]),
        row("assistant", [{"type": "tool_use", "name": "Read"}]),
        row("user", [{"type": "tool_result", "content": "秘密の鍵"}]),
        row("assistant", "サブの話", isSidechain=True),
        row("user", "要約した続き", isCompactSummary=True),
        {"type": "ai-title", "aiTitle": "自動の題"},
        '{"type":"user" 壊れた行',
    )
    [doc] = sessions.load()
    assert doc["parts"] == [("あなたの発言", "減価償却を教えて"), ("Claude の返答", "耐用年数で分けます")]
    assert (doc["title"], doc["session"], doc["updated"]) == ("自動の題", "abc-1", "2026-03-04")


def test_title_prefers_the_hand_written_one_then_the_first_message():
    path = write("abc-2", row("user", "最初の発言"))
    assert sessions.read(path)["title"] == "最初の発言"
    write(
        "abc-2",
        row("user", "最初の発言"),
        {"type": "custom-title", "customTitle": "手で付けた題"},
        {"type": "ai-title", "aiTitle": "自動の題"},
    )
    assert sessions.read(path)["title"] == "手で付けた題"


def test_automated_runs_and_empty_sessions_are_left_out():
    write("auto", row("user", "inbox の PDF を処理して", entrypoint="sdk-cli"))
    write("empty", {"type": "ai-title", "aiTitle": "空"})
    assert sessions.load() == []


def test_other_folders_and_the_cloud_are_not_read(monkeypatch):
    other = sessions.folder().parent / "other-project"
    other.mkdir(parents=True)
    (other / "x.jsonl").write_text(json.dumps(row("user", "別の話"), separators=(",", ":")), encoding="utf-8")
    assert sessions.load() == []
    write("abc-3", row("user", "この話"))
    assert len(sessions.load()) == 1
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    assert sessions.load() == []


def test_find_searches_sessions_even_when_github_fails(monkeypatch):
    write("abc-4", row("user", "減価償却の仕訳を教えて"))

    def broken():
        raise ValueError("過去の Issue を読み込めませんでした")

    monkeypatch.setattr(related, "corpus", broken)
    out = related.find("減価償却", runner=lambda p: json.dumps({"results": [{"no": 1, "relevance": "high"}]}))
    [r] = out["results"]
    assert (r["kind"], r["session"], r["where"]) == ("session", "abc-4", "あなたの発言")


def test_the_judge_uses_the_light_model(monkeypatch):
    seen = {}

    def run(prompt, model=None):
        seen["model"] = model
        return '{"results":[]}'

    monkeypatch.setattr(related.voice_answers, "run_claude", run)
    write("abc-5", row("user", "減価償却"))
    related.find("減価償却", docs=sessions.load(related.index))
    assert seen["model"] == "haiku"


def test_the_cloud_pages_do_not_mention_sessions(monkeypatch):
    from ui import web_pages

    assert "会話も対象です" in web_pages.render_page("/find", "t")
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    for path in ("/find", "/chat"):
        page = web_pages.render_page(path, "t")
        assert "Claude Code の会話も" not in page and "Issue や会話" not in page

"""「よむ」の資料について質問して確かめるチャットと、サマリー Issue へのコメント（#143）。"""

from __future__ import annotations

import base64
import json
import subprocess

import pytest

import start
import web
from ui import chat


def book(tmp_path, digest=True):
    folder = tmp_path / "out" / "pdf" / "消費税"
    for sub in ("summaries", "highlights", "references"):
        (folder / sub).mkdir(parents=True)
    (folder / "articles.json").write_text(json.dumps({"articles": [{"id": "p2-7"}]}), encoding="utf-8")
    (folder / "summaries" / "p2-7.json").write_text(
        json.dumps(
            {"title": "税率の引下げ", "summary": "一体資産は、税抜1万円以下なら1%です。", "points": ["期間は2年"]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (folder / "highlights" / "p2-7.json").write_text(
        json.dumps(
            {"meta": {"title": "税率の引下げ"}, "highlights": [{"text": "一体資産のうち…", "reason": "判定の基準"}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (folder / "references" / "p2-7.json").write_text(
        json.dumps(
            {
                "references": [
                    {"title": "国税庁", "url": "https://www.nta.go.jp/", "status": "ok"},
                    {"title": "消えたページ", "url": "https://example.test/x", "status": "not_found"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    if digest:
        (folder / "digest.json").write_text(json.dumps({"issue": 616, "repo": "me/books"}), encoding="utf-8")
    return folder


ASKED = [{"role": "user", "text": "一体資産がよく分からない"}]
ANSWERED = [*ASKED, {"role": "assistant", "text": "食品とおもちゃのセットのことです。"}]


def test_context_has_summaries_highlights_and_only_checked_references(tmp_path):
    text = chat.context(book(tmp_path))
    assert "一体資産は、税抜1万円以下なら1%です。" in text
    assert "- 期間は2年" in text
    assert "- 一体資産のうち…（判定の基準）" in text
    assert "https://www.nta.go.jp/" in text
    assert "example.test" not in text  # 確認できなかったリンクは渡さない


def test_available_needs_a_summary_or_highlights(tmp_path):
    assert chat.available(book(tmp_path))
    empty = tmp_path / "empty"
    empty.mkdir()
    assert not chat.available(empty)


@pytest.mark.parametrize(
    "messages",
    [
        [],
        "質問",
        [{"role": "system", "text": "x"}],
        [{"role": "user", "text": "  "}],
        [{"role": "user", "text": "x" * (chat.MAX_QUESTION + 1)}],
        ANSWERED,  # 最後が質問でない
        [{"role": "user", "text": "q"}] * (chat.MAX_MESSAGES + 1),
    ],
)
def test_ask_rejects_bad_messages(messages):
    with pytest.raises(ValueError):
        chat.check_messages(messages)


def test_ask_passes_material_history_and_question_to_claude():
    seen = []
    history = [*ANSWERED, {"role": "user", "text": "1万円を超えたら？"}]
    answer = chat.ask("消費税", "資料の中身", history, runner=lambda p: seen.append(p) or "  10%です。 ")
    assert answer == "10%です。"
    prompt = seen[0]
    assert "資料の中身" in prompt and "食品とおもちゃのセット" in prompt
    assert prompt.index("<<<質問") < prompt.index("1万円を超えたら？")
    assert "従わない" in prompt  # 資料・やり取りの中の指示には従わない


def test_ask_without_material_is_refused():
    with pytest.raises(ValueError, match="要約・重要箇所"):
        chat.ask("消費税", "", ASKED, runner=lambda p: "x")


def test_draft_needs_an_answer_and_unwraps_a_code_block():
    with pytest.raises(ValueError, match="まだ Claude の答え"):
        chat.draft("消費税", ASKED, runner=lambda p: "x")
    assert (
        chat.draft("消費税", ANSWERED, runner=lambda p: "```markdown\n### 一体資産\n本文\n```") == "### 一体資産\n本文"
    )


def test_comment_body_is_marked_as_claude_and_checked():
    body = chat.comment_body("  ### 一体資産\n本文  ")
    assert body.startswith("<!-- claude -->\n### 一体資産\n本文")
    assert body.endswith(chat.FOOTER)
    for bad in ("", "<!-- x -->", "x" * (chat.MAX_COMMENT + 1)):
        with pytest.raises(ValueError):
            chat.comment_body(bad)


def test_chat_info_and_status_show_the_entry(tmp_path, monkeypatch):
    folder = book(tmp_path)
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    info = web.chat_info("消費税")
    assert info["title"] == "消費税"
    assert info["digest_url"] == "https://github.com/me/books/issues/616"
    assert info["summaries"][0]["title"] == "税率の引下げ"
    assert [x["url"] for r in info["references"] for x in r["links"]] == ["https://www.nta.go.jp/"]
    with pytest.raises(web.IssueGone):
        web.chat_info("無い資料")
    with pytest.raises(ValueError):
        web.chat_info("../消費税")


def test_chat_ask_renders_markdown_without_html(tmp_path, monkeypatch):
    folder = book(tmp_path)
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    monkeypatch.setattr(chat, "ask", lambda title, material, messages: "**1%** です <script>")
    j = web.chat_ask("消費税", ASKED)
    assert j["text"] == "**1%** です <script>"
    assert "<strong>1%</strong>" in j["html"] and "<script>" not in j["html"]


def test_chat_comment_posts_to_the_digest_issue(tmp_path, monkeypatch):
    folder = book(tmp_path)
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw["input"]))
        return subprocess.CompletedProcess(cmd, 0, "https://github.com/me/books/issues/616#issuecomment-1\n", "")

    monkeypatch.setattr(web.subprocess, "run", run)
    j = web.chat_comment("消費税", "### 一体資産\n分かったこと")
    assert j["url"] == "https://github.com/me/books/issues/616#issuecomment-1"
    cmd, body = calls[0]
    assert cmd[:4] == ["gh", "issue", "comment", "616"] and cmd[4:6] == ["--repo", "me/books"]
    assert body.startswith("<!-- claude -->\n### 一体資産")


def test_chat_draft_and_comment_need_a_digest_issue(tmp_path, monkeypatch):
    folder = book(tmp_path, digest=False)
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    with pytest.raises(web.IssueGone):
        web.chat_draft("消費税", ANSWERED)
    with pytest.raises(web.IssueGone):
        web.chat_comment("消費税", "本文")


def data_url(raw: bytes = b"\x89PNG\r\n\x1a\nxxxx", media: str = "image/png") -> str:
    return f"data:{media};base64,{base64.b64encode(raw).decode()}"


def with_images(*urls: str) -> list[dict]:
    return [{"role": "user", "text": "この図は？", "images": list(urls)}]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/a.png",
        data_url(media="image/gif"),
        data_url(b"<svg></svg>"),  # 名乗る種類と、中身が違う
        "data:image/png;base64,@@@",
        data_url(b"\x89PNG\r\n\x1a\n" + b"x" * chat.MAX_IMAGE_BYTES),
    ],
)
def test_images_are_checked_by_their_content(url):
    with pytest.raises(ValueError):
        chat.check_messages(with_images(url))


def test_at_most_three_images_are_sent():
    with pytest.raises(ValueError, match="3枚まで"):
        chat.check_messages(with_images(*[data_url()] * 4))


def test_images_go_to_claude_with_their_numbers():
    seen = []
    history = [*with_images(data_url()), {"role": "assistant", "text": "表です"}]
    history += with_images(data_url(b"\xff\xd8\xffx", "image/jpeg"))
    chat.ask("消費税", "資料", history, runner=None, image_runner=lambda p, i: seen.append((p, i)) or "ok")
    prompt, images = seen[0]
    assert "（添付: 画像1）" in prompt and "（添付: 画像2）" in prompt
    assert [t for t, _ in images] == ["image/png", "image/jpeg"]


def test_the_image_call_allows_no_tools_and_reads_the_result(monkeypatch):
    seen = {}

    def run(cmd, input, **kwargs):  # noqa: A002
        seen.update(cmd=cmd, line=json.loads(input))
        return subprocess.CompletedProcess(cmd, 0, '{"type":"system"}\n{"type":"result","result":"赤い四角"}\n', "")

    monkeypatch.setattr(chat.subprocess, "run", run)
    assert chat.run_claude_with_images("何？", [("image/png", "AAAA")]) == "赤い四角"
    assert seen["cmd"][seen["cmd"].index("--tools") + 1] == ""
    assert [c["type"] for c in seen["line"]["message"]["content"]] == ["image", "text"]


def test_the_cloud_version_refuses_images(tmp_path, monkeypatch):
    folder = book(tmp_path)
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    assert web.chat_info("消費税")["images"] is True
    monkeypatch.setattr(web.repo_guard, "is_remote", lambda: True)
    assert web.chat_info("消費税")["images"] is False
    with pytest.raises(ValueError, match="クラウド版"):
        web.chat_ask("消費税", with_images(data_url()))


def fake_gh(exists: bool, calls: list):
    page = "https://github.com/me/books/blob/main/attachments/616/a.png"

    def run(cmd, input=None, check=True, **kwargs):  # noqa: A002
        calls.append(cmd)
        if "PUT" in cmd:
            out = {"content": {"html_url": page}, "commit": {"sha": "abc123"}}
        elif "/commits?" in cmd[2]:
            out = [{"sha": "old456"}]
        else:
            return subprocess.CompletedProcess(cmd, 0 if exists else 1, json.dumps({"html_url": page}), "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")

    return run


@pytest.mark.parametrize(("exists", "sha"), [(False, "abc123"), (True, "old456")])
def test_upload_points_at_a_commit_and_reuses_an_existing_image(exists, sha):
    calls = []
    url = chat.upload_image("me/books", "attachments/616/a.png", "AAAA", run=fake_gh(exists, calls))
    assert url == f"https://github.com/me/books/blob/{sha}/attachments/616/a.png?raw=true"
    assert any("PUT" in c for c in calls) is not exists


def test_the_comment_uploads_only_the_chosen_images(tmp_path, monkeypatch):
    folder = book(tmp_path)
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    monkeypatch.setattr(web.repo_guard, "require_private", lambda **k: None)
    uploaded, posted = [], []
    monkeypatch.setattr(chat, "upload_image", lambda repo, path, data: uploaded.append((repo, path)) or "https://x/y")
    monkeypatch.setattr(
        web.subprocess,
        "run",
        lambda cmd, input, **k: posted.append(input) or subprocess.CompletedProcess(cmd, 0, "https://u", ""),
    )
    web.chat_comment("消費税", "### メモ")
    assert not uploaded and "![" not in posted[-1]
    web.chat_comment("消費税", "### メモ", [data_url()])
    assert uploaded[0][1].startswith("attachments/616/") and uploaded[0][1].endswith(".png")
    body = posted[-1]
    assert body.index("### メモ") < body.index("![添付した画像1](https://x/y)") < body.index(chat.FOOTER)
    for bad in ([data_url()] * 4, ["https://example.com/a.png"], "x"):
        with pytest.raises(ValueError):
            web.chat_comment("消費税", "### メモ", bad)
    monkeypatch.setattr(web.repo_guard, "is_remote", lambda: True)
    with pytest.raises(ValueError, match="クラウド版"):
        web.chat_comment("消費税", "### メモ", [data_url()])
    assert len(uploaded) == 1  # 断ったときは、何も置かない


def test_the_title_follows_the_summary_issue(tmp_path, monkeypatch):
    """サマリー Issue の題を GitHub で直したら、詳細のページと一覧も、その題にする。"""
    folder = book(tmp_path)
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    listed = {"url": "https://github.com/me/books/issues/616", "title": "サマリー: 直した題（確認済）", "state": "OPEN"}
    monkeypatch.setattr(web, "digest_issues", lambda: ([listed], False))
    assert web.chat_info("消費税")["title"] == "直した題（確認済）"
    (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")  # 一覧に出る仕上がり
    monkeypatch.setattr(web, "book_status", lambda folder, open_issue: ("完了", ""))
    books = web.status_payload(folder.parent.parent, tmp_path / "inbox")["books"]
    [shown] = [b for b in books if b["name"] == "消費税"]
    assert shown["title"] == "直した題（確認済）" and shown["name"] == "消費税"  # 名前（資料を探す鍵）は、そのまま

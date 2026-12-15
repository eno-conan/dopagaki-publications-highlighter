"""メモ帳の Issue の URL の下見（memo_triage.py）。GitHub にも Claude にもつながない。"""

from __future__ import annotations

import memo_triage
from ui import page_fetch


def page(url: str) -> page_fetch.Response:
    return page_fetch.Response(200, url, "text/html", "<title>記事</title><p>テストの本文です。</p>")


def broken(url: str) -> page_fetch.Response:
    raise OSError("down")


def never(prompt: str) -> str:
    raise AssertionError("Claude を呼んではいけない")


def test_no_url_means_no_reply():
    assert memo_triage.build_reply("〇〇に使えるかも", get=page, runner=never) == ""


def test_own_reply_is_ignored():
    body = "<!-- claude -->\nhttps://example.com/a"
    assert memo_triage.build_reply(body, get=page, runner=never) == ""


def test_reply_has_marker_url_answer_and_checkbox():
    prompts = []

    def runner(prompt):
        prompts.append(prompt)
        return "**何の記事か**: テスト\n"

    reply = memo_triage.build_reply("https://example.com/a ちょっと気になる", get=page, runner=runner)

    assert reply.splitlines()[0] == "<!-- claude -->"
    assert "https://example.com/a" in reply
    assert "**何の記事か**: テスト" in reply
    assert "- [ ] サマリーにする" in reply
    assert "テストの本文です。" in prompts[0]
    assert "ちょっと気になる" in prompts[0]


def test_each_url_gets_its_own_checkbox():
    body = "https://example.com/a\nhttps://example.com/b"
    reply = memo_triage.build_reply(body, get=page, runner=lambda p: "ok")
    assert reply.count("- [ ] サマリーにする") == 2
    assert reply.index("example.com/a") < reply.index("example.com/b")


def test_urls_over_the_limit_are_reported():
    body = " ".join(f"https://example.com/{n}" for n in range(5))
    reply = memo_triage.build_reply(body, get=page, runner=lambda p: "ok")
    assert reply.count("- [ ] サマリーにする") == 3
    assert "3件まで" in reply


def test_unreadable_page_says_why_without_claude():
    reply = memo_triage.build_reply("https://example.com/a", get=broken, runner=never)
    assert "読めませんでした" in reply
    assert "サマリーにする" not in reply


def test_claude_failure_is_reported_and_other_urls_continue():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            raise ValueError("Claude を呼び出せませんでした: limit")
        return "二件目の下見"

    reply = memo_triage.build_reply("https://example.com/a https://example.com/b", get=page, runner=runner)

    assert "Claude を呼び出せませんでした: limit" in reply
    assert "二件目の下見" in reply


def test_mentions_and_images_from_claude_are_disabled():
    answer = "@someone 見て ![x](https://evil.example/p.png)"
    reply = memo_triage.build_reply("https://example.com/a", get=page, runner=lambda p: answer)
    assert "@someone" not in reply
    assert "![" not in reply


def test_main_posts_reply_from_environment():
    sent = []

    def run(cmd, **kwargs):
        sent.append((cmd, kwargs.get("input")))

    env = {"COMMENT_BODY": "https://example.com/a", "ISSUE_NUMBER": "7"}
    memo_triage.main(env, run=run, get=page, runner=lambda p: "ok")

    assert sent[0][0] == ["gh", "issue", "comment", "7", "--body-file", "-"]
    assert "ok" in sent[0][1]


def test_main_posts_nothing_without_url():
    def run(cmd, **kwargs):
        raise AssertionError("投稿してはいけない")

    memo_triage.main({"COMMENT_BODY": "メモ", "ISSUE_NUMBER": "7"}, run=run, get=page, runner=never)

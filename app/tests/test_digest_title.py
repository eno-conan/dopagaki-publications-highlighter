"""サマリー Issue の題は「<名前>（summary）」。前の形（「サマリー: <名前>」）の Issue も、同じように読める。"""

from __future__ import annotations

import json
import subprocess

import pytest

import continuation
import digest


def test_created_issue_title_starts_with_the_name(tmp_path, monkeypatch):
    plan = tmp_path / "articles.json"
    plan.write_text(json.dumps({"articles": [{"id": "p1-9", "title": "A", "target": True}]}), encoding="utf-8")
    calls = []

    def gh(cmd, **kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/me/books/issues/12\n")

    monkeypatch.setattr(digest.subprocess, "run", gh)
    monkeypatch.setattr(digest.repo_guard, "require_private", lambda *a: None)
    monkeypatch.setattr(digest.continuation, "attach_digest", lambda *a: None)
    digest.ensure(plan, "research-acceleration", question_issue=None)
    create = next(c for c in calls if c[1:3] == ["issue", "create"])
    assert create[create.index("--title") + 1] == "research-acceleration（summary）"


def test_list_issues_finds_new_and_old_titles(monkeypatch):
    titles = ["A（summary）", "サマリー: B", "別の Issue", "summary の話"]
    found = [{"number": n, "title": t, "url": f"u{n}", "comments": []} for n, t in enumerate(titles)]
    monkeypatch.setattr(
        digest.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(found)),
    )
    assert [i["title"] for i in digest.list_issues(None)] == ["A（summary）", "サマリー: B"]


@pytest.mark.parametrize("title", ["親（summary）", "サマリー: 親"])
def test_family_shows_the_name_without_the_mark(title):
    issues = [{"url": "u/1", "title": title}, {"url": "u/2", "title": "子（summary）", "parent": {"url": "u/1"}}]
    assert continuation.family(issues, "u/2", {})["parent"]["title"] == "親"

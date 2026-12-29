"""続きの資料（#225）: parent.json の運び方と、Issue の親付け（gh は呼ばない）。"""

from __future__ import annotations

import json
import subprocess

import pytest

import continuation
import digest

PARENT = {
    "name": "親の資料",
    "title": "親の題",
    "digest_url": "https://github.com/me/books/issues/123",
    "question_url": "https://github.com/me/private/issues/45",
}


class Gh:
    def __init__(self, fail: bool = False):
        self.calls: list[list[str]] = []
        self.fail = fail

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        if self.fail:
            raise subprocess.CalledProcessError(1, cmd, stderr="boom")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


def test_read_is_none_without_a_file_or_with_a_broken_one(tmp_path):
    assert continuation.read(tmp_path) is None
    (tmp_path / "parent.json").write_text("{broken", encoding="utf-8")
    assert continuation.read(tmp_path) is None
    (tmp_path / "parent.json").write_text(json.dumps({"name": "x"}), encoding="utf-8")
    assert continuation.read(tmp_path) is None  # サマリー Issue の URL が無いものは、親として使えない


def test_question_issue_becomes_a_sub_issue_and_is_remembered(tmp_path, monkeypatch):
    continuation.write(tmp_path, PARENT)
    gh = Gh()
    monkeypatch.setattr(subprocess, "run", gh)
    assert continuation.attach_question(tmp_path, 31) is True
    assert gh.calls == [["gh", "issue", "edit", "31", "--parent", PARENT["question_url"]]]
    assert continuation.read(tmp_path)["attached"]["question"] is True
    assert continuation.attach_question(tmp_path, 31) is True
    assert len(gh.calls) == 1  # 付け終わったものは、やり直さない


def test_failure_does_not_raise_and_is_retried_next_time(tmp_path, monkeypatch):
    continuation.write(tmp_path, PARENT)
    monkeypatch.setattr(subprocess, "run", Gh(fail=True))
    assert continuation.attach_question(tmp_path, 31) is False  # 取り込みは止めない
    assert continuation.read(tmp_path)["attached"]["question"] is False
    gh = Gh()
    monkeypatch.setattr(subprocess, "run", gh)
    assert continuation.attach_question(tmp_path, 31) is True  # 次に動いたときに、やり直す
    assert len(gh.calls) == 1


def test_without_a_parent_or_a_question_url_nothing_is_attempted(tmp_path, monkeypatch):
    gh = Gh()
    monkeypatch.setattr(subprocess, "run", gh)
    assert continuation.attach_question(tmp_path, 31) is True  # 親が無いのは、失敗ではない
    continuation.write(tmp_path, {**PARENT, "question_url": None})
    assert (
        continuation.attach_question(tmp_path, 31) is True
    )  # こたえる用 Issue が分からない親は、サマリー Issue だけ親子にする
    assert gh.calls == []


def test_digest_becomes_a_sub_issue_in_its_own_repo(tmp_path, monkeypatch):
    continuation.write(tmp_path, PARENT)
    gh = Gh()
    monkeypatch.setattr(subprocess, "run", gh)
    assert continuation.attach_digest(tmp_path, "me/books", 12) is True
    assert gh.calls == [["gh", "issue", "edit", "12", "--repo", "me/books", "--parent", PARENT["digest_url"]]]
    assert continuation.read(tmp_path)["attached"]["digest"] is True


def test_detach_removes_the_parent(tmp_path, monkeypatch):
    gh = Gh()
    monkeypatch.setattr(subprocess, "run", gh)
    continuation.detach(31)
    assert gh.calls == [["gh", "issue", "edit", "31", "--remove-parent"]]
    monkeypatch.setattr(subprocess, "run", Gh(fail=True))
    continuation.detach(31)  # 外せなくても、取りやめは止めない


def test_pending_says_which_registration_is_left(tmp_path):
    assert continuation.pending(tmp_path) == []
    continuation.write(tmp_path, {**PARENT, "attached": {"question": True, "digest": False}})
    assert continuation.pending(tmp_path) == ["サマリー Issue"]
    continuation.write(tmp_path, {**PARENT, "attached": {"question": False, "digest": False}})
    assert continuation.pending(tmp_path) == ["こたえる用 Issue", "サマリー Issue"]


def test_lines_in_the_bodies_name_the_parent():
    line = continuation.body_line(PARENT)
    assert line == "- 続きの元: https://github.com/me/books/issues/123（親の題）"
    plan = {"articles": [{"id": "a1", "name": "記事", "title": "記事", "target": True}]}
    assert line in digest.render_body(plan, None, parent=PARENT)
    assert "続きの元" not in digest.render_body(plan, None)


def test_parent_of_an_issue_reads_both_shapes_of_gh():
    assert continuation.parent_url({"parent": {"url": "https://github.com/o/r/issues/3", "number": 3}}) == (
        "https://github.com/o/r/issues/3"
    )
    assert continuation.parent_url({"parent": None}) is None
    assert continuation.parent_url({}) is None


@pytest.mark.parametrize("title", ["a\nb"])
def test_a_title_with_a_newline_stays_on_one_line(title):
    assert "\n" not in continuation.body_line({**PARENT, "title": title})


def _books(tmp_path, monkeypatch, question_in_body=True):
    import web

    output = tmp_path / "output"
    folder = output / "pdf" / "親の資料"
    folder.mkdir(parents=True)
    (folder / "digest.json").write_text(json.dumps({"issue": 123}), encoding="utf-8")
    body = f"- 読み方の確認: {PARENT['question_url']}\n" if question_in_body else "- 読み方の確認: #45\n"
    monkeypatch.setattr(web, "issues_info", lambda: ({}, "https://github.com/me/books"))
    monkeypatch.setattr(
        web,
        "digest_issues",
        lambda: ([{"number": 123, "url": PARENT["digest_url"], "title": "サマリー: 親", "body": body}], False),
    )
    return web, output


def test_resolve_parent_reads_the_question_url_from_the_digest_body(tmp_path, monkeypatch):
    web, output = _books(tmp_path, monkeypatch)
    got = web.resolve_parent("親の資料", output)
    assert got["digest_url"] == PARENT["digest_url"] and got["question_url"] == PARENT["question_url"]
    assert got["name"] == "親の資料"


def test_resolve_parent_without_a_question_url_still_works(tmp_path, monkeypatch):
    web, output = _books(tmp_path, monkeypatch, question_in_body=False)
    assert web.resolve_parent("親の資料", output)["question_url"] is None  # サマリー Issue の段階だけ親子にする


def test_resolve_parent_refuses_unknown_books_and_the_merge_combination(tmp_path, monkeypatch):
    web, output = _books(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="見つかりません"):
        web.resolve_parent("存在しない", output)
    with pytest.raises(ValueError, match="同時には使えません"):
        web.resolve_parent("親の資料", output, links=[{"issue": 1}])
    assert web.resolve_parent(None, output) is None and web.resolve_parent("", output) is None


def test_parent_rides_along_into_the_work_folder_and_the_issue_bodies(tmp_path, monkeypatch):
    import ask_issue
    import start

    web, output = _books(tmp_path, monkeypatch)
    inbox = tmp_path / "inbox"
    parent = web.resolve_parent("親の資料", output)
    web.attach_parent("子", parent, inbox)
    pdf = inbox / "子.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    moved = start.move_to_output(pdf, output)
    assert continuation.read(moved.parent)["digest_url"] == PARENT["digest_url"]
    assert not (inbox / f"子{start.PARENT}").exists()
    plan = {"articles": [{"id": "a1", "name": "記事", "title": "記事", "target": True, "first": 1, "last": 2}]}
    assert continuation.body_line(parent) in ask_issue.render_body(
        plan, "子", purpose="実務に使う", recommend=["a1"], emphasis=[], parent=parent
    )
    web.attach_parent("子", None, inbox)  # 付けないときは、前のものを消す
    assert not (inbox / f"子{start.PARENT}").exists()


def test_family_finds_the_parent_and_the_children_from_github():
    issues = [
        {"url": "u/1", "title": "サマリー: 親"},
        {"url": "u/2", "title": "サマリー: 子A", "parent": {"url": "u/1"}},
        {"url": "u/3", "title": "サマリー: 子B", "parent": {"url": "u/1"}},
        {"url": "u/4", "title": "サマリー: 無関係"},
    ]
    books = {"u/2": {"name": "子A", "title": "子Aの題"}}
    fam = continuation.family(issues, "u/1", books)
    assert [c["url"] for c in fam["children"]] == ["u/2", "u/3"]
    assert fam["children"][0] == {"title": "子Aの題", "url": "u/2", "name": "子A"}  # よむにあるものは name で指す
    assert fam["children"][1] == {"title": "子B", "url": "u/3"}  # 無いものは、GitHub の URL
    assert fam["parent"] is None
    up = continuation.family(issues, "u/2", books)
    assert up["parent"]["title"] == "親" and up["children"] == []

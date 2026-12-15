"""サマリー Issue を別のリポジトリに作る・投稿する（digest・post_references・post_summaries）。gh は呼ばない。"""

from __future__ import annotations

import json
import subprocess

import pytest

import digest
import post_references
import post_summaries
from core import issue_io, repo_guard

URL = "https://github.com/me/books/issues/12"


class FakeGh:
    """subprocess.run の代わり。呼ばれた gh のコマンドを記録し、決まった答えを返す。"""

    def __init__(self, comments: str = ""):
        self.calls: list[list[str]] = []
        self.bodies: list[str] = []
        self.comments = comments

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        if kwargs.get("input"):
            self.bodies.append(kwargs["input"])
        out = ""
        if cmd[:3] == ["gh", "issue", "create"]:
            out = URL + "\n"
        elif cmd[:3] == ["gh", "label", "list"]:
            out = "area/design\narea/llm\n"
        elif cmd[:3] == ["gh", "issue", "view"] and "url" in cmd:
            out = "https://github.com/me/private-repo/issues/5\n"
        elif cmd[:3] == ["gh", "issue", "view"]:
            out = self.comments
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    def commands(self, *head: str) -> list[list[str]]:
        return [c for c in self.calls if c[: len(head)] == list(head)]


def plan_file(tmp_path):
    path = tmp_path / "articles.json"
    path.write_text(json.dumps({"articles": [{"id": "p1-9", "title": "A", "target": True}]}), encoding="utf-8")
    return path


def test_digest_repo_comes_from_env(monkeypatch):
    assert repo_guard.digest_repo() is None
    monkeypatch.setenv(repo_guard.ENV_DIGEST, " me/books ")
    assert repo_guard.digest_repo() == "me/books"
    monkeypatch.setenv(repo_guard.ENV_DIGEST, "books")
    with pytest.raises(ValueError, match="owner/name"):
        repo_guard.digest_repo()  # 形が違うものを、黙って捨てない（別の場所に書いてしまうため）


def test_require_private_checks_the_given_repo(monkeypatch):
    monkeypatch.setattr(repo_guard, "repo_info", lambda repo=None: (repo or "me/x", "PUBLIC"))
    with pytest.raises(repo_guard.PublicRepoError, match="me/books"):
        repo_guard.require_private(repo="me/books")


def test_parse_issue_url():
    assert digest.parse_issue_url("https://github.com/me/books/issues/12\n") == ("me/books", 12)
    with pytest.raises(ValueError):
        digest.parse_issue_url("created")


def test_link_comment_is_marked_as_claude():
    body = digest.render_link_comment(URL)
    assert issue_io.who(body) == "claude" and URL in body and digest.LINK_MARKER in body


def test_digest_body_links_the_question_issue_by_url():
    plan = {"articles": []}
    assert "https://github.com/me/private-repo/issues/5" in digest.render_body(
        plan, None, 5, "https://github.com/me/private-repo/issues/5"
    )
    assert "#5" in digest.render_body(plan, None, 5)


def test_ensure_creates_in_digest_repo_and_comments_on_question_issue(tmp_path, monkeypatch):
    monkeypatch.setenv(repo_guard.ENV_DIGEST, "me/books")
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    made = digest.ensure(plan_file(tmp_path), "本", question_issue=5)
    assert made == digest.Digest(12, "me/books", True)
    create = gh.commands("gh", "issue", "create")[0]
    assert create[create.index("--repo") + 1] == "me/books"
    assert json.loads((tmp_path / "digest.json").read_text(encoding="utf-8")) == {"issue": 12, "repo": "me/books"}
    # 読み方の Issue（#5）に、サマリー Issue の URL をコメントした（--repo なし＝読み方の Issue のあるリポジトリ）
    comment = gh.commands("gh", "issue", "comment")[0]
    assert comment[3] == "5" and "--repo" not in comment
    assert URL in gh.bodies[-1] and gh.bodies[-1].startswith("<!-- claude -->")


def test_ensure_adds_labels_to_the_new_issue(tmp_path, monkeypatch):
    monkeypatch.setenv(repo_guard.ENV_DIGEST, "me/books")
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    made = digest.ensure(plan_file(tmp_path), "本", question_issue=5, labels=["area/design"])
    assert made.missing_labels == ()
    edit = gh.commands("gh", "issue", "edit")[0]
    assert edit[3] == "12" and edit[edit.index("--repo") + 1] == "me/books"
    assert edit[edit.index("--add-label") + 1] == "area/design"


def test_ensure_does_not_add_labels_the_repo_lacks(tmp_path, monkeypatch):
    monkeypatch.setenv(repo_guard.ENV_DIGEST, "me/books")
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    made = digest.ensure(plan_file(tmp_path), "本", question_issue=5, labels=["area/llm", "area/nothing"])
    assert made.missing_labels == ("area/nothing",)
    assert gh.commands("gh", "issue", "edit")[0][-1] == "area/llm"


def test_ensure_labels_an_existing_issue_too(tmp_path, monkeypatch):
    (tmp_path / "digest.json").write_text(json.dumps({"issue": 12, "repo": "me/books"}), encoding="utf-8")
    gh = FakeGh(comments=f"{digest.LINK_MARKER}\n")
    monkeypatch.setattr(subprocess, "run", gh)
    digest.ensure(plan_file(tmp_path), "本", question_issue=5, labels=["area/design"])
    assert gh.commands("gh", "issue", "edit")


def test_ensure_does_not_create_twice_or_comment_twice(tmp_path, monkeypatch):
    (tmp_path / "digest.json").write_text(json.dumps({"issue": 12, "repo": "me/books"}), encoding="utf-8")
    gh = FakeGh(comments=f"{digest.LINK_MARKER}\n")  # URL のコメントは、すでにある
    monkeypatch.setattr(subprocess, "run", gh)
    made = digest.ensure(plan_file(tmp_path), "本", question_issue=5)
    assert made == digest.Digest(12, "me/books", True)
    assert not gh.commands("gh", "issue", "create") and not gh.commands("gh", "issue", "comment")


def test_ensure_retries_the_link_comment_when_it_failed_before(tmp_path, monkeypatch):
    (tmp_path / "digest.json").write_text(json.dumps({"issue": 12, "repo": "me/books"}), encoding="utf-8")
    gh = FakeGh(comments="")
    monkeypatch.setattr(subprocess, "run", gh)
    digest.ensure(plan_file(tmp_path), "本", question_issue=5)
    assert len(gh.commands("gh", "issue", "comment")) == 1


def test_ensure_reports_when_the_link_comment_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(repo_guard.ENV_DIGEST, "me/books")
    gh = FakeGh()

    def run(cmd, **kwargs):
        if cmd[:3] == ["gh", "issue", "comment"]:
            raise subprocess.CalledProcessError(1, cmd)
        return gh(cmd, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    made = digest.ensure(plan_file(tmp_path), "本", question_issue=5)
    assert (
        made.number == 12 and made.link_posted is False
    )  # サマリー Issue は作れている。pipeline が「人が見ること」に出す
    assert "URL を書けません" in capsys.readouterr().err


def test_ensure_without_digest_repo_creates_next_to_the_question_issue(tmp_path, monkeypatch):
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    digest.ensure(plan_file(tmp_path), "本", question_issue=None)
    assert "--repo" not in gh.commands("gh", "issue", "create")[0]


def test_ensure_refuses_a_public_digest_repo(tmp_path, monkeypatch):
    monkeypatch.setenv(repo_guard.ENV_DIGEST, "me/books")
    monkeypatch.setattr(repo_guard, "repo_info", lambda repo=None: (repo or "me/x", "PUBLIC"))
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    with pytest.raises(repo_guard.PublicRepoError):
        digest.ensure(plan_file(tmp_path), "本", question_issue=5)
    assert not gh.commands("gh", "issue", "create")


def test_posting_goes_to_the_given_repo(tmp_path, monkeypatch):
    refs = tmp_path / "p1-9.json"
    refs.write_text(
        json.dumps({"title": "A", "references": [{"title": "t", "url": "https://e.com", "status": "ok"}]}),
        encoding="utf-8",
    )
    summary = tmp_path / "p1-9s.json"
    summary.write_text(json.dumps({"gist": "一言。", "summary": "要約です。"}), encoding="utf-8")
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    assert post_references.main(["--refs", str(refs), "--issue", "12", "--sync", "--repo", "me/books"]) == 0
    assert post_summaries.main(["--summary", str(summary), "--issue", "12", "--sync", "--repo", "me/books"]) == 0
    assert gh.commands("gh", "api")[0][2] == "repos/me/books/issues/12/comments"
    for c in gh.commands("gh", "issue", "comment"):
        assert c[c.index("--repo") + 1] == "me/books"


def test_posting_without_repo_lets_gh_decide(tmp_path, monkeypatch):
    refs = tmp_path / "p1-9.json"
    refs.write_text(
        json.dumps({"title": "A", "references": [{"title": "t", "url": "https://e.com", "status": "ok"}]}),
        encoding="utf-8",
    )
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    assert post_references.main(["--refs", str(refs), "--issue", "5", "--sync"]) == 0
    assert gh.commands("gh", "api")[0][2] == "repos/{owner}/{repo}/issues/5/comments"
    assert "--repo" not in gh.commands("gh", "issue", "comment")[0]


def test_title_is_cleaned_and_saved_only_when_changed(tmp_path):
    book = tmp_path / "my-book"
    book.mkdir()
    assert digest.saved_title(book) is None
    assert digest.save_title(book, "  新しい\n 題  ") == "新しい 題"
    assert digest.saved_title(book) == "新しい 題"
    digest.save_title(book, "my-book")  # もとのフォルダ名に戻したら、ファイルは要らない
    assert digest.saved_title(book) is None and not (book / digest.TITLE_FILE).exists()
    with pytest.raises(ValueError, match="空"):
        digest.clean_title(" \n ")
    with pytest.raises(ValueError, match="100文字"):
        digest.clean_title("あ" * 101)


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        (None, "pdf"),
        ({"url": "https://example.com"}, "url"),
        ({"url": "https://example.com", "kind": "video"}, "video"),
        ({"kind": "text", "chars": 10}, "text"),
        ({"kind": "text", "from": "file", "filename": "a.md", "chars": 10}, "text"),
    ],
)
def test_body_kind_reads_back_the_source_of_render_body(source, kind):
    plan = {"articles": []}
    assert digest.body_kind(digest.render_body(plan, source)) == kind


def test_body_has_keywords_before_targets_and_no_boilerplate():
    plan = {"articles": [{"id": "p1-9", "title": "A", "target": True}]}
    source = {"url": "https://e.com", "fetched": "2026-01-01"}
    body = digest.render_body(plan, source, 5, keywords=["別表4", "留保"])
    assert body.startswith("- 出どころ: https://e.com\n")
    assert "## キーワード\n\n- 別表4\n- 留保\n\n## 対象" in body
    for gone in ("取得日時", "章ごとのコメントにまとめます", "手で直さないでください"):
        assert gone not in body
    assert digest.with_keywords(body, ["別表4", "留保"]) == body  # 何度合わせても増えない
    assert "- 留保" not in digest.with_keywords(body, ["a", "b"])


def test_keywords_must_be_two_or_three(tmp_path):
    assert digest.saved_keywords(tmp_path) == []
    path = tmp_path / digest.KEYWORDS_FILE
    path.write_text(json.dumps({"keywords": ["a"]}), encoding="utf-8")
    with pytest.raises(ValueError):
        digest.saved_keywords(tmp_path)
    path.write_text(json.dumps({"keywords": ["a", "b"]}), encoding="utf-8")
    assert digest.saved_keywords(tmp_path) == ["a", "b"]


def test_essentials_sit_between_keywords_and_targets():
    plan = {"articles": [{"id": "p1-9", "title": "A", "target": True}]}
    body = digest.render_body(plan, None, keywords=["a", "b"], essentials=["まず留保"])
    assert "## キーワード\n\n- a\n- b\n\n## これだけは\n\n- まず留保\n\n## 対象" in body
    assert digest.with_keywords(body, ["a", "b"], ["まず留保"]) == body  # 何度合わせても増えない
    assert "まず留保" not in digest.with_keywords(body, ["a", "b"], ["別の話"])


def test_essentials_must_be_one_to_three(tmp_path):
    path = tmp_path / digest.KEYWORDS_FILE
    path.write_text(json.dumps({"keywords": ["a", "b"]}), encoding="utf-8")
    assert digest.saved_essentials(tmp_path) == []
    for bad in ([], ["1", "2", "3", "4"], [" "]):
        path.write_text(json.dumps({"keywords": ["a", "b"], "essentials": bad}), encoding="utf-8")
        with pytest.raises(ValueError):
            digest.saved_essentials(tmp_path)


def test_the_note_of_the_answer_comes_first_and_is_quoted(tmp_path, monkeypatch):
    """回答の補足は、成果と見比べられるように、サマリー Issue の先頭に書いたまま載せる。"""
    monkeypatch.setenv(repo_guard.ENV_DIGEST, "me/books")
    (tmp_path / "reading.json").write_text(json.dumps({"note": "仕訳例を\r\n## 対象\n\n表で"}), encoding="utf-8")
    plan = plan_file(tmp_path)
    (tmp_path / "source.json").write_text(json.dumps({"url": "https://example.com/a"}), encoding="utf-8")
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    digest.ensure(plan, "本", question_issue=None)
    body = gh.bodies[-1]
    assert body.startswith(f"{digest.NOTE_HEAD}\n\n> 仕訳例を\n> ## 対象\n> \n> 表で\n\n- 出どころ: https://")
    assert digest.body_kind(body) == "url"  # 補足の中身に、出どころの読み取りが引きずられない


def test_without_a_note_the_body_starts_as_before(tmp_path, monkeypatch):
    (tmp_path / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    digest.ensure(plan_file(tmp_path), "本", question_issue=None)
    assert digest.NOTE_HEAD not in gh.bodies[-1]


def test_the_note_is_replaced_not_piled_up_when_keywords_are_updated():
    old = digest.with_note("- 出どころ: https://example.com\n\n## 対象\n\n- A\n", "前の補足")
    new = digest.with_note(digest.with_keywords(digest.without_note(old), ["a", "b"]), "新しい補足")
    assert new.count(digest.NOTE_HEAD) == 1 and "前の補足" not in new and "> 新しい補足" in new
    assert new.index("新しい補足") < new.index(digest.KEYWORDS_HEAD) < new.index("## 対象")

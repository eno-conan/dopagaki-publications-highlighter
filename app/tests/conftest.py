import subprocess
from pathlib import Path

import pytest

from core import repo_guard

OUTSIDE = ("gh", "claude")  # テストから起動してはいけないコマンド（認証と外の状態で、結果が変わる）


@pytest.fixture(autouse=True)
def _no_outside_commands(monkeypatch):
    """差し替えずに gh や claude を起動したテストは、認証のある PC でも落とす（CI だけで落ちるのを防ぐ）。
    呼んだ側が例外を握りつぶしても、後片づけで落とす。"""
    called = []

    class Guarded(subprocess.Popen):
        def __init__(self, args, *a, **k):
            first = args.split()[0] if isinstance(args, str) else args[0]
            if Path(first).stem.lower() in OUTSIDE:
                called.append(args)
                raise AssertionError(f"テストから外のコマンドを起動した（monkeypatch で差し替える）: {args}")
            super().__init__(args, *a, **k)

    monkeypatch.setattr(subprocess, "Popen", Guarded)
    yield
    assert not called, f"テストから外のコマンドを起動した（monkeypatch で差し替える）: {called}"


@pytest.fixture(autouse=True)
def _repo_is_private(monkeypatch):
    """テストでは、書き込み先を非公開として扱う（gh を呼ばない）。ガード自体のテストは test_repo_guard.py"""
    monkeypatch.delenv(repo_guard.ENV_ALLOW, raising=False)
    monkeypatch.delenv(repo_guard.ENV_DIGEST, raising=False)  # この PC の設定が、テストに入り込まないように
    monkeypatch.setattr(repo_guard, "repo_info", lambda repo=None: (repo or "me/private-repo", "PRIVATE"))


@pytest.fixture(autouse=True)
def _no_digest_list(monkeypatch):
    """サマリー Issue の一覧は、空を取れた扱いにする（gh を呼ばない）。一覧を使うテストは、差し替え直す。"""
    import web

    monkeypatch.setattr(web, "_digest_cache", (float("inf"), [], False))


@pytest.fixture(autouse=True)
def _no_live_clients():
    """画面（ブラウザのテスト）が開いた即時通知の接続が、ほかのテストに残らないように、前後で空にする。"""
    from core import live

    live._clients.clear()
    yield
    live._clients.clear()


@pytest.fixture(autouse=True)
def _no_real_sessions(monkeypatch, tmp_path_factory):
    """このパソコンの Claude Code の会話を、テストで読まない（検索の対象は、各テストが用意する）。"""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path_factory.mktemp("claude")))

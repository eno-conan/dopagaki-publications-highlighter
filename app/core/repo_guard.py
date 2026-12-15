"""Issue への書き込み先が公開リポジトリのとき、止める（誤って公開しないためのガードレール）。

質問の Issue やコメントには、章の見出し・参考リンクなど、読んだ本の内容がわかる文字が載る。
`gh` は git の `origin` のリポジトリに書き込むので、公開リポジトリで動かすと、誰でも読める場所に載ってしまう。
そこで、書き込む前に `origin` の公開状態を調べ、PUBLIC なら、エラーにする。
意図して公開リポジトリに書くときは、`--allow-public`（または環境変数 BOOK_MARKER_ALLOW_PUBLIC=1）で外せる。
"""

from __future__ import annotations

import json
import os
import re
import subprocess

ENV_ALLOW = "BOOK_MARKER_ALLOW_PUBLIC"
ENV_DIGEST = "DOPAGAKI_DIGEST_REPO"  # サマリー Issue を作る先（owner/name）。無ければ、質問の Issue と同じ場所
# GitHub の規則: 所有者は英数字とハイフン、リポジトリ名は英数字・ハイフン・アンダースコア・ドット（`.` と `..` は不可）
REPO_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/(?!\.{1,2}$)[A-Za-z0-9_.-]+")
ENV_REMOTE = "DOPAGAKI_REMOTE"  # 1 のとき、Cloud Run 上で動いている（.git が無い）。調べられないときは、通さずに止める


def is_remote() -> bool:
    return os.environ.get(ENV_REMOTE) == "1"


class PublicRepoError(ValueError):
    """書き込み先が公開リポジトリ（呼び出し側の `except ValueError` で、エラー表示になる）"""


def repo_arg() -> list[str]:
    """`gh repo view` は引数が無いと git を探して失敗する。GH_REPO があれば、引数で渡す（コンテナには .git が無い）。"""
    repo = os.environ.get("GH_REPO")
    return [repo] if repo else []


def digest_repo() -> str | None:
    """サマリー Issue を作る先のリポジトリ（`owner/name`）。環境変数 DOPAGAKI_DIGEST_REPO。無ければ None。

    形が違うもの（`owner/name` でない）は、黙って捨てずにエラーにする（別の場所に書いてしまわないため）。
    """
    value = os.environ.get(ENV_DIGEST, "").strip()
    if not value:
        return None
    if not REPO_PATTERN.fullmatch(value):
        raise ValueError(f"{ENV_DIGEST} は owner/name の形で指定してください（いまの値: {value}）")
    return value


def repo_info(repo: str | None = None) -> tuple[str, str] | None:
    """(`owner/name`, 公開状態 PUBLIC / PRIVATE / INTERNAL)。調べられなければ None（gh が無い・未ログインなど）

    repo を渡すと、そのリポジトリを調べる（既定は、git の origin、またはコンテナの GH_REPO）。
    """
    try:
        out = subprocess.run(
            ["gh", "repo", "view", *([repo] if repo else repo_arg()), "--json", "nameWithOwner,visibility"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=30,
        ).stdout
        data = json.loads(out)
        return data["nameWithOwner"], str(data["visibility"]).upper()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def require_private(allow_public: bool = False, repo: str | None = None) -> None:
    """書き込み先が公開リポジトリなら PublicRepoError。調べられないときは止めない（gh が失敗して、そちらで分かる）

    repo: 書き込み先を、`owner/name` で明示するとき（サマリー Issue の置き場所）。既定は、origin（リモートは GH_REPO）。
    """
    if allow_public:
        os.environ[ENV_ALLOW] = "1"  # 呼び出し先（子プロセスを含む）にも引き継ぐ
    if os.environ.get(ENV_ALLOW) == "1":
        return
    if repo is None and is_remote() and not os.environ.get("GH_REPO"):
        # コンテナには .git が無く、gh は書き込み先を決められない。環境変数で明示させる
        raise PublicRepoError("リモートでは、書き込み先のリポジトリを GH_REPO（owner/name）で指定してください")
    info = repo_info(repo) if repo else repo_info()
    if info is None and is_remote():
        raise PublicRepoError("書き込み先の公開状態を調べられませんでした（リモートでは、調べられないときは止めます）")
    if info is None or info[1] != "PUBLIC":
        return
    raise PublicRepoError(
        f"Issue の書き込み先 {info[0]} は公開（PUBLIC）リポジトリです。"
        "章の見出しや参考リンクが、誰でも読める場所に載ってしまうため、止めました。"
        "自分用の private リポジトリを git の origin にして実行してください。"
        f"意図して公開リポジトリに書くときだけ、--allow-public（または環境変数 {ENV_ALLOW}=1）を付けます"
    )

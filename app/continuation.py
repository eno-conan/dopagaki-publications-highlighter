"""続きの資料（#225）: 取り込む資料を、よみものの「続き」としてつなぐ（GitHub のサブ Issue）。

親は、`parent.json` で運ぶ（「まとめる」の `link.json` とは別）。取り込みの入口（inbox）では `<名前>.parent.json`、
作業フォルダでは `parent.json`。形は次のとおり。

    {"name": "<親の資料名>", "title": "<親の題>", "digest_url": "<親のサマリー Issue>",
     "question_url": "<親のこたえる用 Issue。分からなければ null>", "attached": {"question": bool, "digest": bool}}

登録（`gh issue edit --parent`）に失敗しても、取り込み・回答・仕上げは止めない。`attached` に結果を残し、
次に動いたときにやり直す。よむの親子は GitHub を正とする（`parent.json` は運ぶためだけに使う）。
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
from pathlib import Path

import post_references
from core import issue_io

FILE = "parent.json"
QUESTION = "こたえる用 Issue"
DIGEST = "サマリー Issue"


def read(plan_dir: Path) -> dict | None:
    """作業フォルダの parent.json。無い・壊れている・親のサマリー Issue が分からないときは None。"""
    try:
        data = json.loads((plan_dir / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("digest_url"), str) or not data["digest_url"]:
        return None
    return data


def write(plan_dir: Path, data: dict) -> None:
    (plan_dir / FILE).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _edit(args: list[str]) -> bool:
    try:
        subprocess.run(
            ["gh", "issue", "edit", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as e:
        print(f"警告: 続きの資料の親子を登録できません（あとでやり直します）: {e}", file=sys.stderr)
        return False
    return True


def _attach(plan_dir: Path, key: str, issue_args: list[str], parent_url: str | None) -> bool:
    data = read(plan_dir)
    if not data or not parent_url:
        return True  # 親が無い・親の Issue が分からないのは、失敗ではない
    attached = data.get("attached") if isinstance(data.get("attached"), dict) else {}
    if attached.get(key) is True:
        return True
    ok = _edit([*issue_args, "--parent", parent_url])
    write(plan_dir, {**data, "attached": {**attached, key: ok}})
    return ok


def attach_question(plan_dir: Path, number: int) -> bool:
    """こたえる用 Issue を、親のこたえる用 Issue のサブ Issue にする。付けられた（付ける必要が無い）なら True。"""
    data = read(plan_dir) or {}
    return _attach(plan_dir, "question", [str(number)], data.get("question_url"))


def attach_digest(plan_dir: Path, repo: str | None, number: int) -> bool:
    """サマリー Issue を、親のサマリー Issue のサブ Issue にする。"""
    data = read(plan_dir) or {}
    return _attach(plan_dir, "digest", [str(number), *post_references.repo_flag(repo)], data.get("digest_url"))


def detach(number: int) -> None:
    """取りやめた取り込みの、こたえる用 Issue の親子を外す（親の子の一覧に残さない）。外せなくても止めない。"""
    with contextlib.suppress(Exception):
        _edit([str(number), "--remove-parent"])


def pending(plan_dir: Path) -> list[str]:
    """まだ登録できていない Issue（人に知らせる）。親が無い・こたえる用 Issue が分からない親は、そこを数えない。"""
    data = read(plan_dir)
    if not data:
        return []
    attached = data.get("attached") if isinstance(data.get("attached"), dict) else {}
    left = []
    if data.get("question_url") and attached.get("question") is not True and "question" in attached:
        left.append(QUESTION)
    if attached.get("digest") is not True and "digest" in attached:
        left.append(DIGEST)
    return left


def body_line(parent: dict) -> str:
    """Issue の本文に書く1行（「つなぎ先」とは別の行）。"""
    title = str(parent.get("title", "")).replace("\n", " ")
    return f"- 続きの元: {parent['digest_url']}（{title}）"


def parent_url(issue: dict) -> str | None:
    """`gh issue list --json parent` の1件から、親の URL。無ければ None。"""
    p = issue.get("parent")
    if isinstance(p, dict) and isinstance(p.get("url"), str) and p["url"]:
        return p["url"]
    return None


def family(issues: list[dict], url: str, book_of: dict[str, dict]) -> dict:
    """サマリー Issue（url）の親と続き。issues は、サマリー Issue の一覧（`parent` 付き）、book_of は URL → よむの資料。

    親子は GitHub が正。よむに資料がある相手は name（詳細ページへ）、無い相手は url（GitHub へ）で指す。
    """
    by_url = {i.get("url"): i for i in issues}

    def ref(u: str) -> dict:
        book = book_of.get(u) or {}
        issue = by_url.get(u) or {}
        title = book.get("title") or issue_io.digest_name(str(issue.get("title", ""))) or u
        return {"title": title, "url": u, **({"name": book["name"]} if book.get("name") else {})}

    up = parent_url(by_url.get(url) or {})
    kids = [i["url"] for i in issues if parent_url(i) == url]
    return {"parent": ref(up) if up else None, "children": [ref(u) for u in kids]}

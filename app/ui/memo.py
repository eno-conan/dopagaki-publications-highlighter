"""画面の「メモ」の読み書き。置き場所は、ラベル `memo` の Issue のコメント（スマホと同じ。#203）。

画面は `ui/memo_page.py`、URL の下見は `memo_triage.py`（GitHub Actions）。外すときは、docs/workflow.md の「メモ帳」。

- 「済み」は、コメントを消さずに折りたたむ（minimize。戻せる）
- `<!-- claude -->` で始まるコメントは下見の返信で、メモの下に添える
"""

from __future__ import annotations

import json

from core import issue_io, repo_guard
from ui import page_fetch

LABEL = "memo"
TITLE = "メモ帳"
MARK = "<!-- claude -->"
MAX_TEXT = 4000

gh = issue_io._gh  # テストと画面の確認（ui_tour.py）では、偽物に差し替える


def _number() -> int | None:
    found = json.loads(gh(["issue", "list", "--label", LABEL, "--state", "open", "--limit", "1", "--json", "number"]))
    return found[0]["number"] if found else None


def _create() -> int:
    repo_guard.require_private()
    gh(["label", "create", LABEL, "--force", "--color", "fbca04", "--description", "メモ帳"])
    out = gh(["issue", "create", "--title", TITLE, "--label", LABEL, "--body-file", "-"], "メモを書き足す場所です。")
    return int(out.strip().rsplit("/", 1)[1])


def _comments(number: int | None) -> list[dict]:
    if number is None:
        return []
    return json.loads(gh(["issue", "view", str(number), "--json", "comments"]))["comments"]


def _urls(text: str) -> list[str]:
    """下見（memo_triage.py）と同じ数え方。"""
    return page_fetch.find_urls([{"role": "user", "text": text}])


def _sections(reply: str) -> dict[str, str]:
    """下見の返信を、URL ごとの本文にする（チェック欄と太字の記号は、画面には出さない）。"""
    found = {}
    for part in reply.split("\n### ")[1:]:
        url, _, body = part.partition("\n")
        lines = body.replace("**", "").replace("​", "").splitlines()
        found[url.strip()] = "\n".join(x for x in lines if not x.startswith("- [")).strip()
    return found


def _pairs(comments: list[dict]) -> list[tuple[dict, list[tuple[dict, str]]]]:
    """(メモ, [(返信, そのメモの URL の本文)])。返信は、その URL を書いた直前のメモに付ける。"""
    memos: list[tuple[dict, list]] = []
    for c in comments:
        if not c["body"].startswith(MARK):
            memos.append((c, []))
            continue
        sections = _sections(c["body"])
        for url, text in sections.items():
            for memo, replies in reversed(memos):
                if url in _urls(memo["body"]):
                    replies.append((c, text))
                    break
    return memos


def listing() -> dict:
    memos = []
    for c, replies in reversed(_pairs(_comments(_number()))):
        reply = "\n\n".join(text for _, text in replies)
        memos.append(
            {
                "id": c["id"],
                "text": c["body"],
                "created": c["createdAt"],
                "done": bool(c["isMinimized"]),
                "reply": reply,
                "waiting": not reply and bool(_urls(c["body"])),
            }
        )
    return {"ok": True, "memos": memos}


def add(text: object) -> dict:
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        raise ValueError("メモが空です。何か書いてから、押してください")
    if len(text) > MAX_TEXT:
        raise ValueError(f"長すぎます（{MAX_TEXT}字まで）。分けて残してください")
    if text.startswith(MARK):
        raise ValueError(f"「{MARK}」で始まるメモは、残せません")
    number = _number() or _create()
    repo_guard.require_private()
    gh(["issue", "comment", str(number), "--body-file", "-"], text)
    return {"ok": True}


def set_done(comment_id: object, done: object) -> dict:
    """メモ（と、その下見の返信）を、折りたたむ・戻す。メモ帳に無い ID は断る。"""
    for c, replies in _pairs(_comments(_number())):
        if c["id"] != comment_id:
            continue
        name = "minimizeComment" if done else "unminimizeComment"
        extra = ",classifier:RESOLVED" if done else ""
        query = f"mutation($id:ID!){{{name}(input:{{subjectId:$id{extra}}}){{clientMutationId}}}}"
        for target in {c["id"], *(r["id"] for r, _ in replies)}:
            gh(["api", "graphql", "-f", f"query={query}", "-f", f"id={target}"])
        return {"ok": True}
    raise ValueError("このメモは、見つかりません。「更新」を押して、確かめてください")


# web.py が呼ぶ入口。自分のパスでなければ None
def get(path: str) -> dict | None:
    return listing() if path == "/api/memos" else None


def post(path: str, read_body) -> dict | None:
    if path == "/api/memos":
        return add(read_body().get("text"))
    if path == "/api/memo-done":
        data = read_body()
        return set_done(data.get("id"), data.get("done"))
    return None

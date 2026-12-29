"""サマリー Issue（読み方の Issue とは別の、成果をまとめて読む Issue）を、作る・探す。

    uv run python digest.py --plan ../output/pdf/<名前>/articles.json --title "<書名>" # 本文を表示するだけ
    uv run python digest.py --plan ../output/pdf/<名前>/articles.json --title "<書名>" --ensure # 無ければ作る

読み方の「仕上がり」で「サマリーIssueのみ」「両方」を選んだとき、`pipeline.py` が使う。
章ごとの要約・参考文献は、この Issue のコメントに載せる（読み方の Issue は、質問と作業の進行用）。
作る先は、環境変数 DOPAGAKI_DIGEST_REPO（`owner/name`）のリポジトリ。無ければ、読み方の Issue と同じリポジトリ。
作ったら、読み方の Issue に、サマリー Issue の URL をコメントする（読み方の Issue から、成果へ行けるように）。
番号とリポジトリは `digest.json` に残す（同じ本・号で何度動かしても、Issue を増やさない）。
番号を残す前に落ちたときは、本文の「読み方の確認」の行で、作り終えた Issue を探して使う。
Web ページ由来なら、出どころ（URL）を先頭に書く。
「対象」の前には、その資料のキーワード（`keywords.json` の2〜3個）と、
「これだけは」（同じファイルの `essentials`。1〜3個）を載せる。
回答のときに人が書いた補足（`reading.json` の `note`）は、成果と見比べられるように、本文の先頭に引用して載せる。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import continuation
import figure_index
import post_references
from core import issue_io, repo_guard

LINK_MARKER = "<!-- digest-link -->"  # 読み方の Issue に書く、サマリー Issue の URL のコメントの目印


class Digest(NamedTuple):
    number: int
    repo: str | None  # サマリー Issue のリポジトリ（owner/name）。古い digest.json は、読み方の Issue と同じ（None）
    link_posted: bool = True  # 読み方の Issue に、URL をコメントできたか
    missing_labels: tuple[str, ...] = ()  # リポジトリに無くて、付けられなかったラベル


def _saved(plan_dir: Path) -> dict:
    path = plan_dir / "digest.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


TITLE_FILE = "title.json"  # 回答のときに人が付けた、サマリー Issue の題（無ければ、フォルダ名）
MAX_TITLE = 100


def clean_title(title: str) -> str:
    """題を整える（改行・連続した空白は1つの空白にする）。空・長すぎるときは ValueError。"""
    title = " ".join(title.split())
    if not title:
        raise ValueError("タイトルが空です")
    if len(title) > MAX_TITLE:
        raise ValueError(f"タイトルは{MAX_TITLE}文字までです（{len(title)}文字ありました）")
    return title


def saved_title(plan_dir: Path) -> str | None:
    path = plan_dir / TITLE_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return clean_title(str(data.get("title", ""))) if isinstance(data, dict) else None
    except (ValueError, OSError):
        return None


def save_title(plan_dir: Path, title: str) -> str:
    """回答のときに付けた題を残す（フォルダ名と同じなら、ファイルを作らず、あれば消す）。整えた題を返す。"""
    title = clean_title(title)
    path = plan_dir / TITLE_FILE
    if title == plan_dir.name:
        path.unlink(missing_ok=True)
    else:
        path.write_text(json.dumps({"title": title}, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return title


KEYWORDS_FILE = "keywords.json"  # {"keywords": ["…", "…"], "essentials": ["…"]}
KEYWORDS_HEAD = "## キーワード"
ESSENTIALS_HEAD = "## これだけは"  # これだけでも分かってほしいこと（要約の要約）


def _saved_words(plan_dir: Path, key: str, low: int, *, required: bool) -> list[str]:
    path = plan_dir / KEYWORDS_FILE
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    words = data.get(key) if isinstance(data, dict) else None
    if words is None and not required:
        return []
    if (
        not isinstance(words, list)
        or not all(isinstance(w, str) and w.strip() for w in words)
        or not low <= len(words) <= 3
    ):
        raise ValueError(f'{KEYWORDS_FILE} の "{key}" は、{low}〜3個の文字列の一覧にしてください')
    return [" ".join(w.split()) for w in words]


def saved_keywords(plan_dir: Path) -> list[str]:
    """キーワード（2〜3個）。ファイルが無ければ空。形や数が違えば ValueError。"""
    return _saved_words(plan_dir, "keywords", 2, required=True)


def saved_essentials(plan_dir: Path) -> list[str]:
    """「これだけは」（1〜3個）。ファイルか項目が無ければ空。形や数が違えば ValueError。"""
    return _saved_words(plan_dir, "essentials", 1, required=False)


def with_keywords(body: str, keywords: list[str], essentials: list[str] | None = None) -> str:
    """本文の「対象」の前に、キーワードと「これだけは」の節を置く（すでにあれば置き換える）。ほかは変えない。"""
    head, found, tail = body.replace("\r\n", "\n").partition("## 対象")
    head = head.partition(KEYWORDS_HEAD)[0].rstrip()
    section = "\n\n".join(
        "\n".join([title, "", *[f"- {w}" for w in words]])
        for title, words in ((KEYWORDS_HEAD, keywords), (ESSENTIALS_HEAD, essentials))
        if words
    )
    return "\n\n".join(x for x in (head, section, found + tail) if x).rstrip() + "\n"


NOTE_HEAD = "**回答のときの補足（自分が書いたもの）**"  # 見出し（##）にしない: 下の出どころが、補足の中に見える


def saved_note(plan_dir: Path) -> str:
    """回答のときの補足（reading.json の note）。無ければ空。"""
    try:
        data = json.loads((plan_dir / "reading.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    note = data.get("note") if isinstance(data, dict) else None
    return note.replace("\r\n", "\n").strip() if isinstance(note, str) else ""


def with_note(body: str, note: str) -> str:
    """補足の無い本文の先頭に、補足を引用して置く（補足の中の記号が、本文の見出しにならないように）。"""
    if not note:
        return body
    quoted = "\n".join(f"> {line}" for line in note.split("\n"))
    return f"{NOTE_HEAD}\n\n{quoted}\n\n{body}"


def without_note(body: str) -> str:
    """本文から、先頭の補足を外す。"""
    body = body.replace("\r\n", "\n")
    if not body.startswith(NOTE_HEAD):
        return body
    lines = body[len(NOTE_HEAD) :].split("\n")
    while lines and (not lines[0] or lines[0].startswith(">")):
        lines.pop(0)
    return "\n".join(lines)


def update_body(repo: str | None, number: int, keywords: list[str], essentials: list[str], note: str) -> None:
    """すでにあるサマリー Issue の本文の、補足・キーワード・「これだけは」を合わせる（違うときだけ書き換える）。"""
    if not keywords and not note:
        return
    where = post_references.repo_flag(repo)
    body = subprocess.run(
        ["gh", "issue", "view", str(number), *where, "--json", "body", "-q", ".body"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    ).stdout
    new = without_note(body)
    if keywords:
        new = with_keywords(new, keywords, essentials)
    new = with_note(new, note)
    if new.strip() == body.replace("\r\n", "\n").strip():
        return
    subprocess.run(
        ["gh", "issue", "edit", str(number), *where, "--body-file", "-"],
        input=new,
        text=True,
        encoding="utf-8",
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=30,
    )


def saved_issue(plan_dir: Path) -> int | None:
    n = _saved(plan_dir).get("issue")
    return n if isinstance(n, int) else None


def saved_repo(plan_dir: Path) -> str | None:
    repo = _saved(plan_dir).get("repo")
    return repo if isinstance(repo, str) and repo_guard.REPO_PATTERN.fullmatch(repo) else None


def issue_url(repo: str, number: int) -> str:
    return f"https://github.com/{repo}/issues/{number}"


def parse_issue_url(url: str) -> tuple[str, int]:
    """`gh issue create` が表示する URL（https://github.com/owner/name/issues/N）から、(owner/name, N)。"""
    parts = url.strip().rstrip("/").split("/")
    if len(parts) < 5 or parts[-2] != "issues" or not parts[-1].isdigit():
        raise ValueError(f"Issue の URL を読み取れませんでした: {url!r}")
    return f"{parts[-4]}/{parts[-3]}", int(parts[-1])


def question_issue_url(question_issue: int) -> str | None:
    """読み方の Issue の URL。調べられなければ None。"""
    try:
        out = subprocess.run(
            ["gh", "issue", "view", str(question_issue), "--json", "url", "-q", ".url"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def repo_labels(repo: str | None) -> set[str]:
    """リポジトリにあるラベルの名前。調べられなければ OSError / CalledProcessError。"""
    out = subprocess.run(
        [
            *("gh", "label", "list", *post_references.repo_flag(repo)),
            *("--limit", "200", "--json", "name", "-q", ".[].name"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    return {line.strip() for line in out.stdout.splitlines() if line.strip()}


def apply_labels(repo: str | None, number: int, labels: list[str]) -> list[str]:
    """サマリー Issue にラベルを付ける。リポジトリに無いラベルは付けず、その名前を返す。"""
    if not labels:
        return []
    known = repo_labels(repo)
    missing = [name for name in labels if name not in known]
    good = [name for name in labels if name in known]
    if good:
        subprocess.run(
            ["gh", "issue", "edit", str(number), *post_references.repo_flag(repo), "--add-label", ",".join(good)],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=30,
        )
    return missing


def read_link(plan_dir: Path) -> list[dict]:
    """この資料がまとめる先のサマリー Issue（link.json の items。作成日の古い順）。無ければ []。"""
    try:
        data = json.loads((plan_dir / "link.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("items") if isinstance(data, dict) else None
    return (
        [i for i in items if isinstance(i, dict) and isinstance(i.get("url"), str)] if isinstance(items, list) else []
    )


def question_line(question_issue: int | None, question_url: str | None) -> str:
    """本文に書く、読み方の Issue の行。別のリポジトリの Issue になりうるので、URL が分かれば URL で書く。"""
    return f"- 読み方の確認: {question_url or f'#{question_issue}'}"


def find_created(repo: str | None, line: str) -> tuple[str, int] | None:
    """本文に、この読み方の Issue の行（question_line）があるサマリー Issue の (owner/name, 番号)。無ければ None。

    作った直後、digest.json を書く前に落ちたときのやり直しで、もう1件作らないために使う。
    調べられなければ CalledProcessError（あるかどうか分からないまま作ると、重複しうるので、止める）。
    """
    out = subprocess.run(
        [
            *("gh", "issue", "list", *post_references.repo_flag(repo)),
            *("--state", "all", "--limit", "1000", "--json", "number,title,url,body"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    for i in json.loads(out.stdout):
        if issue_io.is_digest_title(i["title"]) and line in (i.get("body") or "").splitlines():
            return parse_issue_url(i["url"])
    return None


def render_body(  # noqa: C901
    plan: dict,
    source: dict | None,
    question_issue: int | None = None,
    question_url: str | None = None,
    keywords: list[str] | None = None,
    essentials: list[str] | None = None,
    link: list[dict] | None = None,
    note: str = "",
    parent: dict | None = None,
) -> str:
    lines: list[str] = []
    if parent:  # 続きの資料（親のよみものの子）。「つなぎ先」とは別の行
        lines.append(continuation.body_line(parent))
    for item in link or []:  # 既存のサマリー Issue につなぐ取り込み（元の Issue は触らない）
        when = f"、作成日 {item['created']}" if item.get("created") else ""
        lines.append(f"- つなぎ先: {item['url']}（{str(item.get('title', '')).replace(chr(10), ' ')}{when}）")
    if source and source.get("kind") == "text":
        filename = str(source.get("filename", "")).replace("`", "")
        origin = f"テキストファイル `{filename}`" if source.get("from") == "file" and filename else "貼り付けたテキスト"
        lines.append(f"- 出どころ: {origin}（{source.get('chars', 0):,}字）")
    if source and source.get("url"):
        lines.append(f"- 出どころ: {source['url']}")
        if source.get("kind") == "video":
            caption = source.get("caption") or {}
            lines.append(
                "- 字幕: "
                + (
                    "YouTube の自動字幕（音声認識）。聞き間違いを含みます"
                    if caption.get("auto")
                    else "投稿者がつけた字幕"
                )
                + f"（{caption.get('language', '不明')}）"
            )
    if question_issue or question_url:
        lines.append(question_line(question_issue, question_url))
    lines += ["", "## 対象", ""]
    for a in plan["articles"]:
        if a.get("target"):
            line = f"- {a.get('name') or a['title']}（`{a['id']}`）"
            if figure_index.summary_line(a):  # 図・表・コード例・画像の数（数えた記事だけ）
                line += f" — {figure_index.summary_line(a)}"
            lines.append(line)
    body = "\n".join(lines).strip() + "\n"
    return with_note(with_keywords(body, keywords, essentials) if keywords else body, note)


def body_kind(body: str) -> str:
    """サマリー Issue の本文から、出どころ（pdf / url / video / text）を読む。作業フォルダが無いときに使う。"""
    lines = without_note(body).partition("## 対象")[0].splitlines()
    if any(x.startswith("- 字幕: ") for x in lines):
        return "video"
    if any(x.startswith(("- 出どころ: テキストファイル", "- 出どころ: 貼り付けたテキスト")) for x in lines):
        return "text"
    return "url" if any(x.startswith("- 出どころ: http") for x in lines) else "pdf"


LIST_FIELDS = "number,title,url,createdAt,updatedAt,body,state,parent"
MAX_COMMENT_READS = 20  # コメントを1件ずつ取る上限。これより多く変わっていたら、まとめて取るほうが速い


def _gh_json(args: list[str], repo: str | None) -> object:
    out = subprocess.run(
        ["gh", "issue", *args, *post_references.repo_flag(repo)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    return json.loads(out.stdout)


def _chat_notes(comments: list[dict] | None) -> int:
    return sum(issue_io.CHAT_NOTE_MARK in (c.get("body") or "") for c in comments or [])


def list_issues(repo: str | None, known: Iterable[dict] = ()) -> list[dict]:
    """リポジトリのサマリー Issue（閉じたものも含む。新しい順に、Issue 1000件までを見る）。

    コメントの本文は持ち回らず、チャットで残した数（chat_notes）だけ残す（一覧の吹き出しに出す）。
    全件の本文を取ると十数秒かかるので、known（前回の結果）と更新日時が同じ Issue は、前回の数を使い、
    変わったものだけ取る（コメントが付くと、Issue の更新日時も変わる）。
    """

    def listed(fields: str) -> list[dict]:
        rows = _gh_json(["list", "--state", "all", "--limit", "1000", "--json", fields], repo)
        return [i for i in rows if issue_io.is_digest_title(i["title"])]

    counts = {(i["url"], i["updatedAt"]): i["chat_notes"] for i in known if i.get("updatedAt") and "chat_notes" in i}
    if counts:
        found = listed(LIST_FIELDS)
        changed = [i for i in found if (i["url"], i["updatedAt"]) not in counts]
        if len(changed) <= MAX_COMMENT_READS:
            for i in found:
                i["chat_notes"] = counts.get((i["url"], i["updatedAt"]), 0)

            def read(i: dict) -> None:
                i["chat_notes"] = _chat_notes(
                    _gh_json(["view", str(i["number"]), "--json", "comments"], repo)["comments"]
                )

            with ThreadPoolExecutor(4) as pool:
                list(pool.map(read, changed))  # 1件でも失敗したら、投げる（間違った数を残さない）
            return found
    found = listed(f"{LIST_FIELDS},comments")
    for i in found:
        i["chat_notes"] = _chat_notes(i.pop("comments", None))
    return found


def render_link_comment(url: str) -> str:
    """読み方の Issue に書く、サマリー Issue の URL のコメント（1行目は Claude の印。read_answers が読み飛ばす）。"""
    return f"<!-- claude -->\n{LINK_MARKER}\n要約・参考文献は、こちらにまとめました: {url}\n"


def announce(question_issue: int, url: str) -> bool:
    """読み方の Issue に、サマリー Issue の URL をコメントする（すでにあれば、重ねて書かない）。書けたら True。"""
    try:
        if LINK_MARKER in post_references.existing_comments(question_issue):
            return True
        subprocess.run(
            ["gh", "issue", "comment", str(question_issue), "--body-file", "-"],
            input=render_link_comment(url),
            text=True,
            encoding="utf-8",
            check=True,
            stdout=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"警告: 読み方の Issue #{question_issue} に、サマリー Issue の URL を書けません: {e}", file=sys.stderr)
        return False
    return True


def ensure(
    plan_path: Path,
    title: str,
    *,
    question_issue: int | None,
    allow_public: bool = False,
    labels: list[str] | None = None,
) -> Digest:
    plan_dir = plan_path.parent
    keywords = saved_keywords(plan_dir)
    essentials = saved_essentials(plan_dir)
    note = saved_note(plan_dir)
    found = saved_issue(plan_dir)
    if found:
        repo = saved_repo(plan_dir)
        posted = True
        if question_issue and repo:  # 前回、URL のコメントに失敗していたときのやり直し（あれば何もしない）
            posted = announce(question_issue, issue_url(repo, found))
        update_body(repo, found, keywords, essentials, note)
        continuation.attach_digest(
            plan_dir, repo, found
        )  # 前回、親につなげなかったときのやり直し（付け終えていれば何もしない）
        return Digest(found, repo, posted, tuple(apply_labels(repo, found, labels or [])))
    repo = repo_guard.digest_repo()
    repo_guard.require_private(allow_public, repo)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    src_path = plan_dir / "source.json"
    source = json.loads(src_path.read_text(encoding="utf-8")) if src_path.is_file() else None
    q_url = question_issue_url(question_issue) if question_issue else None
    link = read_link(plan_dir)
    created = find_created(repo, question_line(question_issue, q_url)) if question_issue else None
    if created is None:
        cmd = ["gh", "issue", "create", *post_references.repo_flag(repo), "--title", issue_io.digest_title(title)]
        out = subprocess.run(
            [*cmd, "--body-file", "-"],
            input=render_body(
                plan, source, question_issue, q_url, keywords, essentials, link, note, continuation.read(plan_dir)
            ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        created = parse_issue_url(out.stdout.strip().splitlines()[-1])
    created_repo, number = created
    (plan_dir / "digest.json").write_text(
        json.dumps({"issue": number, "repo": created_repo}) + "\n", encoding="utf-8", newline="\n"
    )
    posted = announce(question_issue, issue_url(created_repo, number)) if question_issue else True
    continuation.attach_digest(
        plan_dir, created_repo, number
    )  # 作ってから親につなぐ（失敗しても、サマリー Issue はできている）
    return Digest(number, created_repo, posted, tuple(apply_labels(created_repo, number, labels or [])))


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="サマリー Issue を作る・探す（既定は本文を表示するだけ）")
    p.add_argument("--plan", type=Path, required=True, help="articles.json")
    p.add_argument("--title", required=True, help="書名または号")
    p.add_argument("--question-issue", type=int, help="読み方の Issue の番号（本文にリンクを書き、URL をコメントする）")
    p.add_argument("--label", action="append", default=[], help="サマリー Issue に付けるラベル（何度でも指定できる）")
    p.add_argument("--ensure", action="store_true", help="無ければ作って、番号を表示する")
    p.add_argument("--allow-public", action="store_true", help="書き込み先が公開リポジトリでも止めない（既定は止める）")
    args = p.parse_args(argv)
    try:
        if args.ensure:
            d = ensure(
                args.plan,
                args.title,
                question_issue=args.question_issue,
                allow_public=args.allow_public,
                labels=args.label,
            )
            print(issue_url(d.repo, d.number) if d.repo else d.number)
            if d.missing_labels:
                print(f"エラー: リポジトリに無いラベルです: {', '.join(d.missing_labels)}", file=sys.stderr)
                return 1
            return 0 if d.link_posted else 1
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        src = args.plan.parent / "source.json"
        source = json.loads(src.read_text(encoding="utf-8")) if src.is_file() else None
        keywords = saved_keywords(args.plan.parent)
        essentials = saved_essentials(args.plan.parent)
        print(
            render_body(
                plan,
                source,
                args.question_issue,
                keywords=keywords,
                essentials=essentials,
                link=read_link(args.plan.parent),
                note=saved_note(args.plan.parent),
            )
        )
    except (ValueError, OSError, KeyError, json.JSONDecodeError, subprocess.CalledProcessError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""章・記事ごとの参考文献JSONを、Issue のコメントとして投稿する。

    uv run python post_references.py --refs ../output/pdf/<書名>/references/p11-64.json            # 本文を表示するだけ
    uv run python post_references.py --refs ../output/pdf/<書名>/references/p11-64.json --issue 19 --post

載せるのは `status` が `ok` のリンクだけ（`check_links.py` で確認したもの）。それ以外は載せず、理由を表示する。
元の記事（`source.json` の URL）は載せない。1章に載せるのは、前から5本まで。
JSON の配列は、先頭ほど見る価値が高い順。載せる5本はこの順で選ぶ。
載せる並びは、年月の新しい順（年月の無いものは末尾）。
1つの章（記事）につきコメント1つ。同じ章のコメントが Issue にすでにあるときは、重複して投稿しない。
JSON が正で、Issue は表示先。直したときは `--update` で、すでにあるコメントを書き換える。

`--refs-dir`（`references/` のフォルダ）を渡すと、全章の参考文献を、重複を除いて1つのコメントにまとめる
（同じリンクは、先に出てきた章のものだけ載せる）。要約のあと、Issue の最後に置くコメント（`pipeline.py` が使う）。
すでにあるとき、そのコメントが最後なら書き換え、あとに別のコメントがあれば、消して最後に投稿し直す。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from check_links import YEAR_MONTH, load_refs
from core import layout, repo_guard

MAX_LINKS = 5  # 1章（記事）に載せるリンクの数の上限（先頭ほど見る価値が高いので、前から5つ）

KINDS = {
    "official": "公式",
    "paper": "論文",
    "article": "記事",
    "book": "書籍",
    "tool": "ツール",
    "video": "動画",
    "course": "講座",
    "site": "サイト",
}


def marker(ref_id: str) -> str:
    return f"<!-- references:{ref_id} -->"


def normalize_url(url: str) -> str:
    """同じページか調べるための形（http と https・大文字小文字・www.・末尾の `/`・`#` の違いを無視する）。"""
    u = urlparse(url.strip())
    host = u.netloc.lower().removeprefix("www.")
    return f"{host}{u.path.rstrip('/')}" + (f"?{u.query}" if u.query else "")


def source_urls(folder: Path) -> frozenset[str]:
    """元の記事の URL（`source.json` の url・urls）。参考文献に、元記事そのものは載せないために使う。"""
    try:
        data = json.loads((folder / "source.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    urls = [data.get("url"), *(data.get("urls") or [])] if isinstance(data, dict) else []
    return frozenset(normalize_url(u) for u in urls if isinstance(u, str) and u)


def select_links(refs: list[dict], source: frozenset[str] = frozenset()) -> tuple[list[dict], list[dict]]:
    """載せるリンク（ok・http(s)・元記事でない、前から MAX_LINKS 個）と、載せないリンク（理由を status に入れる）。"""
    shown: list[dict] = []
    skipped: list[dict] = []
    for r in refs:
        url = r.get("url")
        if r.get("status") != "ok":
            skipped.append(r)
        elif not isinstance(url, str) or not url.startswith(("https://", "http://")):
            skipped.append({**r, "status": "http(s)でない"})
        elif normalize_url(url) in source:
            skipped.append({**r, "status": "元記事"})
        elif len(shown) >= MAX_LINKS:
            skipped.append({**r, "status": f"{MAX_LINKS}本を超えた"})
        else:
            shown.append(r)
    return shown, skipped


def year_month(r: dict) -> tuple[str, bool]:
    """並びと表示に使う年月と、それが更新年月か。公開が無ければ更新。どちらも無ければ空文字（形式の違う値は無視する）。"""
    for key in ("published", "updated"):
        value = r.get(key)
        if isinstance(value, str) and YEAR_MONTH.fullmatch(value):
            return value, key == "updated"
    return "", False


def date_label(r: dict) -> str:
    """画面と Issue に出す年月（`2026-09`、更新だけなら `2026-09更新`）。分からなければ空文字（何も出さない）。"""
    value, updated = year_month(r)
    return f"{value}更新" if updated else value


def newest_first(refs: list[dict]) -> list[dict]:
    """年月の新しい順。年月の無いものは末尾で、同じ年月・年月の無いものどうしは、もとの順のまま。"""
    return sorted(refs, key=lambda r: year_month(r)[0], reverse=True)


def kind_note(r: dict) -> str:
    """リンクの後ろの括弧に入れる、種類と年月（`論文・2026-09`）。分からないものは省く。"""
    return "・".join(x for x in (KINDS.get(str(r.get("kind", "")), ""), date_label(r)) if x)


def link_line(r: dict) -> str:
    note = kind_note(r)
    head = f"- [{r['title']}]({r['url']})" + (f"（{note}）" if note else "")
    return head + (f" — {r['summary']}" if r.get("summary") else "")


def render_comment(ref_id: str, data: dict, source: frozenset[str] = frozenset()) -> tuple[str, list[dict]]:
    """コメント本文と、載せなかったリンクを返す。"""
    ok, skipped = select_links(data["references"], source)
    title = data.get("title") or ref_id
    lines = [marker(ref_id), f"## 参考文献・関連リンク: {title}", ""]
    lines += [link_line(r) for r in newest_first(ok)]
    return "\n".join(lines) + "\n", skipped


COMBINED_ID = "all"  # 本・号全体の参考文献のコメントの目印（`<!-- references:all -->`）


def render_combined(files: list[dict], source: frozenset[str] = frozenset()) -> tuple[str, list[dict]]:
    """全章の参考文献を、重複を除いて1つのコメントにする。載せなかったリンクも返す。

    章ごとに5本まで選び（`select_links`）、同じページ（`normalize_url` が同じもの）は、先に出てきた章のものだけ載せる。
    """
    seen: set[str] = set()
    lines = [
        marker(COMBINED_ID),
        "## 参考文献・関連リンク",
        "",
        "本・号全体の参考文献です。同じリンクは、1つにまとめています。",
        "",
    ]
    skipped: list[dict] = []
    picked: list[dict] = []
    for data in files:
        ok, rest = select_links(data["references"], source)
        skipped += rest
        for r in ok:
            key = normalize_url(r["url"])
            if key in seen:
                skipped.append({**r, "status": "重複（先の章で載せた）"})
                continue
            seen.add(key)
            picked.append(r)
    lines += [link_line(r) for r in newest_first(picked)]
    return "\n".join(lines) + "\n", skipped


def api_repo(repo: str | None) -> str:
    """`gh api` のパスに入れるリポジトリ。無ければ、gh が決める（git の origin、またはコンテナの GH_REPO）。"""
    return repo or "{owner}/{repo}"


def repo_flag(repo: str | None) -> list[str]:
    """`gh issue …` に渡す、書き込み先の指定。無ければ、gh が決める。"""
    return ["--repo", repo] if repo else []


def find_comment_id(issue: int, ref_id: str, mark=marker, repo: str | None = None) -> int | None:
    """目印のあるコメントの id を返す（無ければ None）。mark は、目印の作り方（要約のコメントも、これで探す）。

    repo: Issue のあるリポジトリ（`owner/name`）。サマリー Issue は、質問の Issue と別のリポジトリにある。
    """
    for c in list_comments(issue, repo):
        if c["body"].lstrip().startswith(mark(ref_id)):  # 本文で目印に触れただけのコメントは、書き換えない
            return c["id"]
    return None


def list_comments(issue: int, repo: str | None = None) -> list[dict]:
    """Issue のコメントを、古い順に返す（id と body を持つ）。"""
    out = subprocess.run(
        ["gh", "api", f"repos/{api_repo(repo)}/issues/{issue}/comments", "--paginate"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    # --paginate は複数ページの JSON 配列をつなげて返すので、1つずつ読む
    decoder, text, i = json.JSONDecoder(), out.stdout, 0
    found: list[dict] = []
    while i < len(text):
        page, i = decoder.raw_decode(text, i)
        found += page
        while i < len(text) and text[i].isspace():
            i += 1
    return found


def sync_combined(issue: int, body: str, repo: str | None = None) -> str:
    """まとめた参考文献のコメントを、Issue の最後に置く。したことを返す（posted・updated・unchanged・reposted）。

    すでにあって、それが最後のコメントなら書き換える（同じ内容なら何もしない）。
    あとに別のコメント（要約など）があるときは、消して、最後に投稿し直す（最後に読めるように）。
    消すのは、この目印のコメントだけ。
    """
    comments = list_comments(issue, repo)
    mine = [c for c in comments if c["body"].lstrip().startswith(marker(COMBINED_ID))]
    api = api_repo(repo)
    if mine and comments[-1]["id"] == mine[-1]["id"]:
        if mine[-1]["body"].strip() == body.strip():
            return "unchanged"
        subprocess.run(
            ["gh", "api", "-X", "PATCH", f"repos/{api}/issues/comments/{mine[-1]['id']}", "--input", "-"],
            input=json.dumps({"body": body}),
            text=True,
            encoding="utf-8",
            check=True,
            stdout=subprocess.DEVNULL,
        )
        return "updated"
    for c in mine:
        subprocess.run(
            ["gh", "api", "-X", "DELETE", f"repos/{api}/issues/comments/{c['id']}"],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    subprocess.run(
        ["gh", "issue", "comment", str(issue), *repo_flag(repo), "--body-file", "-"],
        input=body,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return "reposted" if mine else "posted"


def existing_comments(issue: int, repo: str | None = None) -> str:
    out = subprocess.run(
        ["gh", "issue", "view", str(issue), *repo_flag(repo), "--json", "comments", "-q", ".comments[].body"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return out.stdout


DONE_TEXT = {
    "posted": "投稿しました",
    "updated": "更新しました",
    "unchanged": "変更なし",
    "reposted": "最後に置き直しました",
}


def run_combined(args: argparse.Namespace) -> int:
    """`--refs-dir`: 全章の参考文献を、1つのコメントにまとめる（`--sync` で、Issue の最後に置く）。"""
    try:
        paths = layout.in_article_order(args.refs_dir.parent, args.refs_dir.name)
        body, skipped = render_combined([load_refs(path) for path in paths], source_urls(args.refs_dir.parent))
        for r in skipped:
            print(f"載せない: {r.get('status', '未確認')}  {r['title']}  {r['url']}", file=sys.stderr)
        if "\n- [" not in body:
            raise ValueError(
                "載せられるリンクがありません（status が ok で、元記事でないものが要ります）。"
                "check_links.py を実行してください"
            )
        if not args.sync:
            print(body)
            return 0
        if not args.issue:
            raise ValueError("--sync には --issue が要ります")
        repo_guard.require_private(args.allow_public, args.repo)
        done = sync_combined(args.issue, body, args.repo)
    except (ValueError, OSError, json.JSONDecodeError, subprocess.CalledProcessError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    print(f"#{args.issue} の参考文献のコメント: {DONE_TEXT[done]}")
    return 0


def main(argv: list[str] | None = None) -> int:  # noqa: C901
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="参考文献JSONを Issue のコメントにする（既定は表示だけ）")
    p.add_argument("--refs", type=Path, help="references/<ID>.json（1章分）")
    p.add_argument("--refs-dir", type=Path, help="references/ のフォルダ。全章を、重複を除いて1つのコメントにまとめる")
    p.add_argument("--issue", type=int, help="投稿先の Issue 番号（読み方の Issue）")
    p.add_argument("--post", action="store_true", help="実際に投稿する（--issue が要る）")
    p.add_argument("--update", action="store_true", help="すでにあるコメントを書き換える（--issue が要る）")
    p.add_argument("--sync", action="store_true", help="コメントがあれば書き換え、無ければ投稿する（--issue が要る）")
    p.add_argument("--repo", help="Issue のあるリポジトリ（owner/name）。省略時は、質問の Issue と同じ場所")
    p.add_argument("--allow-public", action="store_true", help="書き込み先が公開リポジトリでも止めない（既定は止める）")
    args = p.parse_args(argv)
    if bool(args.refs) == bool(args.refs_dir):
        print("エラー: --refs と --refs-dir は、どちらか1つを渡してください", file=sys.stderr)
        return 1
    if args.refs_dir:
        return run_combined(args)
    try:
        data = load_refs(args.refs)
        body, skipped = render_comment(args.refs.stem, data, source_urls(args.refs.parent.parent))
        if len(skipped) == len(data["references"]):
            raise ValueError(
                "載せられるリンクがありません（status が ok で、元記事でないものが要ります）。"
                "check_links.py を実行してください"
            )
        for r in skipped:
            print(f"載せない: {r.get('status', '未確認')}  {r['title']}  {r['url']}", file=sys.stderr)
        if not (args.post or args.update or args.sync):
            print(body)
            return 0
        if not args.issue:
            raise ValueError("--post / --update / --sync には --issue が要ります")
        repo_guard.require_private(args.allow_public, args.repo)
        cid = find_comment_id(args.issue, args.refs.stem, repo=args.repo) if (args.update or args.sync) else None
        if args.update or (args.sync and cid is not None):
            if cid is None:
                raise ValueError(
                    f"#{args.issue} に {args.refs.stem} のコメントがありません（--post で投稿してください）"
                )
            subprocess.run(
                ["gh", "api", "-X", "PATCH", f"repos/{api_repo(args.repo)}/issues/comments/{cid}", "--input", "-"],
                input=json.dumps({"body": body}),
                text=True,
                encoding="utf-8",
                check=True,
                stdout=subprocess.DEVNULL,
            )
            print(f"#{args.issue} の {args.refs.stem} のコメントを更新しました")
            return 0
        if marker(args.refs.stem) in existing_comments(args.issue, args.repo):
            raise ValueError(f"#{args.issue} には {args.refs.stem} のコメントがすでにあります（重複して投稿しません）")
        subprocess.run(
            ["gh", "issue", "comment", str(args.issue), *repo_flag(args.repo), "--body-file", "-"],
            input=body,
            text=True,
            encoding="utf-8",
            check=True,
        )
    except (ValueError, OSError, json.JSONDecodeError, subprocess.CalledProcessError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    print(f"#{args.issue} に {args.refs.stem} のコメントを投稿しました")
    return 0


if __name__ == "__main__":
    sys.exit(main())

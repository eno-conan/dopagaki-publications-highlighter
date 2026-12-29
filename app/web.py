"""ブラウザから PDF をアップロードして、取り込みの状況を見る、小さなローカル Web 画面（`dev.sh` から起動する）。

    uv run python web.py              # http://127.0.0.1:8765 を開く
    uv run python web.py --no-browser

- PDF を選ぶと `inbox/` に保存して、取り込み（`start.py`: 分割案・質問の Issue・見張り）を始める
- 同じ名前の PDF は、警告を出して、承認されたときだけ取り込み直す（古い作業フォルダは `work-reading/replaced/` に移し、
  開いている質問の Issue は閉じる。作業中の本・号は差し替えない）
- Claude の作業は、画面の「作業を中断」で止められる（「再開」で続きから。分割案の作成中に止めたときは、最初から作り直す）
- 本・号ごとの状況（分け方の案を作成中 / 回答待ち / 作業中 / 完了）と、Issue へのリンクを表示する
- 質問の Issue に、画面の中で答えられる（回答フォームと、Claude とのやりとり）。正は Issue で、画面は Issue を読み書きするだけ
  （GitHub で直接答えてもよい）。結果の PDF は、エクスプローラーで開く
- 状況が「回答待ち」「質問あり」「完了」に変わったら知らせる（画面が開いていればブラウザの通知、閉じていれば Windows の通知）

外部には公開しない（127.0.0.1 だけで待ち受け。Host ヘッダが違うリクエストは断る）。POST は、Origin・Content-Type と、
起動ごとの合言葉（ページに埋め込む token）も確かめる。Issue に書く前に、公開リポジトリでないことを確かめる。標準ライブラリだけで動く。
"""

# ruff: noqa: E501  （埋め込みの HTML / JS は、行が長くなる）
from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
import zipfile
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import continuation
import digest
import pins
import post_references
import read_answers
import reference_domains
import start
import translation
import video_to_pdf
import visits
import web_to_pdf
from ask_issue import RECOMMENDED, START, TRANSLATE
from core import book_state, issue_io, layout, live, markdown_lite, repo_guard, run_state, summary_md, usage
from core.book_state import LABEL, Facts, Op, State
from core.proc import PENDING_PLAN_MARK, PLANNING_MARK, tie_to_me
from ingest import text_to_pdf
from monitor import STOP_MARK, Monitor, kill_tree, mark_stopped, stopped_stage
from ui import chat, cloudrun, explainer, explainer_render, memo, related, voice_answers
from ui.web_pages import render_page

# 待ち受け先は、環境変数で切り替える（未設定ならローカル専用のまま）。
#   DOPAGAKI_BIND           待ち受けアドレス（既定 127.0.0.1。コンテナでは 0.0.0.0）
#   PORT                    ポート（既定 8765。Cloud Run が渡す）
#   DOPAGAKI_ALLOWED_HOSTS  追加で受け付ける Host（カンマ区切り。例: xxx.run.app。ポートまで書く必要があれば書く）
HOST = os.environ.get("DOPAGAKI_BIND", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8765"))
DEV = os.environ.get("DOPAGAKI_DEV") == "1"  # 開発用（--dev で立ち上げたとき）
BOOT_ID = secrets.token_hex(4)
MAX_UPLOAD = (
    int(os.environ.get("DOPAGAKI_MAX_UPLOAD_MB", "100")) * 1024 * 1024
)  # 書籍のPDFは数十MB。大きすぎるものは断る
EXTRA_HOSTS = {h.strip() for h in os.environ.get("DOPAGAKI_ALLOWED_HOSTS", "").split(",") if h.strip()}
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}", *EXTRA_HOSTS}
_run_lock = threading.Lock()
_runner: subprocess.Popen | None = None
MONITOR = Monitor(
    can_launch=os.environ.get("DOPAGAKI_MONITOR", "1") != "0",
    trigger_tick=cloudrun.trigger_tick if cloudrun.enabled() else None,
)  # 画面が開いている間、質問の Issue を見張る（回答が揃ったら、反映して Claude を起動する）


def make_token() -> str:
    """POST の合言葉。ページに埋め込み、ボタンを押すときに照合する。

    ローカルは、起動ごとにランダム。Cloud Run は、サーバーが何度も起動し直される（デプロイ・ゼロスケール）ので、
    そのたびに変わると、開いていた画面が「合言葉が違います」になる。そこで、秘密の鍵（DOPAGAKI_TOKEN_KEY、
    無ければ GH_TOKEN）から、いつも同じ値を計算する（HMAC なので、鍵は分からない）。
    """
    key = os.environ.get("DOPAGAKI_TOKEN_KEY") or (os.environ.get("GH_TOKEN") if repo_guard.is_remote() else "")
    if key:
        return hmac.new(key.encode("utf-8"), b"dopagaki-web-token", hashlib.sha256).hexdigest()
    return secrets.token_urlsafe(24)


TOKEN = make_token()
NOTIFY_LABELS = ("回答待ち", "質問あり", "完了")  # この状況に変わったら知らせる
TAB_IDLE = 30  # 画面からの状況の取得が、この秒数途絶えたら「タブが閉じている」と見なす
_last_poll = 0.0
_notify_muted = False  # 画面の設定で、通知がオフ（画面が状況を取るたびに伝えてくる）
_guard_ok = False


def safe_pdf_name(name: str) -> str:
    """アップロードされたファイル名を、安全な PDF 名にする。パスの部分は捨てる。使えない名前は ValueError。"""
    base = re.split(r"[\\/]", name.strip())[-1]
    base = re.sub(r'[<>:"|?*\x00-\x1f]', "-", base).strip(" .")
    if not base.lower().endswith(".pdf") or len(base) <= 4:
        raise ValueError("PDF（.pdf）だけアップロードできます")
    return base


def parse_multipart(body: bytes, content_type: str) -> tuple[str, bytes]:
    """フォームの `file` の（ファイル名, 中身）を取り出す。"""
    m = re.search(r'boundary="?([^";]+)"?', content_type)
    if not m:
        raise ValueError("アップロードの形式が正しくありません")
    marker = b"--" + m.group(1).encode()
    for part in body.split(marker):
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        fn = re.search(rb'filename="([^"]*)"', head)
        if fn and b'name="file"' in head:
            return fn.group(1).decode("utf-8", "replace"), data.removesuffix(b"\r\n")
    raise ValueError("ファイルが見つかりません")


def check_pdf(data: bytes) -> None:
    if not data.startswith(b"%PDF"):
        raise ValueError("PDF ではないようです")


def save_upload(
    name: str, data: bytes, inbox: Path | None = None, output: Path | None = None, replace: bool = False
) -> Path:
    """inbox に保存する。同じ名前があれば断る（replace=True は、prepare_replace で古いものを片付けたあと）。"""
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    check_pdf(data)
    dest = _upload_destination(name, inbox, output, replace)
    dest.write_bytes(data)
    return dest


def save_url(
    url: str,
    name: str = "",
    inbox: Path | None = None,
    output: Path | None = None,
    urls: list[str] | None = None,
    max_urls: int = 3,
    replace: bool = False,
    before: Callable[[str], None] | None = None,
) -> str:
    """Web ページの URL を、変換待ちとして inbox に置く（PDF にするのは、取り込みの最初）。置いた名前を返す。
    urls が2つ以上のときは、まとめて1つの資料にする（url は先頭のものと同じにする）。"""
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    all_urls = [web_to_pdf.parse_url(u) for u in (urls if urls and len(urls) > 1 else [url])]
    if len(all_urls) > max_urls or len(set(all_urls)) < len(all_urls):
        raise ValueError(f"まとめられる URL は、重ならない{max_urls}つまでです")
    url = all_urls[0]
    for u in all_urls:
        if not web_to_pdf.is_public_host(web_to_pdf.urlparse(u).hostname or ""):
            raise ValueError("このアドレスは開けません（公開されているページだけ対象です）")
    name = web_to_pdf.clean_name(name) or web_to_pdf.name_from_url(url)
    _check_name_free(name, inbox, output, replace)
    if before:
        before(name)  # 依頼に添えるもの。取り込みが拾う前に置く
    web_to_pdf.write_request(inbox, name, url, all_urls)
    return name


MAX_URL_FILE = 15  # URL のファイル（1行に1つ）から、一度に取り込める本数
MAX_URL_GROUP = 3  # ファイルの中の「===」で区切った1まとまり（1つの資料）に入れられる本数。入力欄の「まとめる」と同じ
URL_GROUP_LINE = re.compile(r"={3,}")


def parse_url_list(text: str) -> dict:
    """URL を1行に1つ書いたファイルの中身から、取り込める URL を取り出す。空行と、# で始まる行は読み飛ばす。
    読めない行は、行番号と理由を `skipped` に返す（黙って捨てない）。多すぎるときは ValueError。
    「===」の行があるファイルは、区切られたまとまりごとに1つの資料にするので、`groups` に分けて返す（無ければ None）。"""
    urls: list[str] = []
    groups: list[list[str]] = [[]]
    skipped: list[dict] = []
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip().lstrip("﻿")
        if not line or line.startswith("#"):
            continue
        if URL_GROUP_LINE.fullmatch(line):
            groups.append([])
            continue
        try:
            url = web_to_pdf.parse_url(line)
            if not web_to_pdf.is_public_host(web_to_pdf.urlparse(url).hostname or ""):
                raise ValueError("公開されているページだけ対象です")
        except ValueError as e:
            skipped.append({"line": no, "reason": str(e)})
            continue
        if url in urls:
            skipped.append({"line": no, "reason": "同じ URL がすでにあります"})
        else:
            urls.append(url)
            groups[-1].append(url)
    grouped = len(groups) > 1
    groups = [g for g in groups if g]
    over = [f"{no}つ目のまとまりに{len(g)}つ" for no, g in enumerate(groups, 1) if len(g) > MAX_URL_GROUP]
    if grouped and over:
        raise ValueError(
            f"「===」で区切った1つのまとまりに入れられる URL は、{MAX_URL_GROUP}つまでです"
            f"（{'、'.join(over)}あります）。ファイルを直して、選び直してください"
        )
    if len(urls) > MAX_URL_FILE:
        raise ValueError(
            f"一度に取り込めるのは{MAX_URL_FILE}本までです（{len(urls)}本ありました）。ファイルを分けてください"
        )
    if not urls:
        raise ValueError("取り込める URL が見つかりません。1行に1つ、http:// か https:// で始まる URL を書いてください")
    return {"urls": urls, "groups": groups if grouped else None, "skipped": skipped}


def save_video(
    url: str,
    name: str = "",
    inbox: Path | None = None,
    output: Path | None = None,
    replace: bool = False,
    before: Callable[[str], None] | None = None,
) -> str:
    """YouTube の動画の URL を、変換待ち（字幕を PDF にする）として inbox に置く。置いた名前を返す。
    長すぎる・ライブ・字幕なしの動画は、ここで断る（送ったあとに失敗するより、すぐ分かる方がよい）。"""
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    video_id, url = video_to_pdf.parse_video_url(url)
    info = video_to_pdf.fetch_info(video_id)
    video_to_pdf.check_info(info)
    name = web_to_pdf.clean_name(name) or web_to_pdf.clean_name(str(info.get("title") or "")) or f"video-{video_id}"
    _check_name_free(name, inbox, output, replace)
    if before:
        before(name)
    web_to_pdf.write_request(inbox, name, url, kind="video")
    return name


MAX_TEXT_BODY = 2 * 1024 * 1024  # テキストを送る API の本文の上限（字数の上限は、text_to_pdf が確かめる）


def save_text(
    text: str,
    source: str,
    name: str = "",
    filename: str = "",
    inbox: Path | None = None,
    output: Path | None = None,
    replace: bool = False,
    before: Callable[[str], None] | None = None,
) -> str:
    """貼り付けたテキスト・テキストファイルの中身を、変換待ち（PDF にする）として inbox に置く。置いた名前を返す。
    空・長すぎる本文は、ここで断る。source は paste（貼り付け）か file。"""
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    text = text_to_pdf.check_text(text, source)
    filename = re.split(r"[\\/]", filename)[-1][:120] if source == "file" else ""
    name = web_to_pdf.clean_name(name) or text_to_pdf.default_name(text, filename)
    _check_name_free(name, inbox, output, replace)
    if before:
        before(name)
    web_to_pdf.write_request(inbox, name, "", kind="text", extra={"from": source, "filename": filename, "text": text})
    return name


def _upload_destination(name: str, inbox: Path, output: Path, replace: bool) -> Path:
    """保存先（inbox の下）を決める。同じ名前があれば断る。"""
    safe = safe_pdf_name(name)
    stem = Path(safe).stem
    if not replace and ((inbox / safe).exists() or layout.book_exists(output, stem)):
        raise ValueError(f"「{stem}」は、すでに取り込み済みか、取り込み待ちです（上書きしません）")
    if replace and layout.book_exists(output, stem):
        raise ValueError(f"「{stem}」の作業フォルダが残っています（差し替えの準備が終わっていません）")
    inbox.mkdir(exist_ok=True)
    return inbox / safe


# ---- 分割アップロード ----
# Cloud Run は、1リクエスト 32 MiB までしか受けない。ブラウザが PDF を前から 16MB ずつ切って送り、ここでつなぎ直す。
# 断片は inbox/.parts/<id>/ に置く（取り込みは *.pdf だけを見るので、巻き込まない）。24時間たった断片は、次の送信のときに捨てる。
CHUNK_MAX = 24 * 1024 * 1024  # 1断片の上限（ブラウザは 16MB で切る）
CHUNKED_OVER = (
    24 * 1024 * 1024
)  # これより大きいファイルは、チャンク転送で送る（Cloud Run の HTTP/1 の応答は 32 MiB まで）
PARTS = ".parts"
PART_ID = re.compile(r"^[0-9a-f]{32}$")
PARTS_MAX_AGE = 24 * 3600


def _parts_dir(upload_id: str, inbox: Path) -> Path:
    if not PART_ID.match(upload_id):
        raise ValueError("アップロードの ID が正しくありません")
    return inbox / PARTS / upload_id


def save_chunk(upload_id: str, index: int, data: bytes, inbox: Path | None = None) -> None:
    """断片を1つ保存する。同じ番号をもう一度送ると上書きする（送り直しができる）。"""
    inbox = inbox or start.INBOX
    if not 0 <= index < 100000:
        raise ValueError("断片の番号が正しくありません")
    if not 0 < len(data) <= CHUNK_MAX:
        raise ValueError("断片の大きさが正しくありません")
    folder = _parts_dir(upload_id, inbox)
    if index == 0:
        purge_stale_parts(inbox)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{index:05d}").write_bytes(data)


def purge_stale_parts(inbox: Path, now: float | None = None) -> None:
    """途中でやめたアップロードの断片を、古いものから捨てる。"""
    root = inbox / PARTS
    now = now if now is not None else time.time()
    for d in root.iterdir() if root.is_dir() else []:
        with contextlib.suppress(OSError):
            if d.is_dir() and now - d.stat().st_mtime > PARTS_MAX_AGE:
                shutil.rmtree(d)


MAX_LINKS = 5  # 一度にまとめられるサマリー Issue の数


def _created_of(url: str) -> str:
    """サマリー Issue の作成日（YYYY-MM-DD）。一覧に無ければ空。"""
    for i in digest_issues()[0]:
        if i.get("url") == url and i.get("createdAt"):
            return str(i["createdAt"])[:10]
    return ""


def resolve_links(names: object, output: Path | None = None) -> list[dict]:
    """「まとめる」先の資料（サマリー Issue になっているもの）を確かめて、つなぎ先の情報（番号・URL・題・作成日）を、作成日の古い順に返す。空なら []。"""
    output = output or start.OUTPUT
    if not names:
        return []
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError("つなぐ先の指定が正しくありません")
    names = list(dict.fromkeys(n.strip() for n in names if n.strip()))
    if len(names) > MAX_LINKS:
        raise ValueError(f"一度にまとめられるサマリー Issue は、{MAX_LINKS}件までです")
    found: list[dict] = []
    for name in names:
        if m := re.fullmatch(
            r"サマリー Issue #(\d+)", name
        ):  # 作業データが消えた資料（「よむ」には、Issue だけが残っている）
            hit = next((i for i in digest_issues()[0] if i["number"] == int(m.group(1))), None)
            if not hit:
                raise ValueError("つなぐ先のサマリー Issue が見つかりません。「よむ」で確かめてください")
            item = {"issue": hit["number"], "url": hit["url"], "title": issue_io.digest_name(hit["title"])}
        else:
            folder = layout.find_book(output, check_name(name))
            number = digest_issue(folder) if folder.is_dir() else None
            url = digest_url(folder, issues_info()[1]) if number else None
            if not number or not url:
                raise ValueError(f"「{name}」は、見つからないか、サマリー Issue がまだありません")
            item = {"issue": number, "url": url, "title": digest.saved_title(folder) or name}
        found.append({**item, "created": _created_of(item["url"])})
    return sorted(found, key=lambda x: x["created"] or "9999")  # 作成日の古い順（日付が分からないものは、最後）


def attach_link(stem: str, links: list[dict] | None, inbox: Path | None = None) -> None:
    """取り込む資料に、つなぎ先を添える（取り込みで作業フォルダの link.json になる）。無ければ、前のものを消す。"""
    path = (inbox or start.INBOX) / f"{stem}{start.LINK}"
    if links:
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"items": links}, ensure_ascii=False), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def attach_sidecars(links: list[dict] | None, parent: dict | None = None) -> Callable[[str], None]:
    """依頼が inbox に現れる前に呼ぶ、つなぎ先と続きの元を添える関数（無いものは、前のものを消す）。"""

    def attach(stem: str) -> None:
        attach_link(stem, links)
        attach_parent(stem, parent)

    return attach


QUESTION_URL = re.compile(r"^- 読み方の確認: (https://\S+)", re.M)


def resolve_parent(name: object, output: Path | None = None, links: list[dict] | None = None) -> dict | None:
    """「続き」の元にするよみもの（作業フォルダがあり、サマリー Issue があるもの）を確かめて、parent.json の中身を返す。無指定なら None。

    画面からは、資料の名前だけを受け取る（URL や番号は受け取らない）。こたえる用 Issue の URL は、親のサマリー Issue の本文の
    「読み方の確認: <URL>」から取る。取れなければ None（サマリー Issue の段階だけ親子にする）。「まとめる」とは同時に使えない。
    """
    if name in (None, ""):
        return None
    if not isinstance(name, str):
        raise ValueError("続きにする先の指定が正しくありません")
    if links:
        raise ValueError("「続き」と「まとめる」は、同時には使えません")
    output = output or start.OUTPUT
    gone = ValueError("続きにする先のよみものが見つかりません。「よむ」で確かめてください")
    folder = layout.find_book(output, check_name(name.strip()))
    if not folder.is_dir():
        raise gone
    number = digest_issue(folder)
    url = digest_url(folder, issues_info()[1]) if number else None
    if not number or not url:
        raise gone
    hit = next((i for i in digest_issues()[0] if i.get("url") == url), None)
    found = QUESTION_URL.search(str(hit.get("body") or "")) if hit else None
    return {
        "name": folder.name,
        "title": digest.saved_title(folder) or folder.name,
        "digest_url": url,
        "question_url": found.group(1) if found else None,
    }


def attach_parent(stem: str, parent: dict | None, inbox: Path | None = None) -> None:
    """取り込む資料に、続きの元を添える（取り込みで作業フォルダの parent.json になる）。無ければ、前のものを消す。"""
    path = (inbox or start.INBOX) / f"{stem}{start.PARENT}"
    if parent:
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(parent, ensure_ascii=False), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def fetch_issue_text(url: str) -> dict:
    """サマリー Issue の題・作成日・本文・コメントを取る（gh）。"""
    out = subprocess.run(
        ["gh", "issue", "view", url, "--json", "title,body,createdAt,comments"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=60,
    )
    return json.loads(out.stdout)


def merge_text(links: list[dict], fetch=fetch_issue_text) -> str:
    """選んだサマリー Issue の中身（要約・コメント）を、作成日の古い順に1つの文書にする（新しい情報なしの「まとめる」の本文）。
    Issue ごとに見出し（# ）を立てるので、取り込みで、Issue ごとの章になる。"""
    per = text_to_pdf.MAX_FILE_CHARS // max(1, len(links)) - 400  # 見出しなどの分を引く
    parts: list[str] = []
    for link in links:
        data = fetch(link["url"])
        title = issue_io.digest_name(str(data.get("title") or link["title"])).replace("\n", " ")
        when = link.get("created") or str(data.get("createdAt") or "")[:10] or "日付不明"
        body = [str(data.get("body") or "").replace("\r\n", "\n").strip()]
        for c in data.get("comments") or []:
            text = str(c.get("body") or "").replace("\r\n", "\n").replace("<!-- claude -->", "").strip()
            if text and not text.startswith("<!-- cancelled"):
                body.append(text)
        joined = "\n\n".join(x for x in body if x)
        if len(joined) > per:
            joined = joined[:per].rstrip() + "\n\n（長いので、ここで切りました）"
        # 中身の見出し（# ）は、Issue ごとの章を壊さないように、一段下げて書く
        joined = re.sub(r"^#{1,5} ", lambda m: m.group(0).replace("#", "##", 1), joined, flags=re.M)
        parts.append(f"# {title}（作成日: {when}）\n\n元の Issue: {link['url']}\n\n{joined}")
    return "\n\n".join(parts)


def save_merge(
    links: list[dict],
    name: str = "",
    inbox: Path | None = None,
    output: Path | None = None,
    replace: bool = False,
    fetch=fetch_issue_text,
    before: Callable[[str], None] | None = None,
) -> str:
    """新しい情報なしで、選んだサマリー Issue をまとめる。中身を1つの文書にして、テキストの取り込みとして置く。名前を返す。"""
    if len(links) < 2:
        raise ValueError("まとめるには、サマリー Issue を2件以上選んでください")
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    name = web_to_pdf.clean_name(name) or web_to_pdf.clean_name(f"まとめ: {links[0]['title']} ほか{len(links) - 1}件")
    return save_text(merge_text(links, fetch), "file", name, "", inbox, output, replace, before)


MAX_REFS = 3


def clean_refs(refs: list | None) -> list[str]:
    """PDF に添える参考資料の URL を確かめる（3つまで。同じページは1つにする）。"""
    if not refs:
        return []
    if not isinstance(refs, list) or len(refs) > MAX_REFS:
        raise ValueError(f"参考資料の URL は、{MAX_REFS}つまでです")
    urls: list[str] = []
    for raw in refs:
        try:
            url = web_to_pdf.parse_url(str(raw))
        except ValueError as e:
            raise ValueError(f"参考資料の URL（{str(raw)[:60]}）: {e}") from e
        if url not in urls:
            urls.append(url)
    return urls


def finish_upload(
    upload_id: str,
    name: str,
    size: int,
    chunks: int,
    replace: bool = False,
    inbox: Path | None = None,
    output: Path | None = None,
    refs: list | None = None,
    before: Callable[[str], None] | None = None,
) -> Path:
    """断片をつなぎ直して、PDF として inbox に置く。足りない断片や大きさの違いがあれば、何も置かずに断る。"""
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    urls = clean_refs(refs)  # PDF を置く前に確かめる（不正なら、何も置かずに断る）
    if not 0 < size <= MAX_UPLOAD:
        raise ValueError(f"サイズが大きすぎます（{MAX_UPLOAD // 1024 // 1024}MBまで）")
    if not 0 < chunks <= min(size, 100000):
        raise ValueError("断片の数が正しくありません")
    folder = _parts_dir(upload_id, inbox)
    paths = [folder / f"{i:05d}" for i in range(chunks)]
    missing = [p.name for p in paths if not p.is_file()]
    if missing:
        raise ValueError(f"届いていない断片があります（{len(missing)}個）。もう一度送ってください")
    if sum(p.stat().st_size for p in paths) != size:
        raise ValueError("届いた大きさが、送る前の大きさと違います。もう一度送ってください")
    whole = folder / "whole"
    with whole.open("wb") as out:
        for p in paths:
            with p.open("rb") as f:
                shutil.copyfileobj(f, out, 1024 * 1024)
    with whole.open("rb") as f:
        if f.read(4) != b"%PDF":
            raise ValueError("PDF ではないようです")
    if replace and replace_warning(name) is not None:
        prepare_replace(name)  # 差し替えの準備（古い作業フォルダを片付ける）。分割アップロードでも、一括と同じ手順
    dest = _upload_destination(name, inbox, output, replace)
    extra = dest.with_name(dest.stem + start.SUPPLEMENTS)
    if urls:
        extra.write_text(json.dumps({"urls": urls}, ensure_ascii=False), encoding="utf-8")
    else:
        extra.unlink(missing_ok=True)  # 差し替えで、前の参考資料を引きずらない
    if before:
        before(dest.stem)
    start.move_file(whole, dest)  # PDF は、添えるものを置いてから現す（動いている取り込みが、すぐ拾う）
    shutil.rmtree(folder, ignore_errors=True)
    return dest


CANCELLED = start.ROOT / "work-reading" / "cancelled"  # ローカルで取りやめた本の置き場所（元の PDF を消さないため）
REPLACED = start.ROOT / "work-reading" / "replaced"  # 差し替えた古い作業フォルダの置き場所（コミットしない）


def _folder_warning(stem: str, folder: Path, again: str) -> str:
    """取り込み済みの資料を取り込み直すと何が起きるかの説明。again は、取り直しかたの言い方。"""
    number = issues_info()[0].get(stem)
    label = book_status(folder, number is not None)[0]
    lines = [
        f"「{stem}」は、すでに取り込んであります（いまの状況: {label}）。",
        f"取り込み直すと、これまでの分け方・回答・重要箇所・参考文献・マーカー付きPDFは使わず、{again}最初から作り直します。",
        "これまでの作業フォルダは退避します（元の PDF も含めて残ります）。",
    ]
    if number is not None:
        lines.append(f"質問（Issue #{number}）は閉じ、新しく作り直します。")
    return "\n".join(lines)


def replace_warning(name: str, inbox: Path | None = None, output: Path | None = None) -> str | None:
    """同じ名前の PDF があれば、差し替えると何が起きるかの説明。無ければ None。"""
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    safe = safe_pdf_name(name)
    stem = Path(safe).stem
    folder = layout.find_book(output, stem)
    if folder.is_dir():
        return _folder_warning(stem, folder, "新しい PDF で")
    if (inbox / safe).exists():
        return f"「{stem}」は、まだ取り込み前です。新しい PDF で置き換えます。"
    return None


def url_replace_warning(stem: str, inbox: Path, output: Path) -> str | None:
    """同じ名前の Web ページ・動画・テキストが、取り込み済み・取り込み待ちのとき、取り込み直すと何が起きるかの説明。無ければ None。"""
    folder = layout.find_book(output, stem)
    if folder.is_dir():
        return _folder_warning(stem, folder, "もう一度取り込んで、")
    if (inbox / f"{stem}.pdf").exists() or web_to_pdf.request_path(inbox, stem).exists():
        return f"「{stem}」は、まだ取り込み前です。新しい取り込みで置き換えます。"
    return None


def url_conflicts(items: list, inbox: Path | None = None, output: Path | None = None) -> list[dict]:
    """送ろうとしている URL（{url, name}）のうち、同じ名前がすでにある（取り込み済み・取り込み待ち）ものを、まとめて返す。"""
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    found: dict[str, str] = {}
    for item in items[:MAX_URL_FILE]:
        try:
            url = web_to_pdf.parse_url(str(item.get("url", "")))
        except (ValueError, AttributeError):
            continue  # 読めない URL は、送るときに、理由つきで断る
        name = web_to_pdf.clean_name(str(item.get("name", ""))) or web_to_pdf.name_from_url(url)
        if name in found or url_replace_warning(name, inbox, output) is None:
            continue
        folder = layout.find_book(output, name)
        found[name] = (
            book_status(folder, issues_info()[0].get(name) is not None)[0] if folder.is_dir() else "取り込み待ち"
        )
    return [{"name": n, "status": st} for n, st in found.items()]


def same_urls(items: list) -> list[str]:
    """送ろうとしている URL の中の、同じページ（正規化すると同じ）の2つ目以降。"""
    seen: set[str] = set()
    dup: list[str] = []
    for item in items[:MAX_URL_FILE]:
        try:
            url = web_to_pdf.parse_url(str(item.get("url", "")))
        except (ValueError, AttributeError):
            continue
        if url in seen:
            dup.append(str(item.get("url", "")))
        seen.add(url)
    return dup


def replace_taken(names: list, inbox: Path | None = None, output: Path | None = None) -> None:
    """取り込み直す名前の、古いものを片付ける。同じ名前が無いものを渡されたら、断る（関係ないものを消さないため）。
    1本でも作業中なら、何も片付けずに断る（途中までしか進まない状態にしない）。"""
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    stems = [web_to_pdf.clean_name(str(n)) for n in names[:MAX_URL_FILE]]
    if not stems or any(not st or url_replace_warning(st, inbox, output) is None for st in stems):
        raise ValueError("取り込み直す資料が見つかりません。画面を開き直して、もう一度送ってください")
    info = MONITOR.info()
    busy = [st for st in stems if st in info["working"] or st in info["queued"]]
    if busy:
        raise ValueError(
            f"「{busy[0]}」は Claude が作業中（または順番待ち）なので、取り込み直せません。終わってから、もう一度お試しください"
        )
    for st in stems:
        prepare_replace_stem(st, inbox, output)


class NameTaken(ValueError):
    """同じ名前の資料が、すでにある（画面は、警告を出して、取り込み直すかを聞く）。"""

    def __init__(self, name: str, warning: str):
        super().__init__(f"「{name}」は、すでに取り込み済みか、取り込み待ちです（名前を変えて送ってください）")
        self.name, self.warning = name, warning


def _check_name_free(name: str, inbox: Path, output: Path, replace: bool) -> None:
    """同じ名前があれば、NameTaken。replace=True なら、取り込み直すために、古いものを片付ける。"""
    warning = url_replace_warning(name, inbox, output)
    if warning is None:
        return
    if not replace:
        raise NameTaken(name, warning)
    prepare_replace_stem(name, inbox, output)


def prepare_replace(
    name: str, inbox: Path | None = None, output: Path | None = None, during_import: bool = False
) -> None:
    """PDF の差し替えの準備（下の prepare_replace_stem のあと、inbox の PDF を消す）。"""
    inbox = inbox or start.INBOX
    safe = safe_pdf_name(name)
    prepare_replace_stem(Path(safe).stem, inbox, output, during_import)
    (inbox / safe).unlink(missing_ok=True)
    (inbox / f"{Path(safe).stem}{start.SUPPLEMENTS}").unlink(missing_ok=True)
    (inbox / f"{Path(safe).stem}{start.LINK}").unlink(missing_ok=True)


def prepare_replace_stem(
    stem: str, inbox: Path | None = None, output: Path | None = None, during_import: bool = False
) -> None:
    """取り込み直しの準備: 作業中なら断る。開いている質問の Issue を閉じ、古い作業フォルダを work-reading/replaced/ に移す。"""
    global _issue_cache
    inbox, output = inbox or start.INBOX, output or start.OUTPUT
    info = MONITOR.info()
    if stem in info["working"] or stem in info["queued"]:
        raise ValueError(
            f"「{stem}」は Claude が作業中（または順番待ち）なので、差し替えられません。終わってから、もう一度お試しください"
        )
    if import_running() and not during_import:
        raise ValueError("取り込み中は、差し替えられません。終わってから、もう一度お試しください")
    folder = layout.find_book(output, stem)
    if folder.is_dir():
        number = start.open_issues().get(stem)
        if number is not None:
            require_private()
            issue_io.close_issue(
                number,
                "<!-- replaced -->\n取り込み直されたので、この Issue は閉じます。新しく、質問の Issue を作り直します。",
            )
            _issue_cache = (0.0, {}, "")  # 閉じた Issue を、使い回しの一覧に残さない
        MONITOR.forget(folder / "articles.json")
        REPLACED.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(REPLACED / f"{stem}-{datetime.now():%Y%m%d-%H%M%S}"))
    (inbox / f"{stem}.pdf").unlink(missing_ok=True)
    web_to_pdf.request_path(inbox, stem).unlink(missing_ok=True)


def read_summaries(folder: Path) -> list[dict]:
    """章・記事ごとの日本語の要約（summaries/<ID>.json）。並びは articles.json の順。読めないものは飛ばす。"""
    files = {p.stem: p for p in (folder / "summaries").glob("*.json")}
    if not files:
        return []
    order: list[str] = []
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        order = [a["id"] for a in json.loads((folder / "articles.json").read_text(encoding="utf-8"))["articles"]]
    ids = [i for i in order if i in files] + sorted(i for i in files if i not in order)
    found = []
    for i in ids:
        try:
            d = json.loads(files[i].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("summary"), str) and d["summary"].strip():
            points = d.get("points")
            found.append(
                {
                    "id": i,
                    "title": str(d.get("title") or i),
                    "summary": d["summary"],
                    "points": [str(x) for x in points] if isinstance(points, list) else [],
                    # Issue のコメントと同じ Markdown を、同じ見た目にする（HTML は通さない。markdown_lite を参照）
                    "html": markdown_lite.render(summary_md.with_gist(d)),
                    "points_html": [markdown_lite.render_inline(str(x)) for x in points]
                    if isinstance(points, list)
                    else [],
                }
            )
    return found


def read_references(folder: Path) -> list[dict]:
    """章・記事ごとの参考文献（references/<ID>.json）。`check_links.py` で ok になったリンクだけ（Issue に載せるものと同じ）。
    章の並びは articles.json の順、リンクは年月の新しい順（Issue のコメントと同じ）。リンクが1つも無い章は飛ばす。"""
    files = {p.stem: p for p in (folder / "references").glob("*.json")}
    if not files:
        return []
    order: list[str] = []
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        order = [a["id"] for a in json.loads((folder / "articles.json").read_text(encoding="utf-8"))["articles"]]
    ids = [i for i in order if i in files] + sorted(i for i in files if i not in order)
    source = post_references.source_urls(folder)  # 元の記事は載せない（Issue のコメントと同じ）
    found = []
    for i in ids:
        try:
            d = json.loads(files[i].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        refs = d.get("references") if isinstance(d, dict) else None
        shown, _ = post_references.select_links(
            [r for r in (refs if isinstance(refs, list) else []) if isinstance(r, dict)], source
        )
        links = [
            {
                "title": str(r.get("title") or r["url"]),
                "url": r["url"],
                "kind": post_references.kind_note(r),
                "summary": str(r.get("summary") or ""),
            }
            for r in post_references.newest_first(shown)
        ]
        if links:
            found.append({"id": i, "title": str(d.get("title") or i), "links": links})
    return found


def output_kind(folder: Path) -> str:
    """読み方の「仕上がり」（reading.json の output）。pdf（既定）・issue（サマリーIssueのみ）・both。"""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        kind = json.loads((folder / "reading.json").read_text(encoding="utf-8")).get("output", "pdf")
        if kind in ("issue", "both"):
            return kind
    return "pdf"


def digest_issue(folder: Path) -> int | None:
    """サマリー Issue の番号（digest.py が digest.json に残す）。まだ無ければ None。"""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        n = json.loads((folder / "digest.json").read_text(encoding="utf-8")).get("issue")
        if isinstance(n, int):
            return n
    return None


def source_urls_of(folder: Path) -> list[str]:
    """Web ページ・動画の資料の、対象の URL（まとめた資料は、すべて）。http(s) だけ。PDF の資料は空。"""
    src = layout.source_of(folder)
    raw = src.get("urls") if isinstance(src.get("urls"), list) else [src.get("url")]
    return [u for u in raw if isinstance(u, str) and u.startswith(("http://", "https://"))]


def digest_url(folder: Path, repo_url: str) -> str | None:
    """サマリー Issue の URL。別のリポジトリ（digest.json の repo）にあるときは、そちら。古いものは、質問の Issue と同じ場所。"""
    n = digest_issue(folder)
    if not n:
        return None
    with contextlib.suppress(OSError, ValueError, AttributeError):
        repo = json.loads((folder / "digest.json").read_text(encoding="utf-8")).get("repo")
        if isinstance(repo, str) and repo_guard.REPO_PATTERN.fullmatch(repo):
            return f"https://github.com/{repo}/issues/{n}"
    return f"{repo_url}/issues/{n}" if repo_url else None


ARCHIVED_DETAIL = (
    "この資料の作業データは、残っていません（保存期間を過ぎたなど）。要約と参考文献は、「サマリー Issue」から読めます"
)
_digest_cache: tuple[float, list[dict], bool] | None = (
    None  # (次に取り直す時刻, サマリー Issue, 直近の取得が失敗したか)
)
_digest_lock = threading.Lock()  # 一覧の取得は、同時に1つだけ
_digest_local = threading.local()  # このスレッドが、手元の古い一覧でよいか（stale_digests）
_digest_gen = 0  # 画面の操作で一覧を直した・捨てた回数。取得中に変わったら、取れた一覧を使わない
_digest_file: Path | None = None  # 一覧を、次に立ち上げたときのために残す場所。main が決める（None なら残さない）
_digest_file_lock = threading.Lock()  # 書き込みは、同時に1つだけ


def _load_digests() -> None:
    """前回の一覧を読む。立ち上げた直後も、GitHub を待たずに画面を出すため。期限は切れた扱いで、すぐ裏で取り直す。"""
    global _digest_cache
    if _digest_file is None:
        return
    with contextlib.suppress(OSError, ValueError):
        issues = json.loads(_digest_file.read_text(encoding="utf-8"))
        if isinstance(issues, list) and all(
            isinstance(i, dict) and {"url", "number", "title"} <= i.keys() for i in issues
        ):
            _digest_cache = (0.0, issues, False)


def _save_digests() -> None:
    """手元の一覧を残す。残せなくても、画面は動く（次に立ち上げたとき、待つだけ）。"""
    if _digest_file is None or _digest_cache is None:
        return
    with _digest_file_lock, contextlib.suppress(OSError):
        tmp = _digest_file.with_suffix(".tmp")  # 書いている途中で止まっても、前の一覧を壊さない
        tmp.write_text(json.dumps(_digest_cache[1], ensure_ascii=False), encoding="utf-8")
        tmp.replace(_digest_file)


@contextlib.contextmanager
def stale_digests():
    """この中（画面に出すだけの処理。関数の飾りとしても使う）では、サマリー Issue の一覧の取り直しを待たない。"""
    before = getattr(_digest_local, "stale_ok", False)
    _digest_local.stale_ok = True
    try:
        yield
    finally:
        _digest_local.stale_ok = before


def digest_issues() -> tuple[list[dict], bool]:
    """サマリー Issue の一覧と、取得に失敗したか。gh を呼ぶので 5分は使い回す（失敗は 20秒。前に取れた一覧は残す）。

    取得は、件数が多いと十数秒かかる。画面に出すだけの処理（stale_digests の中）では、期限が切れていても手元の一覧をすぐ返し、
    裏で取り直す（画面の時間切れを超えて「読み込めませんでした」になるのを防ぐ）。クラウドは、リクエストの外で
    CPU が止まるので、待って取る。見るのは、設定の作成先と、各資料の digest.json に記録したリポジトリ。
    """
    cache = _digest_cache
    if cache is not None and time.monotonic() < cache[0]:
        return cache[1], cache[2]
    if getattr(_digest_local, "stale_ok", False) and cache is not None and not repo_guard.is_remote():
        if _digest_lock.acquire(blocking=False):  # 取り直しは、同時に1つだけ
            threading.Thread(target=_refresh_digests, daemon=True, name="digests").start()
        return cache[1], cache[2]
    with _digest_lock:
        if _digest_cache is None or time.monotonic() >= _digest_cache[0]:
            _fetch_digests()
    return _digest_cache[1], _digest_cache[2]


def _fetch_digests() -> None:
    """一覧を取り直す（_digest_lock を持って呼ぶ）。"""
    global _digest_cache
    gen, now = _digest_gen, time.monotonic()
    try:
        primary = repo_guard.digest_repo() or os.environ.get("GH_REPO")
        saved = {digest.saved_repo(f) for f in layout.book_folders(start.OUTPUT)}
        known = _digest_cache[1] if _digest_cache else []  # 変わっていない Issue は、コメントを取り直さない
        repos = [primary, *sorted(saved - {None, primary})]
        found = {i["url"]: i for repo in repos for i in digest.list_issues(repo, known)}
        fresh = (now + 300, list(found.values()), False)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        fresh = (now + 20, _digest_cache[1] if _digest_cache else [], True)
    if gen != _digest_gen:  # 取得中に画面の操作があった: 取れた一覧は古いかもしれないので、次の機会に取り直す
        fresh = (0.0, *(_digest_cache or fresh)[1:])
    _digest_cache = fresh
    if not fresh[2]:  # 取れなかったときは、前に残した一覧のまま
        _save_digests()


def _refresh_digests() -> None:
    """裏の取り直し（digest_issues が取った _digest_lock を、ここで放す）。中身が変わったら、画面へ知らせる。"""
    before = _digest_cache
    try:
        _fetch_digests()
    finally:
        _digest_lock.release()
    if before and _digest_cache and before[1:] != _digest_cache[1:]:
        live.broadcast()


def _patch_digests(change) -> None:
    """画面の操作の結果を、次の取り直しを待たず、手元の一覧にすぐ反映する。"""
    global _digest_cache, _digest_gen
    _digest_gen += 1
    if _digest_cache:
        until, issues, error = _digest_cache
        _digest_cache = (until, [change(i) for i in issues], error)
        _save_digests()


def warm_digests() -> None:
    """立ち上げたとき、一覧を取り始める。前回の一覧があれば、変わったところを画面へ知らせる（stale_digests の裏の取り直し）。"""
    with stale_digests():
        digest_issues()


def issue_title(url: str) -> str:
    """サマリー Issue の今の題（「（summary）」は外す）。GitHub で直されたら、画面の見出しも合わせる。分からなければ空。"""
    title = next((i["title"] for i in digest_issues()[0] if i["url"] == url), "")
    return issue_io.digest_name(title).strip()


def result_files(folder: Path) -> dict:
    """仕上がった資料の成果物（マーカー付き PDF の一覧・zip・完了と期限の日時）。「サマリーIssueのみ」は、その印だけ。"""
    if output_kind(folder) == "issue":
        return {"output": "issue"}  # PDF は作らない。成果は、サマリー Issue
    marked = marked_pdfs(folder)
    stats = [(p, p.stat()) for p in marked]
    found: dict = {
        "files": [
            {"name": p.name, "url": f"/files/{quote(folder.name)}/{quote(p.name)}", "size": st.st_size}
            for p, st in stats
        ]
    }
    if len(marked) >= 2:
        found["zip"] = {
            "name": f"{folder.name}_マーカー付き.zip",
            "url": f"/zip/{quote(folder.name)}",
            "count": len(marked),
            "size": sum(st.st_size for _, st in stats),
        }
    days = retention_days()
    if days:  # 保存期間がある（クラウド）。PDF が無ければ、期間を過ぎて消えたもの
        found["retention_days"] = days
    if stats:
        found["done_at"] = _iso(max(st.st_mtime for _, st in stats))
        if days:  # 古いものから消える。いちばん早く消えるのは、いちばん古い PDF
            found["expires_at"] = _iso(min(st.st_mtime for _, st in stats) + days * 86400)
    return found


def archived_books(shown: set[str]) -> tuple[list[dict], bool]:
    """作業フォルダが無くなった資料の、「よむ」のカード（サマリー Issue への入口だけ）。shown は、一覧にある資料の URL。

    クラウドは、保存期間を過ぎると作業フォルダの記録も消える。成果のサマリー Issue は GitHub に残るので、そこから作る。
    """
    issues, failed = digest_issues()
    books = []
    for i in issues:
        if i["url"] in shown:
            continue
        books.append(
            {
                "name": f"サマリー Issue #{i['number']}",  # 作業フォルダの名前の代わり（一覧の中で重ならない）
                "title": issue_io.digest_name(i["title"]),
                "label": "完了",
                "detail": ARCHIVED_DETAIL,
                "output": "issue",  # この画面から取れる PDF は無い
                "source": layout.LABELS[digest.body_kind(i.get("body") or "")],
                "digest_url": i["url"],
                "answered_at": _iso(datetime.fromisoformat(i["createdAt"]).timestamp()),  # 「よむ」の並び順
                "working": False,
                "stoppable": False,
            }
        )
    return books, failed


def issue_states() -> tuple[dict[str, str], bool]:
    """サマリー Issue の URL ごとの状態（open / closed）と、一覧の取得に失敗したか。"""
    issues, failed = digest_issues()
    return {i["url"]: str(i["state"]).lower() for i in issues if i.get("state")}, failed


def _state_target(name: str) -> tuple[int, str | None]:
    """画面の資料の名前から、サマリー Issue の番号とリポジトリ。画面から番号や URL は受け取らない（ほかの Issue を触らないため）。"""
    if m := re.fullmatch(r"サマリー Issue #(\d+)", name):  # 作業データが消えた資料（archived_books）
        for i in digest_issues()[0]:
            if i["number"] == int(m[1]):
                repo, number = digest.parse_issue_url(i["url"])
                return number, repo
    else:
        folder = layout.find_book(start.OUTPUT, check_name(name))
        if folder.is_dir() and (target := _digest_target(folder)):
            return target
    raise ValueError("サマリー Issue が見つかりません")


def set_issue_state(names: object, state: str) -> dict:
    """サマリー Issue を閉じる（state="closed"）・再オープンする（"open"）。一部が失敗しても、残りは続ける。削除はしない。"""
    if state not in ("open", "closed"):
        raise ValueError("指定が正しくありません")
    if not isinstance(names, list) or not 0 < len(names) <= MAX_STATE_NAMES:
        raise ValueError(f"資料は、1件から{MAX_STATE_NAMES}件まで選んでください")
    verb = "close" if state == "closed" else "reopen"
    done: list[str] = []
    failed: list[str] = []
    changed: set[str] = set()
    for name in map(str, names):
        try:
            number, repo = _state_target(name)
            subprocess.run(
                ["gh", "issue", verb, str(number), *post_references.repo_flag(repo)],
                capture_output=True,
                check=True,
                timeout=30,
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            failed.append(name)
            continue
        done.append(name)
        changed.add(f"/{repo}/issues/{number}" if repo else f"/issues/{number}")
    if changed:
        _patch_digests(lambda i: {**i, "state": state.upper()} if i["url"].endswith(tuple(changed)) else i)
    return {"ok": True, "done": done, "failed": failed}


def references_detail(folder: Path) -> str:
    """参考文献の工程（リンクの確認・投稿）の説明。確認済みのリンクの数が分かれば添える。"""
    total = checked = 0
    for path in (folder / "references").glob("*.json"):
        try:
            links = json.loads(path.read_text(encoding="utf-8")).get("references", [])
        except (OSError, ValueError):
            continue
        total += len(links)
        checked += sum(1 for link in links if isinstance(link, dict) and link.get("status"))
    done = "重要箇所は選び終わりました" if output_kind(folder) == "issue" else "マーカー付きPDFはできています"
    head = f"{done}。いま、参考文献のリンクを確認して、Issue に投稿しています"
    return f"{head}（確認済み {checked}/{total}本）" if total else head


FINISHING_UP = "仕上げ中"  # 「作業中」のうち、重要箇所を選び終わって PDF を作っているところ
PLANNING_DETAIL = "章の分け方の案と質問を用意しています（数分かかります）"


def book_status(folder: Path, has_open_issue: bool = False) -> tuple[str, str]:
    """作業フォルダのファイルから分かる進み具合を (ラベル, 詳細) で返す。回答待ちになるのは、質問の Issue が開いているものだけ。

    Claude が動いているか・中断したかは見ない。それも合わせた、画面に出す状態は book_state_of が決める。
    """
    plan = folder / "articles.json"
    if not plan.is_file():
        return "分け方の案を作成中", PLANNING_DETAIL
    data = layout.read_plan(plan)
    targets = [a for a in data.get("articles", []) if a.get("target")]
    if not data.get("split", {}).get("approved") and has_open_issue:
        return (
            "回答待ち",
            "下で答えて、「回答を確定して作業を始める」を押してください。",
        )
    if not targets:
        return "未着手", "対象の記事がまだ決まっていません"
    done = sum(1 for a in targets if (folder / "highlights" / f"{a['id']}.json").is_file())
    if output_kind(folder) == "issue":  # サマリーIssueのみ: PDF は作らない。サマリー Issue ができたら完了
        if done == len(targets) and digest_issue(folder):
            return "完了", ""
        if done == len(targets):
            return "作業中", "重要箇所は選び終わりました。いま、サマリー Issue にまとめています"
        return "作業中", f"重要箇所の選定: {done}/{len(targets)}件（Claude が進めています）"
    marked = list((folder / "マーカー付き").glob("*.pdf")) if (folder / "マーカー付き").is_dir() else []
    if done == len(targets) and len(marked) >= len(targets):
        # 件数は、成果物の見出しに出る。保存先のフォルダは出さない（画面にフォルダ構造を見せない。AGENTS.md）
        return "完了", ""
    if done == len(targets):
        return (
            FINISHING_UP,
            f"重要箇所は選び終わりました。このあと PDF を作ります（PDF {len(marked)}/{len(targets)}件）",
        )
    return "作業中", f"重要箇所の選定: {done}/{len(targets)}件（Claude が進めています）"


def book_state_of(
    folder: Path, info: dict, has_open_issue: bool | None = None, progress: str | None = None
) -> tuple[State, Facts]:
    """資料の、いまの状態と、判定の材料。info は MONITOR.info()、progress は book_status のラベル（読み直さないため）。

    has_open_issue を省くと（操作の直前）、質問の Issue は開いているものとして見る（番号は、呼ぶ側が issue_number で確かめる）。
    案づくりが終わっていない資料だけは、Issue の一覧で確かめる。
    """
    unfinished = (folder / PENDING_PLAN_MARK).is_file() and not approved_of(folder)
    if has_open_issue is None:
        has_open_issue = not unfinished or folder.name in issues_info()[0]
    if progress is None:
        progress = book_status(folder, has_open_issue)[0]
    name = folder.name
    running = (info.get("kinds") or {}).get(name, "work") if name in info["working"] else ""
    has_plan = progress != LABEL[State.PLANNING]
    halfway = progress in (LABEL[State.WORKING], FINISHING_UP)
    facts = Facts(
        has_plan=has_plan,
        # 反映済みかが結果を左右するのは、回答待ちと、動いている間だけ。それ以外は読まない（一覧は全件を回るため）
        approved=progress != LABEL[State.ASKING] and (not running or approved_of(folder)),
        has_issue=has_open_issue,
        unfinished_plan=unfinished,
        has_targets=progress != LABEL[State.UNSTARTED],
        complete=progress == LABEL[State.DONE],
        running=running,
        stopped=stopped_stage(folder),
        queued=name in info["queued"],
        waiting=name in info.get("waiting", ()),
        importing=(not has_plan or unfinished) and _may_be_planning(folder),
        resume_requested=halfway and not running and run_state.resume_requested(folder),
    )
    return book_state.classify(facts), facts


def _may_be_planning(folder: Path) -> bool:
    """案づくりが終わっていない資料で、案づくりが動いている（または、動き出すところ・リモートで分からない）か。"""
    if (folder / PENDING_PLAN_MARK).is_file():  # 始めたあとは、claude-planning の印で分かる（終われば start.py が消す）
        return (folder / PLANNING_MARK).is_file() and (repo_guard.is_remote() or import_running())
    if repo_guard.is_remote():
        return True  # 取り込みの Job の状況を取れないことがある。止まったと決めつけない
    if import_running() and (folder / PLANNING_MARK).is_file():
        return True
    try:
        return time.time() - folder.stat().st_mtime < STALL_GRACE
    except OSError:
        return True


def stoppable(folder: Path, state: State, facts: Facts) -> bool:
    """「作業を中断」を受けられるか。止める相手（動いている Claude・順番待ち）がいるときだけ。"""
    if not book_state.allowed(state, Op.STOP):
        return False
    return import_running() if state is State.PLANNING else bool(facts.running) or facts.queued


_issue_cache: tuple[float, dict[str, int], str] = (0.0, {}, "")


def drop_issue_cache() -> None:
    """Issue 一覧の使い回しを捨てる（作業が終わった知らせのあと、すぐ最新を見せるため）。"""
    global _issue_cache, _digest_cache, _digest_gen
    _issue_cache = (0.0, {}, "")
    _digest_gen += 1
    if _digest_cache:  # できたばかりのサマリー Issue も取り直す（前の一覧は、取れなかったときのために残す）
        _digest_cache = (0.0, *_digest_cache[1:])


def issues_info() -> tuple[dict[str, int], str]:
    """開いている質問の Issue と、リポジトリの URL。gh を呼ぶので、20秒は使い回す。"""
    global _issue_cache
    now = time.monotonic()
    if now - _issue_cache[0] > 20:
        try:
            url = subprocess.run(
                ["gh", "repo", "view", *repo_guard.repo_arg(), "--json", "url", "-q", ".url"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
                timeout=30,  # gh が固まっても、状況の表示を止めない
            ).stdout.strip()
            _issue_cache = (now, start.open_issues(), url)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            _issue_cache = (now, {}, "")
    return _issue_cache[1], _issue_cache[2]


MAX_STATE_NAMES = 100  # 一度に閉じる・再オープンする資料の上限
STALL_GRACE = (
    60  # 受け取ってから、取り込みが動き出すまで待つ秒数（これを過ぎても動いていなければ、止まっているとみなす）
)
QUEUED_DETAIL = "順番待ちです。ほかの資料の案ができ次第、始めます"
STALLED_DETAIL = (
    "取り込みの処理が止まっています（画面のサーバーを立て直したときなどに起こります）。"
    "「取り込みを再開」を押すと、続きから始めます"
)


def import_stalled(path: Path, running: bool, now: float | None = None) -> dict:
    """inbox に受け取ったものがあるのに、取り込みが動いていないとき、画面に出す印を返す（動いているなら空）。

    止まったままなのに「取り込み中」の回る印を出し続けると、待っても進まないことに気づけない。
    """
    if running:
        return {}
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
    except OSError:
        return {}
    return {"stalled": True, "detail": STALLED_DETAIL} if age > STALL_GRACE else {}


@stale_digests()
def status_payload(output: Path | None = None, inbox: Path | None = None) -> dict:  # noqa: C901
    output, inbox = output or start.OUTPUT, inbox or start.INBOX
    with contextlib.suppress(OSError):
        layout.migrate(output)  # 古い置き場所（output/pdf/<名前>/）が残っていれば、出どころごとのフォルダへ移す
    issues, repo_url = issues_info()
    books = []
    info = MONITOR.info()
    working, queued = info["working"], info["queued"]
    waiting = [p.stem for p in start.inbox_pdfs(inbox)]
    pending_note = cancel_pending_note()
    running = import_running()
    # 案づくりの枠が埋まっていれば、inbox にあるものは順番待ち
    queue = (
        {"queued": True, "detail": QUEUED_DETAIL}
        if running and sum((f / PLANNING_MARK).is_file() for f in layout.book_folders(output)) >= MONITOR.max_running
        else {}
    )
    for path in start.inbox_pdfs(inbox):
        books.append(
            {
                "name": path.stem,
                "label": IMPORTING,
                "detail": "PDF を受け取りました。このあと、章の分け方の案づくりに進みます",
                "cancelable": True,
                "cancel_label": PENDING_CANCEL_LABEL,
                "cancel_note": pending_note,
                "cancel_api": "/api/cancel-pending",
                **queue,
                **import_stalled(path, running),
            }
        )
    for path in web_to_pdf.pending_requests(inbox):
        name = web_to_pdf.request_name(path)
        waiting.append(name)
        books.append(
            {
                "name": name,
                "label": IMPORTING,
                "detail": PENDING_DETAIL[(kind := web_to_pdf.request_kind(path))],
                "cancelable": True,
                "cancel_label": PENDING_CANCEL_LABEL,
                "cancel_note": TEXT_CANCEL_NOTE if kind == "text" else pending_note,
                "cancel_api": "/api/cancel-pending",
                **queue,
                **import_stalled(path, running),
            }
        )
    for name, error, failed_at in web_to_pdf.failed_requests(inbox):
        when = datetime.fromisoformat(failed_at).strftime("%m/%d %H:%M")
        mark = inbox / web_to_pdf.FAILED / f"{name}{web_to_pdf.SUFFIX}"
        what = FAILED_WHAT[web_to_pdf.request_kind(mark)]
        try:
            data = json.loads(mark.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        urls = [
            u for u in (data.get("urls") or [data.get("url")]) if isinstance(u, str) and u
        ]  # どの URL か（複数の URL を送ったとき、見分けるため）
        books.append(
            {
                "name": name,
                "label": "変換できません",
                "failure": {"what": what, "reason": error, "when": when, "urls": urls},  # 画面は、行を分けて出す
                "cancelable": True,
                "cancel_label": "表示を消す",
                "cancel_note": "この失敗の表示だけを消します。ほかに消えるものはありません。",
                "cancel_api": "/api/dismiss-failed",
            }
        )
    visit_counts = visits.load(output)
    for folder in layout.book_folders(output):
        # PDF が無いのは、まだ取り込み前か、「サマリーIssueのみ」で仕上げて PDF を消したあと（後者は、一覧に出す）
        finished_issue_only = output_kind(folder) == "issue" and bool(digest_issue(folder))
        if not (any(folder.glob("*.pdf")) or finished_issue_only) or folder.name in waiting:
            continue
        label, detail = book_status(folder, folder.name in issues)
        if (
            label == "未着手"
            and repo_url  # gh が使えたときだけ（失敗で Issue が空に見えるときは、隠さない）
            and folder.name not in issues
            and folder.name not in working
            and folder.name not in queued
            and not (folder / PENDING_PLAN_MARK).is_file()  # 案づくりが途中で落ちたものは、「中断」で出す
            and not import_running()
        ):
            continue  # 質問の Issue が閉じてあり、対象も決まっていない本は、取り扱わないと決めたもの。表示しない
        state, facts = book_state_of(folder, info, folder.name in issues, label)
        requested = (
            state is State.WORKING and not facts.running
        )  # 「再開」を Job に頼んで、起動を待っている（リモートだけ）
        if state is not State.WORKING or label != FINISHING_UP:
            label = LABEL[state]
        if state is State.FINISHING:
            # PDF はできているが、参考文献（リンクの確認・投稿）と Issue を閉じる作業が、このあとにある。終わるまで「完了」にしない
            detail = references_detail(folder)
        elif state is State.PLANNING:
            detail = PLANNING_DETAIL
        elif state is State.STOPPED:
            detail = STOPPED_TEXT.get(book_state.stop_stage(facts), STOPPED_TEXT["work"])
        elif requested:
            label, detail = LABEL[state], "再開を依頼しました。まもなく始まります（数分かかることがあります）"
        elif state is State.WORKING and not facts.approved:
            detail = "回答を確認しました。作業を始めるところです"
        elif state is State.QUESTION:
            detail = "Claude から質問があります。返事をしてください"
        elif state is State.QUEUED:
            detail = (
                f"ほかの資料の作業が終わり次第、自動で始めます（同時に進められるのは{MONITOR.max_running}件までです）"
            )
        elif state is State.REVIEWING:
            detail = "Claude が、「分け方を変えたい」の内容を確かめています"
        item: dict = {
            "name": folder.name,
            "label": label,
            "detail": detail,
            "working": folder.name in working or folder.name in queued or requested,  # 進みのバーを出し、自動で更新する
            "stoppable": stoppable(folder, state, facts),
            "notice": "",
            "source": layout.LABELS[layout.book_kind(folder)],  # 出どころ（PDF / URL / 動画）。カードの名前の横に出す
        }
        item["visits"] = visit_counts.get(
            folder.name, 0
        )  # 詳細ページを開いた回数（0回も出す）。出どころのバッジの右に出す
        if title := digest.saved_title(folder):
            item["title"] = (
                title  # 回答のときに付けたタイトル。カードの見出しに出す（名前は、資料を探す鍵なので、そのまま）
            )
        if (
            book_state.allowed(state, Op.REOPEN)
            and state is not State.FINISHING
            and folder.name in issues
            and approved_of(folder)
        ):
            item["reopenable"] = True  # 回答を選び直す段階まで戻れる（質問の Issue が開いていて、回答を反映済みのとき）
        if urls := source_urls_of(folder):
            item["urls"] = urls  # 対象の URL（Web ページ・動画）。複数あれば、すべて
        if folder.name in queued:
            item["stop_label"] = (
                "順番待ちをやめる"  # まだ作業は始まっていない。「作業を中断」だと、動いているものを止めるように読める
            )
        used = usage.summarize(folder)
        if used:
            item["usage"] = used
        if label == "完了" and (answered := answered_at(folder)):
            item["answered_at"] = answered  # 「よむ」の並び順（答えた順の新しい順）。PDF の有無によらない
        if label == "完了" and (summaries := read_summaries(folder)):
            item["summaries"] = summaries
        if label == "完了" and (refs := read_references(folder)):
            item["references"] = refs
        if label == "完了" and chat.available(folder):
            item["chat"] = (
                True  # 「よむ」のタイトルを、詳細を確認するページ（要約と「質問して確かめる」）へのリンクにする
            )
        if label == "完了":
            item.update(result_files(folder))
        if label == "完了" and (url := digest_url(folder, repo_url)):
            item["digest_url"] = url  # PDF も作る仕上がり（両方）でも、一覧からすぐ開けるように
            if title := issue_title(url):
                item["title"] = title
        if book_state.allowed(state, Op.CANCEL):
            # 取りやめは、回答待ちのほか、中断した資料にも出す（やめたい資料が「中断」のまま残り続けないように）
            item["cancelable"] = True
            item["cancel_note"] = cancel_note(issues.get(folder.name))
        if folder.name in issues and repo_url:
            item.update(issue=issues[folder.name], issue_url=f"{repo_url}/issues/{issues[folder.name]}")
        books.append(item)
    archive_error = False
    if retention_days():  # 保存期間がある（クラウド）。ローカルは作業フォルダが消えないので、足さない
        shown = {digest_url(layout.find_book(output, b["name"]), repo_url) for b in books}
        archived, archive_error = archived_books(shown)
        books += archived
    state_error = False
    if with_issue := [b for b in books if b["label"] == "完了" and b.get("digest_url")]:
        states, failed = issue_states()
        for b in with_issue:
            if state := states.get(b["digest_url"]):
                b["issue_state"] = state  # 「よむ」で、閉じる・再オープンを出す
        notes = {i["url"]: i.get("chat_notes", 0) for i in digest_issues()[0]}
        for b in with_issue:
            b["notes"] = notes.get(b["digest_url"], 0)  # チャットで残したコメントの数（アクセスの右に出す）
        state_error = failed and any("issue_state" not in b for b in with_issue)
        issues = digest_issues()[0]
        by_url = {b["digest_url"]: {"name": b["name"], "title": b.get("title") or b["name"]} for b in with_issue}
        for b in with_issue:  # 続きの資料: 親子は GitHub が正（よむの一覧は、親へのリンクと、続きの件数だけを見せる）
            fam = continuation.family(issues, b["digest_url"], by_url)
            if fam["parent"]:
                b["parent"] = fam["parent"]
            if fam["children"]:
                b["children"] = len(fam["children"])
    order = {
        IMPORTING: 0,
        "変換できません": 0,
        "分け方の案を作成中": 1,
        "回答待ち": 2,
        "順番待ち": 2,
        "質問あり": 2,
        "分け方を確認中": 3,
        "作業中": 3,
        "仕上げ中": 4,
        "参考文献を確認中": 4,
        "完了": 5,
        "中断": 4,
        "未着手": 6,
    }
    done = {b["name"] for b in books if b["label"] == "完了"}
    return {
        "books": sorted(books, key=lambda b: (order.get(b["label"], 9), b["name"])),
        "pins": pins.names(output, done),  # 「よむ」のピン止め（付けた順）。消えた資料・完了でない資料は出さない
        "repo_url": repo_url,
        "monitor": MONITOR.info(),
        **({"boot": BOOT_ID} if DEV else {}),  # 開発用: 立ち上げ直したら、画面が気づいて読み込み直す
        **({"archive_error": True} if archive_error else {}),
        **({"state_error": True} if state_error else {}),
    }


STOPPED_TEXT = {
    "work": "作業を中断しました。「再開」で、続きから進めます（途中まで選んだ重要箇所は残っています）",
    "halted": "Claude は動いていません（途中で止まりました）。「再開」で、続きから進めます（途中まで選んだ重要箇所は残っています）",
    "change": "内容の確認を中断しました。「再開」で、もう一度確かめます",
    "queued": "順番待ちを中断しました。「再開」で、もう一度確かめます",
    "plan": "章の分け方の案づくりを中断しました。「再開」で、最初から作り直します",
}


CANCEL_COMMENT = "<!-- cancelled -->\nユーザーの指示により、作成なしで閉じます。"


def cancel_note(number: int | str | None = None) -> str:
    """「取りやめる」を押すと何が起きるか（画面に出す）。質問の Issue がまだ無い資料（章の分け方の案づくりを中断したもの）は、Issue の話を省く。"""
    closing = f"質問（Issue #{number}）を閉じ、" if number else ""
    if repo_guard.is_remote():
        return f"{closing}送った PDF と作業フォルダを削除します。"
    return f"{closing}作業フォルダを退避します（元の PDF は消しません）。"


IMPORTING = "取り込み中"  # 画面の状況名（inbox にあり、分割案づくりの前のもの）
PENDING_CANCEL_LABEL = "取りやめる"
TEXT_CANCEL_NOTE = "この取り込みをやめ、送った本文を削除します（本文は残りません）。質問は作られません。"
# 変換待ちの印の種類（web_to_pdf.request_kind）ごとの、画面の説明
PENDING_DETAIL = {
    "web": "Web ページです。PDF に変換してから、章の分け方の案づくりに進みます",
    "video": "YouTube の動画です。字幕を取り出してから、質問の用意に進みます",
    "text": "テキストです。取り込んでから、章の分け方の案づくりに進みます",
}
FAILED_WHAT = {
    "web": "Web ページを PDF に変換できませんでした",
    "video": "動画の字幕を取り込めませんでした",
    "text": "テキストを取り込めませんでした",
}


def cancel_pending_note() -> str:
    """取り込み待ちを「取りやめる」と何が起きるか（画面に出す）。Issue はまだ無いので、閉じるものはない。"""
    if repo_guard.is_remote():
        return (
            "この取り込みをやめ、送った PDF（Web ページ・動画なら、受け付けた URL）を削除します。質問は作られません。"
        )
    return "この取り込みをやめます。質問は作られません。PDF は消えません。"


def cancel_pending(name: str, output: Path | None = None, inbox: Path | None = None) -> dict:
    """取り込み待ち（inbox の PDF、または Web ページ・動画・テキストの印）を取りやめる。

    Issue も、PDF を移した作業フォルダも、まだ無いものだけが対象。あれば断る（Issue と保存物が食い違うので、
    それは cancel_book の仕事）。順番待ち・変換中のものは、取り込みが動いていても取りやめられる
    （変換中なら、convert_pending が結果を捨てる）。URL などは、PDF にした時点で、出どころの記録だけの
    作業フォルダができるので、一緒に消す（残すと、同じ名前で送り直せない）。
    クラウドは PDF を削除する（元は手元にある）。ローカルは、元の PDF がここにしか無いので work-reading/cancelled/ へ移す。
    """
    output, inbox = output or start.OUTPUT, inbox or start.INBOX
    name = check_name(name)
    pdf, mark = inbox / f"{name}.pdf", web_to_pdf.request_path(inbox, name)
    if not pdf.is_file() and not mark.is_file():
        raise ValueError("取り込み待ちが見つかりません（すでに取り込みが始まっていませんか）")
    folders = [output / kind / name for kind in layout.KINDS if (output / kind / name).exists()]
    started = any((f / "articles.json").is_file() or any(f.glob("*.pdf")) for f in folders)
    if started or name in issues_info()[0]:
        raise ValueError("すでに作業が始まっています。取りやめは、「こたえる」から行ってください")
    if pdf.is_file():
        try:
            if repo_guard.is_remote():
                pdf.unlink()
                where = "PDF を削除しました"
            else:
                dest = CANCELLED / f"{name}-{datetime.now():%Y%m%d-%H%M%S}"
                dest.mkdir(parents=True, exist_ok=True)
                shutil.move(str(pdf), str(dest / pdf.name))
                where = "PDF を退避しました"
        except FileNotFoundError:  # ちょうど、取り込みが拾ったところ
            raise ValueError("ちょうど案づくりが始まりました。「作業を中断」してから、取りやめてください") from None
    else:
        where = (
            "送った本文を取り消しました"
            if web_to_pdf.request_kind(mark) == "text"
            else "受け付けた URL を取り消しました"
        )
    (inbox / f"{name}{start.SUPPLEMENTS}").unlink(missing_ok=True)  # PDF に添えた参考資料の URL も
    (inbox / f"{name}{start.LINK}").unlink(missing_ok=True)  # つなぎ先も
    mark.unlink(missing_ok=True)  # PDF と URL の印が同じ名前で並んでいても、両方片づける
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)
    return {"ok": True, "message": f"「{name}」の取り込み待ちを取りやめました（{where}）"}


def dismiss_failed(name: str, inbox: Path | None = None) -> dict:
    """変換できなかった Web ページの表示（inbox/.failed/ の印）を消す。ほかに残るもの（Issue・作業フォルダ）は無い。"""
    inbox = inbox or start.INBOX
    mark = inbox / web_to_pdf.FAILED / f"{check_name(name)}{web_to_pdf.SUFFIX}"
    if not mark.is_file():
        raise ValueError("失敗の表示が見つかりません（すでに消えていませんか）")
    mark.unlink()
    return {"ok": True, "message": f"「{name}」の失敗の表示を消しました"}


def cancel_book(name: str, output: Path | None = None, inbox: Path | None = None) -> dict:
    """回答待ち、または中断した本を取りやめる。Issue に「作成なし」と書いて閉じ、保存してある PDF などを片づける。

    クラウドは、アップロードした PDF と作業フォルダを削除する（元の PDF は、手元にある）。
    ローカルは、元の PDF がこのフォルダにしか無いので、消さずに work-reading/cancelled/ へ移す。
    Claude が動いている（順番待ちを含む）本は、断る（先に「中断」する）。作業が始まって、いまも動いている本は、取りやめられない。
    """
    global _issue_cache
    output, inbox = output or start.OUTPUT, inbox or start.INBOX
    folder = layout.find_book(output, check_name(name))
    plan_path = folder / "articles.json"
    if not folder.is_dir():
        raise ValueError("資料が見つかりません")
    info = MONITOR.info()
    if name in info["working"] or name in info["queued"]:
        raise ValueError(
            "Claude が動いている（または順番待ちの）ので、取りやめられません。先に「作業を中断」してください"
        )
    state, facts = book_state_of(folder, info)  # 質問の Issue の番号は、下の issue_number が確かめる
    if state is State.PLANNING:
        raise ValueError("章の分け方の案を作っているところなので、取りやめられません。先に「作業を中断」してください")
    if not book_state.allowed(state, Op.CANCEL):
        raise ValueError(
            "回答はすでに確定して、作業を始めています。取りやめは、回答待ちか、中断しているときだけできます"
        )
    try:
        number: int | None = issue_number(name)
    except IssueGone:
        if book_state.stop_stage(facts) != "plan":  # 章の分け方の案づくりの中断だけは、質問の Issue がまだ無くてよい
            raise
        number = None
    if number is not None:
        require_private()
        issue_io.close_issue(
            number, CANCEL_COMMENT, reason="not planned"
        )  # 先に閉じる（見張りが、この本を拾わないように）
        if continuation.read(folder):  # 続きの資料: 親の子の一覧に、やめたものが残らないようにする
            continuation.detach(number)
    _issue_cache = (0.0, {}, "")
    MONITOR.forget(plan_path)
    closed = f"質問（Issue #{number}）を閉じ、" if number is not None else ""
    if repo_guard.is_remote():
        shutil.rmtree(folder, ignore_errors=True)
        (inbox / f"{name}.pdf").unlink(missing_ok=True)
        message = f"「{name}」を取りやめました（{closed}PDF と作業フォルダを削除しました）"
    else:
        CANCELLED.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(CANCELLED / f"{name}-{datetime.now():%Y%m%d-%H%M%S}"))
        message = f"「{name}」を取りやめました（{closed}作業フォルダを退避しました）"
    return {"ok": True, "message": message}


def approved_of(folder: Path) -> bool:
    """回答を反映済みか（articles.json の split.approved が空でない）。"""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        plan = layout.read_plan(folder / "articles.json")
        return bool(plan.get("split", {}).get("approved"))
    return False


def reopen_answers(name: str, output: Path | None = None) -> dict:
    """画面の「回答を選び直す」。作業を止め、「作業開始OK」を外し、回答待ちに戻す。
    途中まで選んだ重要箇所などは残す（もう一度確定すると、続きから進める）。質問の Issue は開いたまま。"""
    folder = layout.find_book(output or start.OUTPUT, name)
    plan_path = folder / "articles.json"
    if not plan_path.is_file():
        raise ValueError("資料が見つかりません")
    if not approved_of(folder):
        raise ValueError("まだ回答を確定していません（回答待ちのままです）")
    number = issue_number(name)
    require_private()
    info = MONITOR.info()
    if name in info["working"] or name in info["queued"]:
        MONITOR.interrupt(plan_path)
    (folder / STOP_MARK).unlink(missing_ok=True)
    body = issue_io.view(number)["body"]
    _, start_item = split_start(issue_io.form(body))
    if start_item and start_item["checked"]:
        issue_io.edit_body(number, issue_io.toggle(body, [{**start_item, "checked": False}]))
    plan = layout.read_plan(plan_path)
    plan.setdefault("split", {})["approved"] = []
    read_answers.write_plan(plan_path, plan)
    (folder / "claude-change.hash").unlink(missing_ok=True)
    MONITOR.forget(plan_path)
    drop_issue_cache()
    return {
        "ok": True,
        "message": "回答を選び直せるようにしました。"
        "回答を直して、もう一度「回答を確定して作業を始める」を押してください",
    }


def stop_book(name: str, output: Path | None = None) -> dict:
    """画面の「中断」。作業中・順番待ちなら Claude を止め、分割案の作成中なら、止める印を置く。"""
    folder = layout.find_book(output or start.OUTPUT, name)
    if not folder.is_dir():
        raise ValueError("資料が見つかりません")
    state, facts = book_state_of(folder, MONITOR.info())
    if stoppable(folder, state, facts) and state is not State.PLANNING:
        MONITOR.interrupt(folder / "articles.json")
        return {"ok": True, "message": "中断しました。続けるときは「再開」を押してください"}
    if stoppable(folder, state, facts):
        mark_stopped(folder, "plan")  # 取り込み（start.py）が印を見て、この資料の Claude だけを止める
        return {"ok": True, "message": "章の分け方の案づくりを中断しました。「再開」で、最初から作り直します"}
    raise ValueError("止める作業がありません（すでに終わっていませんか）")


def resume_book(name: str, output: Path | None = None) -> dict:
    """画面の「再開」。"""
    folder = layout.find_book(output or start.OUTPUT, name)
    state, facts = book_state_of(folder, MONITOR.info())
    if state is State.STOPPED and book_state.stop_stage(facts) == "plan":  # 印が無くても（途中で落ちても）やり直せる
        return restart_plan(name, folder)
    if not book_state.allowed(state, Op.RESUME) and state not in book_state.BUSY:
        raise ValueError("中断していません（画面が古くなっています。更新して、確かめてください）")
    number = issue_number(name)
    return MONITOR.resume(folder / "articles.json", number)


def _sent_with(name: str, folder: Path) -> dict[Path, bytes]:
    """取り込むときに人が送った情報（出どころ・参考資料・つなぎ先・続きの元）を、{戻す場所: 中身} で返す。
    案づくりをやり直すと作業フォルダは退避されるので、先に読んでおく。source.json は、種類（URL・動画・テキスト）も決める。
    """
    places = {
        "source.json": folder / "source.json",
        "supplements.json": start.INBOX / f"{name}{start.SUPPLEMENTS}",
        "link.json": start.INBOX / f"{name}{start.LINK}",
        "parent.json": start.INBOX / f"{name}{start.PARENT}",
    }
    sent = {dest: (folder / kept).read_bytes() for kept, dest in places.items() if (folder / kept).is_file()}
    if parent := continuation.read(folder):  # 親につないだ記録は外す（作り直す質問を、あらためてつなぐ）
        parent.pop("attached", None)
        sent[places["parent.json"]] = json.dumps(parent, ensure_ascii=False).encode("utf-8")
    return sent


def restart_plan(name: str, folder: Path) -> dict:
    """分割案の作成を、最初からやり直す。PDF を inbox に戻し、残りは work-reading/replaced/ に移す（Issue があれば閉じる）。"""
    pdfs = [p for p in folder.glob("*.pdf") if p.stem == name]
    if not pdfs:
        raise ValueError("元の PDF が見つかりません。もう一度アップロードしてください")
    sent = _sent_with(name, folder)
    # 親がある資料は、閉じる質問の Issue を親から外す（作る前に止まっていれば、Issue は無い）
    old = start.open_issues().get(name) if continuation.read(folder) else None
    REPLACED.mkdir(parents=True, exist_ok=True)
    hold = REPLACED / f"{name}-{datetime.now():%Y%m%d-%H%M%S}-{pdfs[0].name}"
    start.move_file(pdfs[0], hold)
    try:
        # この資料の案づくりは止めてあるので、ほかの取り込みが動いていても、作り直せる
        prepare_replace(pdfs[0].name, during_import=True)
    except Exception:  # gh の失敗など。PDF を戻して「中断」に残す（戻さないと、一覧から消える）
        folder.mkdir(parents=True, exist_ok=True)
        start.move_file(hold, pdfs[0])
        (folder / PENDING_PLAN_MARK).touch()
        raise
    if old is not None:
        continuation.detach(old)
    start.INBOX.mkdir(exist_ok=True)
    for dest, data in sent.items():  # PDF より先に戻す（取り込みは、PDF を見つけて動く）
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    start.move_file(hold, start.INBOX / pdfs[0].name)
    message = start_import()  # すでに動いていれば、そちらが拾う
    if "始められませんでした" in message:
        return {"ok": False, "message": message, "problems": [message]}
    return {"ok": True, "message": "章の分け方の案を、最初から作り直します"}


def retention_days() -> int:
    """作業フォルダのファイルが自動で消えるまでの日数（Cloud Run のバケットの設定）。ローカルは 0（消えない）。"""
    try:
        return max(0, int(os.environ.get("DOPAGAKI_RETENTION_DAYS", "0")))
    except ValueError:
        return 0


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def answered_at(folder: Path) -> str | None:
    """人が答えた（答えを反映した）日時。読み方の答え（reading.json）を書いた時刻。無ければ None（古い本）。

    PDF を作らない仕上がり（サマリー Issue のみ）にも付けられるので、「よむ」の並び順の基準にする。
    """
    with contextlib.suppress(OSError):
        return _iso((folder / "reading.json").stat().st_mtime)
    return None


def marked_pdfs(folder: Path) -> list[Path]:
    """仕上がり（マーカー付き）の PDF。並びは、名前の中の数字を数として比べる（第1章 → 第2章 → … → 第10章）。"""
    sub = folder / "マーカー付き"

    def natural(p: Path) -> list:  # 数字と文字が交互に並ぶ（先頭は必ず文字）ので、同じ位置どうしは同じ型
        return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p.name)]

    return sorted(sub.glob("*.pdf"), key=natural) if sub.is_dir() else []


def zip_files(book: str, output: Path | None = None) -> list[Path]:
    """zip にまとめる、仕上がり（マーカー付き）の PDF。無ければ ValueError。"""
    check_name(book)
    files = marked_pdfs(layout.find_book(output or start.OUTPUT, book))
    if not files:
        raise ValueError("ファイルが見つかりません")
    return files


class ChunkedWriter:
    """チャンク転送で書き出す。長さが先に分からない zip を、Cloud Run の 32 MiB の制限（HTTP/1 の応答）を受けずに送れる。"""

    def __init__(self, raw, size: int = 64 * 1024) -> None:
        self.raw, self.size, self.buf = raw, size, bytearray()

    def write(self, data: bytes) -> int:
        self.buf += data
        if len(self.buf) >= self.size:
            self._emit()
        return len(data)

    def _emit(self) -> None:
        if self.buf:
            self.raw.write(b"%x\r\n" % len(self.buf) + bytes(self.buf) + b"\r\n")
            self.buf.clear()

    def flush(self) -> None:
        pass  # 区切りは、size ごと。ここでは出さない

    def finish(self) -> None:
        self._emit()
        self.raw.write(b"0\r\n\r\n")


def download_path(book: str, filename: str, output: Path | None = None) -> Path:
    """ダウンロードしてよい PDF の場所。output/<pdf か url>/<本>/マーカー付き/ の中の PDF だけ。ほかは ValueError。"""
    output = output or start.OUTPUT
    check_name(book)
    check_name(filename)
    path = layout.find_book(output, book) / "マーカー付き" / filename
    if not filename.lower().endswith(".pdf") or not path.is_file():
        raise ValueError("ファイルが見つかりません")
    return path


def error_body(e: Exception) -> dict:
    """失敗の応答。JSON なのでエスケープはしない（画面が esc() か textContent で出す。二重にすると &amp; が見える）。
    retry=False は、やり直しても直らない失敗（画面は自動の再試行を止め、人がやることを出す）。

    ValueError は、人に向けて書いた文なので、そのまま出す。gh の失敗・ファイルの読み書きの失敗など、それ以外の例外の文字
    （コマンド・パス・英語）は、画面に出さない。ログ（標準エラー）に残して、人には次の一歩を伝える。"""
    if isinstance(e, ValueError):
        return {"ok": False, "error": str(e), "retry": not isinstance(e, IssueGone)}
    print(f"{type(e).__name__}: {e}", file=sys.stderr)
    return {
        "ok": False,
        "error": "GitHub との通信などに失敗しました。少し待って、もう一度試してください",
        "retry": True,
    }


def check_name(name: str) -> str:
    if not name or re.search(r"[\\/]", name) or name in (".", ".."):
        raise ValueError("資料の名前が正しくありません")
    return name


class PinLimit(pins.PinLimit):
    """ピンが5件を超える（別のタブ・端末で同時に付けたとき）。API は 409 で断る。"""


def pin_book(name: str, pinned: bool, output: Path | None = None) -> dict:
    """「よむ」の資料のピンを付ける・外す。付けられるのは、完了した資料（または、作業データが消えたサマリー Issue）だけ。"""
    output = output or start.OUTPUT
    name = check_name(name)
    if pinned and not (layout.book_exists(output, name) or re.fullmatch(r"サマリー Issue #\d+", name)):
        raise ValueError("この資料は見つかりません。画面を更新してください")
    try:
        alive = {f.name for f in layout.book_folders(output)} | {
            p["name"] for p in pins.load(output) if re.fullmatch(r"サマリー Issue #\d+", p["name"])
        }  # 作業データが消えた資料のピンは、ここでは判断できないので残す（一覧のほうで、出さない）
        return {"ok": True, "pins": pins.set_pinned(output, name, pinned, alive)}
    except pins.PinLimit as e:
        raise PinLimit(str(e)) from e


class IssueGone(ValueError):
    """質問の Issue が無い（閉じられた・消された）。やり直しても直らないので、画面は再試行しない。"""


def issue_number(name: str) -> int:
    """本・号の質問の Issue の番号。一覧は20秒使い回すので、見つからなければ取り直す。"""
    number = issues_info()[0].get(name) or start.open_issues().get(name)
    if number is None:
        raise IssueGone("質問の Issue が見つかりません（すでに閉じていませんか）")
    return number


def require_private() -> None:
    """Issue に書く前に、公開リポジトリでないことを確かめる（一度確かめたら、起動中は使い回す）。"""
    global _guard_ok
    if not _guard_ok:
        repo_guard.require_private()
        _guard_ok = True


def issue_payload(name: str) -> dict:
    """画面の回答フォームと、やりとり（Claude と人のコメント）。"""
    number = issue_number(name)
    data = issue_io.view(number)
    items = issue_io.form(data["body"])
    form, start_item = split_start(items)
    return {
        "ok": True,
        "number": number,
        "url": data.get("url", ""),
        "version": issue_io.version(data["body"]),
        "form": form,
        "translate": translate_item(items),
        "title": digest.saved_title(layout.find_book(start.OUTPUT, name))
        or name,  # サマリー Issue の題（回答で変えられる）
        "started": bool(start_item and start_item["checked"]),  # GitHub で「作業開始OK」が付いている
        # コメントは Markdown。記号のまま見せない（HTML は通さず、文字にする）
        "thread": [{**c, "html": markdown_lite.render(c["body"])} for c in issue_io.thread(data.get("comments", []))],
    }


def translate_item(items: list[dict]) -> dict | None:
    """「全文の和訳も作る」の項目。画面では、確定ボタンのすぐ上のスイッチにする（原文が英語でない資料・前の Issue には無い）。"""
    return next((i for i in items if i["kind"] == "check" and i["text"].removesuffix(RECOMMENDED) == TRANSLATE), None)


def split_start(items: list[dict]) -> tuple[list[dict], dict | None]:
    """回答フォームの項目から、「4. 作業開始」の見出しと、その項目を外す（画面では「確定して作業を始める」ボタンと、和訳のスイッチにする）。"""
    start_item = next((i for i in items if i["kind"] == "check" and i["text"] == START), None)
    apart = [i for i in (start_item, translate_item(items)) if i]
    rest = [i for i in items if i not in apart and not (i["kind"] == "h2" and "作業開始" in i["text"])]
    return rest, start_item


def interpret_voice(name: str, base_version: str, text: str) -> dict:
    """話した内容（文字起こし）から、変えるチェックを決めて返す。Issue には書かない（人が確かめてから、保存する）。"""
    data = issue_io.view(issue_number(name))
    if issue_io.version(data["body"]) != base_version:
        return {
            "ok": False,
            "conflict": True,
            "error": "フォームを開いたあとに、Issue 側で回答が変わりました。フォームを読み直したので、もう一度話してください",
        }
    form, _ = split_start(issue_io.form(data["body"]))  # 「作業開始OK」は、音声では扱わない
    return {"ok": True, **voice_answers.interpret(form, text)}


def _chat_book(name: str) -> tuple[Path, str]:
    """チャットの資料のフォルダと題。完了していない・無い資料は断る（やり直しても直らない）。"""
    folder = layout.find_book(start.OUTPUT, check_name(name))
    if not folder.is_dir() or not chat.available(folder):
        raise IssueGone("この資料は見つからないか、まだ Claude に聞ける内容（要約・重要箇所）がありません")
    return folder, digest.saved_title(folder) or folder.name


def _digest_target(folder: Path) -> tuple[int, str | None] | None:
    """サマリー Issue の番号とリポジトリ（無ければ None）。"""
    number = digest_issue(folder)
    if not number:
        return None
    repo = None
    with contextlib.suppress(OSError, ValueError, AttributeError):
        r = json.loads((folder / "digest.json").read_text(encoding="utf-8")).get("repo")
        if isinstance(r, str) and repo_guard.REPO_PATTERN.fullmatch(r):
            repo = r
    return number, repo


def chat_family(folder: Path, url: str) -> dict:
    """詳細ページの「つながり」。サマリー Issue の親（続きの元）と、続きの資料。一覧を取れなかったときは error。"""
    if not url:
        return {"parent": None, "children": []}
    issues, failed = digest_issues()
    if failed and not issues:
        return {"parent": None, "children": [], "error": True}
    repo_url = issues_info()[1]
    by_url = {}
    for f in layout.book_folders(start.OUTPUT):
        if u := digest_url(f, repo_url):
            by_url[u] = {"name": f.name, "title": digest.saved_title(f) or f.name}
    return continuation.family(issues, url, by_url)


@stale_digests()
def chat_info(name: str) -> dict:
    """詳細を確認するページに出す、資料の題・要約・参考文献・サマリー Issue。"""
    folder, title = _chat_book(name)
    _, repo_url = issues_info()
    url = digest_url(folder, repo_url) or ""
    title = issue_title(url) or title
    return {
        "ok": True,
        "name": folder.name,
        "title": title,
        "source": layout.LABELS[layout.book_kind(folder)],
        "urls": source_urls_of(folder),  # 共有した URL（Web ページ・動画の資料だけ。まとめた資料はすべて）
        "digest_url": url,
        "issue_state": issue_states()[0].get(url, "") if url else "",
        "pins": pins.names(
            start.OUTPUT, {f.name for f in layout.book_folders(start.OUTPUT)}
        ),  # 詳細ページの「ピン止め」ボタン用
        "visits": visits.load(start.OUTPUT).get(
            folder.name, 0
        ),  # このページを開いた回数（開いたときの加算は /api/visit）
        "family": chat_family(folder, url),  # 親（続きの元）と続き。よむの詳細の「つながり」
        "summaries": read_summaries(folder),
        "translations": translation.load(
            folder
        ),  # 全文の和訳（頼んだ資料だけ）。長いので、一覧（/api/status）には入れない
        "explainer": not repo_guard.is_remote(),  # 動画を作る欄を出すか（ローカル版だけ）
        "references": read_references(folder),
        "images": not repo_guard.is_remote(),  # 画像の添付は、ローカル版だけ
        "usage": usage.summarize(folder),
        **result_files(folder),
    }


def chat_ask(name: str, messages: object) -> dict:
    """質問して確かめる。答えは、Markdown と、画面に出す HTML（markdown_lite。HTML は通さない）と、検査済みの候補（parts）。"""
    folder, title = _chat_book(name)
    rows = messages if isinstance(messages, list) else []
    if repo_guard.is_remote() and any(isinstance(m, dict) and m.get("images") for m in rows):
        # 画面に入口は出していないが、直接呼ばれても断る
        raise ValueError("クラウド版では、画像は添付できません。PC で動かす版で聞いてください")
    answer = chat.ask(title, chat.context(folder), messages)
    text, parts = chat.split_parts(answer, chat.evidence_pool(folder))  # 候補の囲みは取り外し、通ったものだけ返す
    return {"ok": True, "text": text, "html": markdown_lite.render(text), "parts": parts}


def chat_draft(name: str, messages: object, current: object = None) -> dict:
    """やり取りを、サマリー Issue に残すコメントの下書きにする（まだ投稿しない）。人が積んだ下書き（current）があれば、それをまとめ直す。"""
    folder, title = _chat_book(name)
    if not _digest_target(folder):
        raise IssueGone("この資料には、サマリー Issue がありません")
    if current:
        return {"ok": True, "draft": chat.redraft(title, messages, current)}
    return {"ok": True, "draft": chat.draft(title, messages)}


def chat_comment(name: str, body: str, images: object = None) -> dict:
    """人が確かめた下書きと、人が選んだ画像を、サマリー Issue にコメントする。返すのは、コメントの URL。"""
    folder, _ = _chat_book(name)
    target = _digest_target(folder)
    if not target:
        raise IssueGone("この資料には、サマリー Issue がありません")
    number, repo = target
    picked = images or []
    if not isinstance(picked, list) or len(picked) > chat.MAX_IMAGES:
        raise ValueError(f"残せる画像は{chat.MAX_IMAGES}枚までです")
    if picked and repo_guard.is_remote():
        raise ValueError("クラウド版では、画像は残せません。PC で動かす版で操作してください")
    files = [chat.attachment(x, number) for x in picked]
    chat.comment_body(body)  # 画像を置く前に、本文を確かめる
    repo_guard.require_private(repo=repo)
    text = chat.comment_body(body, [chat.upload_image(repo, path, data) for path, data in files])
    out = subprocess.run(
        ["gh", "issue", "comment", str(number), *post_references.repo_flag(repo), "--body-file", "-"],
        input=text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=60,
    ).stdout
    url = next((w for w in out.split() if w.startswith("https://")), "")
    tail = f"/{repo}/issues/{number}" if repo else f"/issues/{number}"
    _patch_digests(lambda i: {**i, "chat_notes": i.get("chat_notes", 0) + 1} if i["url"].endswith(tail) else i)
    return {"ok": True, "url": url, "message": "サマリー Issue にコメントしました"}


def find_issues(query: object) -> dict:
    """過去の Issue（クローズ済みを含む）から、言葉に近いものを探す（#173）。読むだけで、Issue は変えない。"""
    return {"ok": True, **related.find(related.check_query(query), expand=True)}


def related_issues(name: str) -> dict:
    """この資料に関係する、過去の Issue。この資料のサマリー Issue 自身は除く。"""
    folder, title = _chat_book(name)
    target = _digest_target(folder)
    own = target[0] if target else None
    mine = target[1] if target else None

    def exclude(doc: dict) -> bool:
        return doc["number"] == own and (mine is None or doc["repo"] == mine)

    topic = f"{title}\n{chat.context(folder)[:1500]}"
    return {"ok": True, **related.find(topic, exclude)}


# --- 資料を土台に理解を広げる動画（#139。ローカル版だけ） ---

_RENDER_LOCK = threading.Lock()  # 書き出しは、同時に1つだけ（Chromium と ffmpeg が重い）


def _explainer_book(name: str) -> tuple[Path, str]:
    if repo_guard.is_remote():
        raise IssueGone("動画を作る機能は、ローカル版だけです")
    return _chat_book(name)


def explainer_info(name: str) -> dict:
    """台本（時間つき）と、書き出しの状況。"""
    folder, _ = _explainer_book(name)
    script = explainer.load_script(folder)
    return {
        "ok": True,
        "lengths": {k: {"label": v["label"], "hint": v["hint"]} for k, v in explainer.LENGTHS.items()},
        "default_length": explainer.DEFAULT_LENGTH,
        "script": explainer.timeline(script) if script else None,
        "status": explainer.status(folder),
    }


def explainer_make(name: str, length: str, direction: str) -> dict:
    """Claude に台本を作らせる。保存はしない（人が確かめて「保存」を押したときだけ保存する）。"""
    folder, title = _explainer_book(name)
    script = explainer.generate(title, explainer.material(folder), length, direction)
    return {"ok": True, "script": explainer.timeline(script)}


def explainer_save(name: str, script: object) -> dict:
    folder, _ = _explainer_book(name)
    checked = explainer.check_script(script)
    explainer.save_script(folder, checked)
    return {"ok": True, "script": explainer.timeline(checked), "status": explainer.status(folder)}


def _render_job(folder: Path, script: dict) -> None:
    try:
        total = explainer_render.encode(script, explainer.video_path(folder))
        explainer.write_status(folder, "done", f"{total:.0f}秒の動画を書き出しました")
    except explainer_render.RenderError as e:
        explainer.write_status(folder, "error", str(e))
    except Exception as e:  # noqa: BLE001  想定外。詳細はログに残し、画面には次の一歩だけを出す
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        explainer.write_status(folder, "error", "動画を書き出せませんでした。もう一度試してください")
    finally:
        _RENDER_LOCK.release()


def explainer_render_start(name: str) -> dict:
    """保存した台本を MP4 に書き出し始める（裏で動く。進み具合は explainer_info で見る）。"""
    folder, _ = _explainer_book(name)
    script = explainer.load_script(folder)
    if not script:
        raise ValueError("先に台本を作って、保存してください")
    timed = explainer.timeline(script)
    if timed["total"] > explainer.MAX_SECONDS:
        raise ValueError(timed["warnings"][0])
    if not _RENDER_LOCK.acquire(blocking=False):
        raise ValueError("ほかの動画を書き出している途中です。終わってからもう一度押してください")
    explainer.write_status(folder, "running", "書き出しています")
    started = explainer.status(folder)  # 裏の仕事が終わる前の状況を返す
    threading.Thread(target=_render_job, args=(folder, script), daemon=True).start()
    return {"ok": True, "status": started}


def explainer_video(name: str) -> Path:
    folder, _ = _explainer_book(name)
    path = explainer.video_path(folder)
    if not path.is_file():
        raise ValueError("動画がまだありません")
    return path


def human_note(comments: list[dict]) -> str:
    """人のコメント（reading.json の note になる）。read_answers.fetch_issue と同じまとめ方。"""
    notes = [c["body"].strip() for c in comments if issue_io.who(c.get("body", "")) == "human"]
    return "\n\n".join(n for n in notes if n)


def send_comment(name: str, body: str) -> dict:
    """画面から返事を投稿し、続けて Issue を確認する（Claude の質問への返事なら、Claude が読み直す）。"""
    text = issue_io.check_comment(body)
    number = issue_number(name)
    require_private()
    issue_io.post_comment(number, text)
    result = MONITOR.answer(name)
    message = result.get("message") or "返事を送りました"
    return {**result, "ok": True, "posted": True, "message": message}


def save_answers(
    name: str,
    base_version: str,
    changes: list,
    start_work: bool = False,
    output: Path | None = None,
    title: str | None = None,
) -> dict:
    """回答フォームで変えたチェックを Issue に書き戻す。

    - start_work=False（下書き保存）: 書き戻すだけ。作業は始めない
    - start_work=True（確定して作業を始める）: 書き込む前に、回答が揃っているかを判定する。揃っていれば「作業開始OK」も付けて書き、
      作業を始める。揃っていなければ、作業開始OK は付けずに書き戻し、足りない点を返す。「分け方を変えたい」なら、Claude に意図を読ませる
    """
    number = issue_number(name)
    require_private()
    data = issue_io.view(number)
    body = data["body"]
    conflict = {
        "ok": False,
        "conflict": True,
        "problems": [
            "フォームを開いたあとに、Issue 側で回答が変わりました。フォームを読み直したので、もう一度確かめてください"
        ],
    }
    if issue_io.version(body) != base_version:
        return conflict
    if title is not None:  # 質問の Issue の題は、本・号を探す鍵なので変えない。変えるのは、サマリー Issue の題
        digest.save_title(layout.find_book(output or start.OUTPUT, name), title)
    try:
        draft = issue_io.toggle(body, [c for c in changes if isinstance(c, dict) and c.get("text") != START])
    except issue_io.Conflict:
        return conflict
    if not start_work:
        if draft != body:
            issue_io.edit_body(number, draft)
        return {"ok": True, "message": "下書きを保存しました（作業はまだ始まりません）"}
    _, start_item = split_start(issue_io.form(draft))
    if start_item is None:
        return {"ok": False, "problems": ["Issue に「作業開始OK」の項目が見つかりません"]}
    candidate = issue_io.toggle(draft, [{**start_item, "checked": True}])
    plan = layout.read_plan(layout.find_book(output or start.OUTPUT, name) / "articles.json")
    result = read_answers.evaluate_body(plan, candidate, human_note(data.get("comments", [])))
    if result.status == "incomplete":
        if draft != body:
            issue_io.edit_body(number, draft)
        problems = [p for p in result.problems if "作業開始OK" not in p]
        return {
            "ok": False,
            "problems": ["回答が足りないので、作業はまだ始めていません（チェックは保存しました）", *problems],
        }
    issue_io.edit_body(number, candidate if result.status == "ready" else draft)
    return MONITOR.answer(name)


def transitions(prev: dict[str, str], books: list[dict]) -> list[tuple[str, str]]:
    """前回から、知らせる状況（回答待ち・質問あり・完了）に変わった本・号。初めて見る本・号の「完了」は知らせない。"""
    out = []
    for b in books:
        old, new = prev.get(b["name"]), b["label"]
        if new != old and new in NOTIFY_LABELS and not (old is None and new == "完了"):
            out.append((b["name"], new))
    return out


NOTIFY_TEXT = {
    "回答待ち": "質問ができました。画面で答えてください",
    "質問あり": "Claude から質問があります。画面で返事をしてください",
    "完了": "完了しました。「よむ」で確認できます",  # PDF を作らない仕上がり（サマリー Issue のみ）もあるので、成果物の名前は書かない
}

TOAST_PS = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$x = $t.GetElementsByTagName('text')
$x.Item(0).AppendChild($t.CreateTextNode($env:TOAST_TITLE)) > $null
$x.Item(1).AppendChild($t.CreateTextNode($env:TOAST_TEXT)) > $null
$t.DocumentElement.SetAttribute('launch', $env:TOAST_URL)
$t.DocumentElement.SetAttribute('activationType', 'protocol')
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($t))
"""


def book_url(base: str, name: str, label: str) -> str:
    """通知を押したときに開く URL（画面の bookURL と同じ形）。「完了」は「よむ」（詳細のページがあれば、画面が進む）、ほかは「こたえる」。"""
    return f"{base}/{'library' if label == '完了' else 'progress'}?book={quote(name, safe='')}"


def toast(title: str, text: str, url: str) -> None:
    """Windows の通知を出す（Windows 以外では何もしない）。押すと url が開く。文字は環境変数で渡す（スクリプトに埋め込まない）。"""
    if sys.platform != "win32":
        return
    env = {**os.environ, "TOAST_TITLE": title, "TOAST_TEXT": text, "TOAST_URL": url}
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", TOAST_PS],
            env=env,
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )


def notify_loop(base: str, interval: int = 20) -> None:
    """状況の変化を見て、画面のタブが閉じていれば Windows の通知を出す（開いていれば、画面がブラウザの通知を出す）。"""
    prev: dict[str, str] | None = None
    while True:
        with contextlib.suppress(OSError, ValueError, KeyError, subprocess.SubprocessError):
            books = status_payload()["books"]
            if prev is not None and not _notify_muted and time.monotonic() - _last_poll > TAB_IDLE:
                for name, label in transitions(prev, books):
                    toast(f"{name}: {label}", NOTIFY_TEXT[label], book_url(base, name, label))
            prev = {b["name"]: b["label"] for b in books}
        time.sleep(interval)


def import_running() -> bool:
    """取り込み（start.py）が動いているか。Cloud Run では import の Job の実行、ローカルでは子プロセス。"""
    if cloudrun.enabled():
        try:
            return cloudrun.import_running()
        except cloudrun.CloudRunError:
            return False  # 状況を取れないときは、動いていないものとして扱う（画面を止めない）
    return _runner is not None and _runner.poll() is None


def start_import() -> str:
    """取り込み（start.py）を、裏で始める。すでに動いていれば、何もしない。Cloud Run では、import の Job を起動する。"""
    global _runner
    if cloudrun.enabled():
        with _run_lock:
            if import_running():
                return "取り込みはすでに動いています"
            if not start.has_inbox_work():
                return "取り込む PDF がありません"
            try:
                cloudrun.start_import()
            except cloudrun.CloudRunError as e:
                return f"取り込みを始められませんでした: {e}"
        return "取り込みを始めました（数分かかります。経過は画面の状況に出ます）"
    with _run_lock:
        if _runner and _runner.poll() is None:
            return "取り込みはすでに動いています"
        if not start.has_inbox_work():
            return "取り込む PDF がありません"
        log = start.ROOT / "work-reading" / "start.log"
        log.parent.mkdir(exist_ok=True)
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        with log.open("w", encoding="utf-8") as f:
            _runner = subprocess.Popen(
                [sys.executable, "start.py", "--no-watch"],  # 見張りは、この画面の Monitor が行う
                cwd=start.ROOT / "app",
                stdout=f,
                stderr=subprocess.STDOUT,
                creationflags=flags,
            )
        tie_to_me(_runner)
        return "取り込みを始めました（経過は画面の状況に出ます）"


CHAT_BODY = 4 * 1024 * 1024  # チャットは、これまでのやり取りを毎回送ってくる（質問・答えの長さの上限 × 回数）
CHAT_IMAGE_BODY = (
    CHAT_BODY + chat.MAX_IMAGES * chat.MAX_IMAGE_BYTES * 4 // 3
)  # 聞くとき・残すときは、画像（base64）も届く


class Handler(BaseHTTPRequestHandler):
    def _security_headers(self) -> None:
        """すべての応答に付ける安全のためのヘッダ（.claude/skills/frontend-checklist/ のセキュリティの項）。
        中身の種類を推測させない・ほかのサイトの枠に入れさせない・外へのリンクで画面の URL を渡さない。"""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8") -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            # ブラウザが先に接続を切った（タブを閉じた・再読み込みした）。返す相手がいないので無視する
            pass

    def _send_file(self, path: Path, inline: bool = False) -> None:
        """PDF をダウンロードさせる（メモリに全部は載せず、少しずつ送る）。大きいものは、チャンク転送にする。
        inline のときは、保存させず、ブラウザの PDF ビューアで開かせる。"""
        size = path.stat().st_size
        disposition = "inline" if inline else "attachment"
        if size > CHUNKED_OVER:
            self._send_chunked("application/pdf", path.name, lambda out: self._copy(path, out), disposition)
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{quote(path.name)}")
            self._security_headers()
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with path.open("rb") as f:
                shutil.copyfileobj(f, self.wfile, 1024 * 1024)
        except ConnectionError:
            pass  # ブラウザが先に接続を切った

    def _send_video(self, path: Path, download: bool = False) -> None:
        """書き出した MP4 を送る。再生の頭出し（Range）に応える（ブラウザの <video> が使う）。"""
        size = path.stat().st_size
        start, end = 0, size - 1
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        partial = (start, end) != (0, size - 1)
        try:
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            if download:
                self.send_header(
                    "Content-Disposition", f"attachment; filename*=UTF-8''{quote(path.parent.parent.name + '.mp4')}"
                )
            self._security_headers()
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with path.open("rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1024 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except ConnectionError:
            pass  # ブラウザが先に接続を切った

    @staticmethod
    def _copy(path: Path, out) -> None:
        with path.open("rb") as f:
            shutil.copyfileobj(f, out, 1024 * 1024)

    def _send_zip(self, book: str) -> None:
        """本の仕上がり（マーカー付き）の PDF を、zip にまとめて送る。作りながら送るので、メモリに載せない。"""
        files = zip_files(book)

        def write(out: ChunkedWriter) -> None:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:  # 巻き戻せない出力にも書ける
                for p in files:
                    z.write(p, arcname=p.name)

        self._send_chunked("application/zip", f"{book}_マーカー付き.zip", write)

    def _send_chunked(self, ctype: str, filename: str, write, disposition: str = "attachment") -> None:
        """長さを決めずに、チャンク転送で送る。Cloud Run は、HTTP/1 の応答を 32 MiB までしか受けないが、
        チャンク転送（ストリーミング）にはその制限がない。チャンクは HTTP/1.1 が要るので、この1回の応答だけ切り替える。"""
        self.protocol_version = "HTTP/1.1"
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{quote(filename)}")
            self._security_headers()
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            out = ChunkedWriter(self.wfile)
            write(out)
            out.finish()
        except ConnectionError:
            pass  # ブラウザが先に接続を切った

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _host_ok(self) -> bool:
        # DNS リバインディング対策: 自分宛て以外の Host は断る
        if self.headers.get("Host", "") not in ALLOWED_HOSTS:
            self._json(403, {"ok": False, "error": "forbidden"})
            return False
        return True

    def _drain(self) -> None:
        """断るときも、送られた本文は読み捨てる（読まずに閉じると、Windows では接続ごと切れて、応答が届かない）"""
        with contextlib.suppress(ValueError, OSError):
            length = int(self.headers.get("Content-Length", "0"))
            if 0 < length <= MAX_UPLOAD:
                self.rfile.read(length)

    def _post_ok(self) -> bool:
        """他のサイトからの書き込みを断る: Origin（あれば）が自分、合言葉が一致。JSON の API は Content-Type も見る"""
        refusal = self._post_refusal()
        if refusal is None:
            return True
        self._drain()
        self._json(refusal[0], {"ok": False, "error": refusal[1]})
        return False

    def _post_refusal(self) -> tuple[int, str] | None:
        origin = self.headers.get("Origin")
        if origin is not None and origin.removeprefix("https://").removeprefix("http://") not in ALLOWED_HOSTS:
            return 403, "forbidden origin"
        if not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            return 403, "画面を開き直してください（この画面の有効期限が切れました）"
        if self.path not in ("/upload", "/upload-chunk") and not self.headers.get("Content-Type", "").startswith(
            "application/json"
        ):
            return 415, "unsupported media type"
        return None

    def _body_json(self, limit: int = 64 * 1024) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length > limit:
            raise ValueError("送る内容が大きすぎます")
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("送る内容の形式が正しくありません")
        return data

    def _events(self) -> None:
        """状態が変わったことを、つながっている画面へすぐ送る（SSE。ローカルだけ。クラウドと上限超えは 404 で、画面はポーリングに任せる）。"""
        q = None if repo_guard.is_remote() else live.subscribe()
        if q is None:
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self.end_headers()
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=20)
                    self.wfile.write(f"event: {msg}\ndata: 1\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")  # つながっているかの確認（切れていれば、書き込みで例外になる）
                self.wfile.flush()
        except OSError:
            pass  # 画面が閉じた・つなぎ直した
        finally:
            live.unsubscribe(q)

    def do_GET(self) -> None:  # noqa: N802
        if not self._host_ok():
            return
        try:
            self._get()
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            self._json(400, error_body(e))

    def _get(self) -> None:  # noqa: C901
        page = render_page(urlparse(self.path).path, TOKEN)  # チャットは ?name= で資料を受け取る
        if page is not None:
            self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        elif (found := memo.get(self.path)) is not None:
            self._json(200, found)
        elif self.path == "/api/status":
            global _last_poll, _notify_muted
            _last_poll = time.monotonic()
            if sent := self.headers.get("X-Notify"):
                _notify_muted = sent == "off"
            self._json(200, status_payload())
        elif urlparse(self.path).path == "/events":
            self._events()
        elif urlparse(self.path).path == "/api/upload-check":
            name = parse_qs(urlparse(self.path).query).get("name", [""])[0]
            warning = replace_warning(name)
            self._json(
                200,
                {
                    "ok": True,
                    "exists": warning is not None,
                    "warning": warning or "",
                    "max_mb": MAX_UPLOAD // 1024 // 1024,
                },
            )
        elif urlparse(self.path).path.startswith("/zip/"):
            self._send_zip(unquote(urlparse(self.path).path.removeprefix("/zip/")))
        elif urlparse(self.path).path.startswith("/files/"):
            parts = [unquote(p) for p in urlparse(self.path).path.split("/")[2:]]
            if len(parts) != 2:
                raise ValueError("ファイルが見つかりません")
            inline = parse_qs(urlparse(self.path).query).get("inline", [""])[0] == "1"
            self._send_file(download_path(parts[0], parts[1]), inline)
        elif urlparse(self.path).path == "/api/chat":
            self._json(200, chat_info(parse_qs(urlparse(self.path).query).get("name", [""])[0]))
        elif urlparse(self.path).path == "/api/explainer":
            self._json(200, explainer_info(parse_qs(urlparse(self.path).query).get("name", [""])[0]))
        elif urlparse(self.path).path.startswith("/explainer/"):
            self._send_video(
                explainer_video(
                    unquote(urlparse(self.path).path.removeprefix("/explainer/").removesuffix("/video.mp4"))
                ),
                parse_qs(urlparse(self.path).query).get("download", [""])[0] == "1",
            )
        elif urlparse(self.path).path == "/api/issue":
            name = check_name(parse_qs(urlparse(self.path).query).get("name", [""])[0])
            self._json(200, issue_payload(name))
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: C901, N802
        if not self._host_ok() or not self._post_ok():
            return
        try:
            if self.path == "/upload":
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_UPLOAD:
                    raise ValueError(f"サイズが大きすぎます（{MAX_UPLOAD // 1024 // 1024}MBまで）")
                name, data = parse_multipart(self.rfile.read(length), self.headers.get("Content-Type", ""))
                replace = self.headers.get("X-Replace") == "1"  # 画面で警告を読んで、承認したときだけ付く
                check_pdf(data)  # 断るものを、前の資料を片付ける前に断る
                if replace and replace_warning(name) is not None:
                    prepare_replace(name)
                dest = save_upload(name, data, replace=replace)
                start_import()
                self._json(200, {"ok": True, "name": dest.name})
            elif self.path == "/upload-chunk":
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= CHUNK_MAX:
                    raise ValueError("断片の大きさが正しくありません")
                save_chunk(
                    self.headers.get("X-Upload-Id", ""),
                    int(self.headers.get("X-Chunk-Index", "-1")),
                    self.rfile.read(length),
                )
                self._json(200, {"ok": True})
            elif self.path == "/upload-finish":
                body = self._body_json(4096)
                links = resolve_links(body.get("links"))  # PDF を置く前に確かめる
                parent = resolve_parent(body.get("parent"), links=links)
                dest = finish_upload(
                    str(body.get("id", "")),
                    str(body.get("name", "")),
                    int(body.get("size", 0)),
                    int(body.get("chunks", 0)),
                    replace=body.get("replace") is True,
                    refs=body.get("refs"),
                    before=attach_sidecars(links, parent),
                )
                start_import()
                self._json(200, {"ok": True, "name": dest.name})
            elif self.path == "/api/url-list":
                if repo_guard.is_remote():  # 入口は出していないが、直接呼ばれても断る
                    raise ValueError("クラウド版では、URL のファイルは取り込めません。PC で動かす版から送ってください")
                self._json(200, {"ok": True, **parse_url_list(str(self._body_json(64 * 1024).get("text", "")))})
            elif self.path == "/api/url-check":
                items = self._body_json(64 * 1024).get("items")
                items = items if isinstance(items, list) else []
                self._json(200, {"ok": True, "conflicts": url_conflicts(items), "same": same_urls(items)})
            elif self.path == "/api/url-replace":
                names = self._body_json(8192).get("names")
                replace_taken(names if isinstance(names, list) else [])
                self._json(200, {"ok": True})
            elif self.path == "/api/merge":  # 新しい情報なしで、選んだサマリー Issue をまとめる
                data = self._body_json(8192)
                links = resolve_links(data.get("links"))
                try:
                    name = save_merge(
                        links,
                        str(data.get("name", "")),
                        replace=data.get("replace") is True,
                        before=attach_sidecars(links),
                    )
                except NameTaken as e:
                    self._json(
                        200, {"ok": False, "exists": True, "name": e.name, "warning": e.warning, "error": str(e)}
                    )
                    return
                start_import()
                self._json(200, {"ok": True, "name": name})
            elif self.path == "/api/text":
                data = self._body_json(MAX_TEXT_BODY)
                links = resolve_links(data.get("links"))
                parent = resolve_parent(data.get("parent"), links=links)
                try:
                    name = save_text(
                        str(data.get("text", "")),
                        str(data.get("from", "")),
                        str(data.get("name", "")),
                        str(data.get("filename", "")),
                        replace=data.get("replace") is True,
                        before=attach_sidecars(links, parent),
                    )
                except NameTaken as e:
                    self._json(
                        200, {"ok": False, "exists": True, "name": e.name, "warning": e.warning, "error": str(e)}
                    )
                    return
                start_import()
                self._json(200, {"ok": True, "name": name})
            elif self.path == "/api/url":
                data = self._body_json(4096)
                raw = data.get("urls")
                urls = [str(u) for u in raw] if isinstance(raw, list) else None
                replace = data.get("replace") is True  # 画面で警告を読んで、取り込み直すと答えたときだけ付く
                links = resolve_links(data.get("links"))
                parent = resolve_parent(data.get("parent"), links=links)
                try:
                    if data.get("kind") == "video":
                        if repo_guard.is_remote():  # 入口は出していないが、直接呼ばれても断る
                            raise ValueError(
                                "クラウド版では、YouTube の動画は取り込めません。PC で動かす版から送ってください"
                            )
                        name = save_video(
                            str(data.get("url", "")),
                            str(data.get("name", "")),
                            replace=replace,
                            before=attach_sidecars(links, parent),
                        )
                    else:
                        name = save_url(
                            str(data.get("url", "")),
                            str(data.get("name", "")),
                            urls=urls,
                            max_urls=MAX_URL_FILE
                            if data.get("from_file") is True and not repo_guard.is_remote()
                            else 3,
                            replace=replace,
                            before=attach_sidecars(links, parent),
                        )
                except NameTaken as e:
                    self._json(
                        200, {"ok": False, "exists": True, "name": e.name, "warning": e.warning, "error": str(e)}
                    )
                    return
                start_import()
                self._json(200, {"ok": True, "name": name})
            elif self.path == "/answered":
                name = check_name(str(self._body_json(4096).get("name", "")))
                self._json(200, MONITOR.answer(name))
            elif self.path == "/api/visit":  # 詳細ページを開いた回数を 1 増やす（開くたびに 1 回、ページから送る）
                name = check_name(str(self._body_json(4096).get("name", "")))
                if not layout.book_exists(start.OUTPUT, name):
                    raise ValueError("この資料は見つかりません。画面を更新してください")
                self._json(200, {"ok": True, "visits": visits.record(start.OUTPUT, name)})
            elif self.path == "/api/pin":
                data = self._body_json(4096)
                if not isinstance(data.get("pinned"), bool):
                    raise ValueError("ピンの指定が正しくありません")
                try:
                    self._json(200, pin_book(str(data.get("name", "")), data["pinned"]))
                except PinLimit as e:
                    self._json(409, {**error_body(e), "retry": False})
            elif self.path == "/api/cancel":
                self._json(200, cancel_book(check_name(str(self._body_json(4096).get("name", "")))))
            elif self.path == "/api/cancel-pending":
                self._json(200, cancel_pending(str(self._body_json(4096).get("name", ""))))
            elif self.path == "/api/dismiss-failed":
                self._json(200, dismiss_failed(str(self._body_json(4096).get("name", ""))))
            elif self.path == "/api/stop":
                self._json(200, stop_book(check_name(str(self._body_json(4096).get("name", "")))))
            elif self.path == "/api/reopen":
                self._json(200, reopen_answers(check_name(str(self._body_json(4096).get("name", "")))))
            elif self.path == "/api/resume":
                self._json(200, resume_book(check_name(str(self._body_json(4096).get("name", "")))))
            elif self.path == "/api/resume-import":
                message = start_import()  # 止まっている取り込みを、inbox に残っているものから始め直す
                self._json(200, {"ok": "始められませんでした" not in message, "message": message, "error": message})
            elif self.path == "/api/issue-state":
                data = self._body_json()
                self._json(200, set_issue_state(data.get("names"), str(data.get("state", ""))))
            elif self.path == "/api/comment":
                data = self._body_json()
                self._json(200, send_comment(check_name(str(data.get("name", ""))), str(data.get("body", ""))))
            elif self.path == "/api/answers":
                data = self._body_json()
                changes = data.get("changes")
                if not isinstance(changes, list):
                    raise ValueError("回答の形式が正しくありません")
                name = check_name(str(data.get("name", "")))
                self._json(
                    200,
                    save_answers(
                        name,
                        str(data.get("version", "")),
                        changes,
                        bool(data.get("start")),
                        title=data["title"] if isinstance(data.get("title"), str) else None,
                    ),
                )
            elif self.path in ("/api/chat-ask", "/api/chat-draft"):
                images = self.path == "/api/chat-ask" and not repo_guard.is_remote()
                data = self._body_json(CHAT_IMAGE_BODY if images else CHAT_BODY)
                if self.path == "/api/chat-ask":
                    self._json(200, chat_ask(str(data.get("name", "")), data.get("messages")))
                else:
                    self._json(200, chat_draft(str(data.get("name", "")), data.get("messages"), data.get("draft")))
            elif self.path == "/api/find":
                self._json(200, find_issues(self._body_json().get("query")))
            elif self.path == "/api/related":
                self._json(200, related_issues(str(self._body_json().get("name", ""))))
            elif self.path == "/api/explainer-make":
                data = self._body_json()
                self._json(
                    200,
                    explainer_make(
                        str(data.get("name", "")), str(data.get("length", "")), str(data.get("direction", ""))
                    ),
                )
            elif self.path == "/api/explainer-save":
                data = self._body_json(CHAT_BODY)
                self._json(200, explainer_save(str(data.get("name", "")), data.get("script")))
            elif self.path == "/api/explainer-render":
                self._json(200, explainer_render_start(str(self._body_json().get("name", ""))))
            elif self.path == "/api/chat-preview":  # 下書きのプレビュー（「よむ」の要約と同じ Markdown の見た目）
                body = str(self._body_json(CHAT_BODY).get("body", ""))
                if len(body) > chat.MAX_COMMENT:
                    raise ValueError(f"コメントが長すぎます（{chat.MAX_COMMENT}字まで）")
                self._json(200, {"ok": True, "html": markdown_lite.render(body)})
            elif self.path == "/api/chat-comment":
                data = self._body_json(CHAT_BODY if repo_guard.is_remote() else CHAT_IMAGE_BODY)
                name, body = str(data.get("name", "")), str(data.get("body", ""))
                self._json(200, chat_comment(name, body, data.get("images")))
            elif self.path == "/api/voice":
                data = self._body_json()
                name = check_name(str(data.get("name", "")))
                self._json(200, interpret_voice(name, str(data.get("version", "")), str(data.get("text", ""))))
            elif (done := memo.post(self.path, self._body_json)) is not None:
                self._json(200, done)
            else:
                self._json(404, {"ok": False, "error": "not found"})
        except (ValueError, OSError, subprocess.SubprocessError) as e:  # json.JSONDecodeError は ValueError
            self._json(400, error_body(e))

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass  # 標準のアクセスログは出さない


def _source_stamp(here: Path | None = None) -> dict[str, float]:
    """app/ と、その下のパッケージ（ui/・core/ など）の *.py の更新時刻。テストと仮想環境は見ない。"""
    here = here or Path(__file__).resolve().parent
    dirs = [here, *(d for d in here.iterdir() if d.is_dir() and d.name != "tests" and not d.name.startswith("."))]
    return {str(f): f.stat().st_mtime for d in dirs for f in d.glob("*.py") if f.is_file()}


def wait_for_port(port: int, proc: subprocess.Popen, timeout: float = 15.0) -> bool:
    """子プロセスがポートを待ち受けるまで待つ。待てたら True、子プロセスが終わる・時間切れなら False。"""
    deadline = time.monotonic() + timeout
    while proc.poll() is None and time.monotonic() < deadline:
        with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
        time.sleep(0.1)
    return False


def run_dev(port: int, open_browser: bool) -> int:
    """開発用: app/ の *.py（ui/・core/ なども）が変わったら、サーバーを立て直す。開いている画面は、自分で読み込み直す。

    立て直すと、動いている Claude の作業（このサーバーが起動したもの）も止まる。
    """
    cmd = [sys.executable, str(Path(__file__).resolve()), "--no-browser", "--port", str(port)]
    env = {**os.environ, "DOPAGAKI_DEV": "1"}
    url = f"http://{HOST}:{port}"
    print(f"開発モード: {url}（app/ の *.py を変えると、自動で立て直します。Ctrl+C で止まります）")
    first = True
    with contextlib.suppress(KeyboardInterrupt):
        while True:
            stamp = _source_stamp()
            proc = subprocess.Popen(cmd, env=env)
            if first and open_browser and wait_for_port(port, proc):
                webbrowser.open(url)  # 待ち受けが始まってから開く（先に開くと、接続できない画面が一瞬出る）
            first = False
            try:
                while proc.poll() is None and _source_stamp() == stamp:
                    time.sleep(1)
            except KeyboardInterrupt:
                kill_tree(proc)
                raise
            if proc.poll() is None:
                print("コードが変わったので、立て直します…")
                kill_tree(proc)
            else:
                print(f"サーバーが終わりました（コード {proc.returncode}）。コードを直すと、立て直します。")
                while _source_stamp() == stamp:
                    time.sleep(1)
    return 0


def sync_setting_error() -> str | None:
    """リモート（Cloud Run）の設定がある PC なのに、集計を合わせるバケットの環境変数が無いときの、エラーの文。問題なければ None

    リモートの設定が無い（ローカルだけで使う）なら、バケットは要らない。見張りを止めている（クラウドの）サービスも対象外。
    """
    if os.environ.get("DOPAGAKI_MONITOR", "1") == "0" or not cloudrun.enabled():
        return None
    if os.environ.get(reference_domains.BUCKET_ENV):
        return None
    return (
        f"環境変数 {reference_domains.BUCKET_ENV} が設定されていません。"
        "リモートと参考文献の集計を合わせるバケット名を、設定してから起動してください"
        "（バケット名は、infra の出力 data_bucket）。"
    )


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="PDF をアップロードして、取り込みの状況を見るローカル Web 画面")
    p.add_argument("--no-browser", action="store_true", help="ブラウザを自動で開かない")
    p.add_argument("--port", type=int, default=PORT, help=f"待ち受けるポート（既定 {PORT}）")
    p.add_argument(
        "--dev", action="store_true", help="開発用: コードを変えると、サーバーを立て直し、画面も読み込み直す"
    )
    args = p.parse_args(argv)
    if args.dev and not DEV:
        return run_dev(args.port, not args.no_browser)
    if (msg := sync_setting_error()) is not None:
        print(f"エラー: {msg}", file=sys.stderr)
        return 1
    if not repo_guard.is_remote():
        global _digest_file
        _digest_file = start.OUTPUT / ".digest-issues.json"
        _load_digests()
    ALLOWED_HOSTS.clear()
    ALLOWED_HOSTS.update({f"127.0.0.1:{args.port}", f"localhost:{args.port}", *EXTRA_HOSTS})
    try:
        server = ThreadingHTTPServer((HOST, args.port), Handler)
    except OSError as e:
        print(f"エラー: {HOST}:{args.port} を開けません（すでに起動していませんか？）: {e}", file=sys.stderr)
        return 1
    url = f"http://{HOST}:{args.port}"
    minutes = MONITOR.interval // 60
    print(f"画面: {url}")
    if os.environ.get("DOPAGAKI_MONITOR", "1") != "0":
        print(f"このウィンドウが開いている間、質問の Issue を{minutes}分ごとに見張ります。")
        print("閉じると、画面も見張りも止まります（Ctrl+C でも止まります）。")
    if not args.no_browser:
        webbrowser.open(url)
    if (
        os.environ.get("DOPAGAKI_MONITOR", "1") != "0"
    ):  # 0 で、見張りと Windows の通知を止める（Cloud Run のサービス用）
        MONITOR.start_thread()
        threading.Thread(target=notify_loop, args=(url,), daemon=True, name="notify").start()
        if not repo_guard.is_remote():  # 作業の終わりの知らせ（live.ping）を、画面へすぐ送る
            threading.Thread(target=live.watch_loop, args=(drop_issue_cache,), daemon=True, name="live").start()
            threading.Thread(target=warm_digests, daemon=True, name="digests").start()  # 最初の表示を待たせない
        # リモートの集計を、一定時間ごとに拾う（DOPAGAKI_SYNC_BUCKET があるときだけ。無ければ何もしない）
        threading.Thread(target=reference_domains.sync_loop, daemon=True, name="domains-sync").start()
    else:
        print("見張りは止めています（DOPAGAKI_MONITOR=0）。回答の反映と Claude の起動は、Job が行います。")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())

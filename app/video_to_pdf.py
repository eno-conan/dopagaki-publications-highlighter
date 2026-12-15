"""YouTube の動画の字幕（文字起こし）を PDF にして、`inbox/` に置く（取り込み `start.py` の最初の工程）。

    uv run python video_to_pdf.py --url https://www.youtube.com/watch?v=... [--name 名前]   # 1件だけ、その場で変換する

- Web ページ（`web_to_pdf.py`）と並ぶ入口。画面（`web.py`）は、変換待ちの印（`inbox/<名前>.url.json`、`kind: video`）を
  置くだけ。
  変換は `web_to_pdf.convert_pending` が、印の種類を見て、ここの `convert` に回す
- 変換できたら `inbox/<名前>.pdf` ができ、印は消える。元の URL・タイトル・チャンネル・字幕の種類は
  `output/video/<名前>/source.json` に残す
- 字幕は、yt-dlp で取る。投稿者がつけた字幕を優先し、無ければ自動字幕（音声認識）の原文。どちらも無い動画は断る
  （音声の文字起こしは、まだ扱わない）
- 長さは2時間まで。ライブ配信（配信中・配信前）は断る
- 自動字幕は、聞き間違い（固有名詞・専門用語・数字）を含む。PDF の先頭に、その旨と、動画のタイトル・説明文
  （綴りの手がかり）を入れる。仕上がりは「サマリーIssueのみ」が既定（出どころの印があるため。`ask_issue.py`）で、
  PDF にマーカーは付けず、読み終えたら PDF は消える
- 取得先は YouTube だけ（ホスト名の許可リスト）。ログインが要る動画・非公開・メンバー限定・年齢確認つきは、対象外
"""

from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import web_to_pdf
from web_to_pdf import ConvertError, clean_name

MAX_SECONDS = 2 * 60 * 60  # これより長い動画は、取り込まずに断る
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
DESCRIPTION_MAX = 1500  # PDF に入れる説明文の長さ（綴りの手がかり用。宣伝・リンク集を長く入れない）
PARAGRAPH_SECONDS = 60  # 字幕を、この秒数ごとに1段落にして、時刻を付ける
TIMEOUT = 20  # yt-dlp の通信の待ち時間（秒）


# --------------------------------------------------------------------------- URL


def parse_video_url(url: str) -> tuple[str, str]:
    """YouTube の動画の URL を確かめて、（動画 ID, 整えた URL）を返す。YouTube 以外・動画を指さない URL は断る。"""
    url = url.strip()
    if not url or len(url) > web_to_pdf.MAX_URL:
        raise ValueError("URL が空か、長すぎます")
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("http:// または https:// で始まる URL を入れてください")
    if u.username or u.password:
        raise ValueError("ユーザー名・パスワード入りの URL は使えません")
    if u.hostname.lower() not in HOSTS:
        raise ValueError("YouTube の動画の URL を入れてください（youtube.com か youtu.be）")
    parts = [p for p in u.path.split("/") if p]
    if u.hostname.lower().endswith("youtu.be"):
        candidate = parts[0] if parts else ""
    elif parts[:1] == ["watch"]:
        candidate = (parse_qs(u.query).get("v") or [""])[0]
    elif parts[:1] in (["shorts"], ["live"], ["embed"]) and len(parts) > 1:
        candidate = parts[1]
    else:
        candidate = ""
    if not VIDEO_ID.match(candidate):
        raise ValueError(
            "動画を指す URL ではありません（再生リスト・チャンネルの URL は、動画を1本ずつ送ってください）"
        )
    return candidate, f"https://www.youtube.com/watch?v={candidate}"


# --------------------------------------------------------------------------- 取得


class _Quiet:
    """yt-dlp のログは、画面にもログにも出さない（理由は、こちらで日本語にする）。"""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def debug(self, msg: str) -> None: ...
    def info(self, msg: str) -> None: ...

    def warning(self, msg: str) -> None:
        self.warnings.append(msg)  # 「ボットでないことの確認」などは、例外でなく警告で来る。理由の説明に使う

    def error(self, msg: str) -> None:
        print(f"yt-dlp: {msg[:300]}", file=sys.stderr)


def _options(logger: _Quiet | None = None) -> dict:
    return {
        "quiet": True,
        "no_warnings": True,
        "logger": logger or _Quiet(),
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": TIMEOUT,
        "ignore_no_formats_error": True,  # 字幕だけ要る。画質の候補が取れなくても、止めない
    }


def explain_download_error(message: str) -> str:
    """yt-dlp の例外の文字を、使う人に分かる理由にする。分からないものは、例外の文字を出さずに丸める。"""
    low = message.lower()
    reasons = [
        (("private video",), "非公開の動画です（取り込めません）"),
        (("members-only", "join this channel", "members only"), "メンバー限定の動画です（取り込めません）"),
        (("confirm your age", "age-restricted", "age restricted"), "年齢確認が要る動画です（取り込めません）"),
        (
            ("not a bot", "429", "too many requests"),
            "YouTube が、この場所からの取得を断りました。時間をおくか、PC で動かす版から送ってください",
        ),
        (("unavailable", "removed", "does not exist", "terminated"), "この動画は見られません（削除・地域制限など）"),
        (("is live", "live event", "premiere"), "ライブ配信・公開前の動画は、取り込めません"),
        (("timed out", "timeout", "unable to download", "urlopen", "connection"), "YouTube につながりませんでした"),
    ]
    return next(
        (say for words, say in reasons if any(w in low for w in words)),
        "動画の情報を取得できませんでした。時間をおいて、もう一度試してください",
    )


def fetch_info(video_id: str) -> dict:
    """動画の情報（タイトル・長さ・字幕の一覧など）。字幕の本文は取らない。"""
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    quiet = _Quiet()
    try:
        with YoutubeDL(_options(quiet)) as ydl:  # type: ignore[arg-type]
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    except DownloadError as e:
        raise ConvertError(explain_download_error(str(e))) from e
    if not isinstance(info, dict):
        raise ConvertError("動画の情報を取得できませんでした。時間をおいて、もう一度試してください")
    info["_warnings"] = quiet.warnings  # check_info が、断られた理由を言うために使う
    return info


def pick_caption(info: dict) -> tuple[str, bool, str] | None:
    """使う字幕を選ぶ。（言語, 自動字幕か, 形式の URL）。無ければ None。

    投稿者がつけた字幕（元の言語を優先）→ 自動字幕の原文（`-orig`、または動画の言語）の順。
    自動字幕の一覧には、機械翻訳のものが何百言語も並ぶので、動画の言語の原文以外は使わない。
    """
    spoken = str(info.get("language") or "").split("-")[0]
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat" and v}
    auto = {k: v for k, v in (info.get("automatic_captions") or {}).items() if v}

    def vtt(formats: list[dict]) -> str:
        return next((f["url"] for f in formats if f.get("ext") == "vtt" and f.get("url")), "")

    # 自動字幕の `-orig` は、言語ごとに何十個も並ぶ（本物の原文は、話している言語のものだけ）。動画の言語で選ぶ。
    # 動画の言語が不明なときだけ、英語・日本語の原文を順に探す
    wanted = [spoken] if spoken else ["en", "ja"]
    order: list[tuple[str, bool, list[dict]]] = []
    order += [(k, False, v) for k, v in manual.items() if spoken and k.split("-")[0] == spoken]
    order += [(f"{w}-orig", True, auto[f"{w}-orig"]) for w in wanted if f"{w}-orig" in auto]
    order += [(w, True, auto[w]) for w in wanted if w in auto and f"{w}-orig" not in auto]
    order += [(k, False, v) for k, v in manual.items()]
    for lang, is_auto, formats in order:
        if url := vtt(formats):
            return lang.removesuffix("-orig"), is_auto, url
    return None


def check_info(info: dict, warnings: list[str] | None = None) -> tuple[str, bool, str]:
    """取り込めない動画を断る（長すぎる・ライブ・字幕なし）。取り込めるなら、使う字幕（pick_caption）を返す。

    `warnings` は、yt-dlp の警告。YouTube に断られたときは、長さなどが空で返るので、その理由を伝える。
    """
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise ConvertError("ライブ配信・公開前の動画は、取り込めません")
    duration = info.get("duration")
    if not isinstance(duration, (int, float)) or duration <= 0:
        reason = explain_download_error(" ".join(warnings or info.get("_warnings") or []))
        if "断りました" in reason:
            raise ConvertError(reason)
        raise ConvertError("動画の長さが分からないので、取り込めません")
    if duration > MAX_SECONDS:
        raise ConvertError(f"動画が長すぎます（{round(duration / 60)}分。{MAX_SECONDS // 3600}時間までです）")
    caption = pick_caption(info)
    if caption is None:
        raise ConvertError("この動画には字幕がないので、取り込めません（音声の文字起こしには、まだ対応していません）")
    return caption


def fetch_caption(video_id: str) -> tuple[dict, str, bool, str]:
    """（動画の情報, 字幕の言語, 自動字幕か, 字幕の本文 VTT）。断る条件は、check_info と同じ。"""
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    quiet = _Quiet()
    try:
        with YoutubeDL(_options(quiet)) as ydl:  # type: ignore[arg-type]
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            if not isinstance(info, dict):
                raise ConvertError("動画の情報を取得できませんでした。時間をおいて、もう一度試してください")
            lang, is_auto, url = check_info(info, quiet.warnings)
            body = ydl.urlopen(url).read().decode("utf-8", "replace")
    except DownloadError as e:
        raise ConvertError(explain_download_error(str(e))) from e
    return info, lang, is_auto, body


# --------------------------------------------------------------------------- 字幕 → 文章


CUE_TIME = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})[.,]\d+\s+-->")
TAG = re.compile(r"<[^>]+>")
SOUND_TAG = re.compile(r"^\[[^\]]*\]$")  # [music] [applause] など、音の注記だけの行


def parse_vtt(text: str) -> list[tuple[int, str]]:
    """VTT を（開始秒, 1行）の並びにする。自動字幕の「同じ行が次の字幕にも残る」重なりは、1回にする。"""
    lines: list[tuple[int, str]] = []
    start = 0
    previous = ""
    for raw in text.splitlines():
        m = CUE_TIME.match(raw.strip())
        if m:
            start = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            continue
        if "-->" in raw or raw.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")):
            continue
        line = " ".join(html.unescape(TAG.sub("", raw)).split())
        if not line or SOUND_TAG.match(line) or line == previous:
            continue
        lines.append((start, line))
        previous = line
    return lines


def clock(seconds: int) -> str:
    h, rest = divmod(max(0, int(seconds)), 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def paragraphs(lines: list[tuple[int, str]], chapters: list[dict] | None = None) -> list[tuple[int, str, bool]]:
    """（開始秒, 文章, 見出しか）の段落にする。PARAGRAPH_SECONDS ごとに区切り、章があれば見出しを入れる。"""
    marks = sorted(
        (int(c.get("start_time") or 0), str(c.get("title") or "").strip())
        for c in (chapters or [])
        if isinstance(c, dict) and str(c.get("title") or "").strip()
    )
    out: list[tuple[int, str, bool]] = []
    current: list[str] = []
    began = 0
    next_mark = 0

    def flush() -> None:
        nonlocal current
        if current:
            out.append((began, " ".join(current), False))
            current = []

    for start, line in lines:
        while next_mark < len(marks) and marks[next_mark][0] <= start:
            flush()
            out.append((marks[next_mark][0], marks[next_mark][1], True))
            began = start
            next_mark += 1
        if current and start - began >= PARAGRAPH_SECONDS:
            flush()
        if not current:
            began = start
        current.append(line)
    flush()
    return out


# --------------------------------------------------------------------------- PDF


def duration_text(seconds: float) -> str:
    return clock(int(seconds))


def build_html(info: dict, url: str, lang: str, is_auto: bool, paras: list[tuple[int, str, bool]]) -> str:
    """文字起こしの PDF にする HTML。外から来た文字は、すべてエスケープする。しおりは、動画のタイトル1つだけ。"""
    e = html.escape
    title = str(info.get("title") or "（タイトルなし）")
    caption_kind = "YouTube の自動字幕（音声認識）" if is_auto else "投稿者がつけた字幕"
    note = (
        "この文章は、動画の音声を文字にしたものではなく、YouTube の自動字幕（音声認識）です。聞き間違い"
        "（とくに固有名詞・専門用語・数字）を含みます。動画のタイトル・説明文の綴りを手がかりに、文脈から補って読んでください。"
        if is_auto
        else "この文章は、投稿者がつけた字幕です。実際の音声と、言い回しが違うことがあります。"
    )
    description = str(info.get("description") or "").strip()
    if len(description) > DESCRIPTION_MAX:
        description = description[:DESCRIPTION_MAX] + "…"
    body = []
    for start, text, heading in paras:
        if heading:
            body.append(f'<p class="chap"><strong>■ {e(text)}</strong> <span class="t">[{clock(start)}]</span></p>')
        else:
            body.append(f'<p><span class="t">[{clock(start)}]</span> {e(text)}</p>')
    meta = [
        ("チャンネル", str(info.get("channel") or info.get("uploader") or "不明")),
        ("URL", url),
        ("長さ", duration_text(info.get("duration") or 0)),
        ("字幕", f"{caption_kind}（{lang}）"),
    ]
    upload = str(info.get("upload_date") or "")
    if re.fullmatch(r"\d{8}", upload):
        meta.append(("公開日", f"{upload[:4]}-{upload[4:6]}-{upload[6:]}"))
    rows = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in meta)
    desc = ""
    if description:
        desc = f'<p class="lab"><strong>動画の説明文</strong>（綴りの手がかり）</p><pre>{e(description)}</pre>'
    return f"""<!doctype html><html lang="{e(lang)}"><head><meta charset="utf-8"><title>{e(title)}</title><style>
body{{font-family:'Noto Sans CJK JP','Yu Gothic','Meiryo',sans-serif;font-size:10.5pt;line-height:1.7;color:#111}}
h1{{font-size:16pt;margin:0 0 .6em}} table{{border-collapse:collapse;margin:.4em 0 1em}}
th{{text-align:left;padding:.1em 1em .1em 0;color:#444;font-weight:600;white-space:nowrap}} td{{word-break:break-all}}
.note{{border:1px solid #999;padding:.5em .8em;margin:0 0 1em}} .t{{color:#666;font-size:9pt}}
.chap{{margin-top:1.2em}} pre{{white-space:pre-wrap;font:inherit;font-size:9pt;color:#333}} .lab{{margin:1em 0 .2em}}
</style></head><body><h1>{e(title)}</h1><table>{rows}</table><p class="note">{e(note)}</p>{desc}
<p class="lab"><strong>文字起こし</strong></p>{"".join(body)}</body></html>"""


def render_pdf(page_html: str, dest: Path) -> None:
    """HTML を PDF にする（Chromium）。ネットワークには出ない。見出しは、しおりになる。`text_to_pdf.py` も使う。"""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as p:
            import os

            browser = p.chromium.launch(executable_path=os.environ.get("DOPAGAKI_CHROMIUM") or None)
            try:
                page = browser.new_page()
                page.route("**/*", lambda route: route.abort())  # 字幕は外から来た文字。何も読み込ませない
                page.set_content(page_html, wait_until="load")
                page.pdf(
                    path=str(dest),
                    format="A4",
                    print_background=True,
                    outline=True,
                    tagged=True,
                    margin={"top": "16mm", "bottom": "16mm", "left": "16mm", "right": "16mm"},
                )
            finally:
                browser.close()
    except PlaywrightError as e:
        print(f"本文を PDF にできませんでした: {str(e).splitlines()[0][:300]}", file=sys.stderr)
        raise ConvertError(f"PDF にできませんでした（{web_to_pdf.explain_browser_error(str(e))}）") from e


# --------------------------------------------------------------------------- 取り込み


def convert(url: str, name: str, inbox: Path, output: Path, urls: list[str] | None = None) -> Path:
    """動画の字幕を `inbox/<名前>.pdf` にして、出どころを `output/video/<名前>/source.json` に残す。"""
    video_id, url = parse_video_url(url)
    info, lang, is_auto, body = fetch_caption(video_id)
    lines = parse_vtt(body)
    if not lines:
        raise ConvertError("字幕の中身が空でした（取り込めません）")
    paras = paragraphs(lines, info.get("chapters"))
    dest = inbox / f"{name}.pdf"
    tmp = inbox / f"{name}.pdf.tmp"
    inbox.mkdir(exist_ok=True)
    try:
        render_pdf(build_html(info, url, lang, is_auto, paras), tmp)
        pages = web_to_pdf.page_count(tmp)
        if pages > web_to_pdf.MAX_PAGES:
            raise ConvertError(f"ページ数が多すぎます（{pages}ページ。上限 {web_to_pdf.MAX_PAGES}）")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    folder = output / "video" / name
    folder.mkdir(parents=True, exist_ok=True)
    source = {
        "url": url,
        "kind": "video",
        "title": str(info.get("title") or ""),
        "channel": str(info.get("channel") or info.get("uploader") or ""),
        "duration": int(info.get("duration") or 0),
        "caption": {"language": lang, "auto": is_auto},
        "fetched": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    (folder / "source.json").write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    return dest


def main(argv: list[str] | None = None) -> int:
    import argparse

    import start

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="YouTube の動画の字幕を PDF にして、inbox に置く")
    p.add_argument("--url", required=True, help="YouTube の動画の URL")
    p.add_argument("--name", help="名前（省くと、動画のタイトルから作る）")
    args = p.parse_args(argv)
    try:
        video_id, url = parse_video_url(args.url)
        info = fetch_info(video_id)
        check_info(info)
        name = clean_name(args.name or "") or clean_name(str(info.get("title") or "")) or f"video-{video_id}"
        web_to_pdf.write_request(start.INBOX, name, url, kind="video")
    except ValueError as e:  # ConvertError も ValueError
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    failures = 0
    for done, error in web_to_pdf.convert_pending(start.INBOX, start.OUTPUT):
        print(f"{done}: " + ("PDF にしました" if error is None else f"変換できませんでした: {error}"))
        failures += error is not None
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

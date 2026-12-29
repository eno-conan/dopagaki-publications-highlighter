"""output/ の中の置き場所。出どころ（PDF を置いたもの / Web ページの URL から作ったもの）ごとに、フォルダを分ける。

    output/pdf/<名前>/   inbox に置かれた PDF（雑誌・書籍など）
    output/url/<名前>/   Web ページの URL から作った資料（source.json が出どころ）
    output/video/<名前>/ YouTube の動画の字幕から作った資料（source.json が出どころ）
    output/text/<名前>/  貼り付けたテキスト・テキストファイルから作った資料（source.json が出どころ）

名前は、4つの出どころをまたいで重ならない（取り込むときに、同じ名前を断る）。
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path

from core import repo_guard

KINDS = ("pdf", "url", "video", "text")
LABELS = {"pdf": "PDF", "url": "URL", "video": "動画", "text": "テキスト"}


RETRY_WAIT = 0.05  # 相手（読んでいる・書いている側）が終わるのを待つ間隔（秒）
WRITE_TRIES = 10
READ_TRIES = 4


def write_atomic(path: Path, text: str) -> None:
    """書きかけを誰にも見せずに、ファイルを書き換える（一時ファイルに書いてから、名前を付け替える）。

    Windows では、読んでいる最中のファイルに付け替えると断られるので、少し待ってやり直す。
    リモートは、GCS のマウントで名前の変更が安全とは限らないので、直接書く。
    """
    if repo_guard.is_remote():
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        for left in reversed(range(WRITE_TRIES)):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if not left:
                    raise
                time.sleep(RETRY_WAIT)
    finally:
        tmp.unlink(missing_ok=True)


def read_plan(path: Path) -> dict:
    """articles.json を読む。書きかけに当たったら、少し待って読み直す（Claude は write_atomic を通さずに書く）。"""
    for left in reversed(range(READ_TRIES)):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, PermissionError):
            if not left:
                raise
            time.sleep(RETRY_WAIT)
    raise AssertionError("ここには来ない")


def find_book(output: Path, name: str) -> Path:
    """本・号のフォルダ。あればその場所、無ければ（これから作る PDF のものとして）output/pdf/<名前>/。"""
    for kind in KINDS:
        folder = output / kind / name
        if folder.exists():
            return folder
    return output / "pdf" / name


def book_exists(output: Path, name: str) -> bool:
    return any((output / kind / name).exists() for kind in KINDS)


def book_folders(output: Path) -> list[Path]:
    """全部の本・号のフォルダ（名前順）。"""
    found = []
    for kind in KINDS:
        root = output / kind
        if root.is_dir():
            found += [p for p in root.iterdir() if p.is_dir()]
    return sorted(found, key=lambda p: p.name)


def in_article_order(folder: Path, sub: str) -> list[Path]:
    """summaries/・references/ などの JSON を、articles.json の記事の順に。一覧に無いものは、後ろに名前順で。

    ファイル名の文字順では、p16-20 が p9-15 より先になる。
    """
    files = {p.stem: p for p in (folder / sub).glob("*.json")}
    order: list[str] = []
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        order = [a["id"] for a in json.loads((folder / "articles.json").read_text(encoding="utf-8"))["articles"]]
    return [files[i] for i in order if i in files] + [files[i] for i in sorted(files) if i not in order]


def book_kind(folder: Path) -> str:
    """出どころ（pdf / url / video / text）。フォルダの親の名前。"""
    return folder.parent.name if folder.parent.name in KINDS else "pdf"


def migrate(output: Path) -> list[str]:
    """古い置き場所（output/<名前>/）を、出どころごとのフォルダへ移す。移した名前を返す。

    source.json があれば url、無ければ pdf。
    """
    moved = []
    if not output.is_dir():
        return moved
    for folder in sorted(p for p in output.iterdir() if p.is_dir()):
        if folder.name in KINDS or folder.name.startswith("."):
            continue
        kind = "url" if (folder / "source.json").is_file() else "pdf"
        dest = output / kind / folder.name
        if dest.exists():
            continue  # 同じ名前が両方にあるときは、触らない（人が見る）
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.rename(folder, dest)
        moved.append(f"{kind}/{folder.name}")
    return moved


def source_of(folder: Path) -> dict:
    """URL 由来の出どころ（source.json）。無ければ空。"""
    try:
        data = json.loads((folder / "source.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}

"""「質問して確かめる」で、人が質問に書いた URL の中身を読む（`ui/chat.py` が、Claude に添える）。

- Claude にはツールを許可しないまま、このプログラムが取りに行く
- 読むのは、人の質問にある URL だけ（Claude の答え・資料の参考文献の URL は、読みに行かない）
- 認証は付けない（非公開のリポジトリ・ログインが要るページは、読めない）。`gh` の認証も使わない
- 内部ネットワーク・ループバック・メタデータ用のアドレスは、転送先も含めて断る
- GitHub のリポジトリの URL は、ファイル名の一覧・README・主な設定ファイルを読む（コードは、ファイルの URL のとき）
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit

from check_links import BROWSER_UA, ascii_url, classify
from web_to_pdf import is_public_host

MAX_URLS = 3  # 1回の質問で読む URL（新しい質問のものから）
MAX_PAGE = 20000  # 1つの URL から Claude に渡す字数
MAX_TOTAL = 30000
MAX_FILE = 4000  # GitHub の README・設定ファイル1つから渡す字数
MAX_BODY = 2 * 1024 * 1024
MAX_FILES = 300  # GitHub のファイル名の一覧に載せる数
TIMEOUT = 10

_URL = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+")
_TRAILING = ".,:;!?'()[]"
_REPO = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/tree/([\w.-]+))?/?")
_BLOB = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/blob/([^?#]+)(?:[?#].*)?")
_CONFIG = (
    "pubspec.yaml",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
    "Gemfile",
    "composer.json",
)
# ファイルの一覧に並べないもの（画像など）と、後ろに回すフォルダ（各OSの雛形。コードより先に並ぶと、コードが切れる）
_BINARY = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".ttf", ".otf", ".mp3", ".mp4", ".pdf", ".zip", ".jar")
_LAST = ("android/", "ios/", "linux/", "macos/", "windows/", "web/", "assets/", ".")
_TEXT_TYPES = ("json", "xml", "yaml", "toml", "javascript")


class Refused(ValueError):
    """読みに行かない・渡さないもの。文が、そのまま理由になる。"""


@dataclass
class Response:
    status: int
    url: str
    content_type: str
    body: str


def find_urls(messages: list[dict]) -> list[str]:
    """人の質問に書かれた URL を、新しい質問から順に。"""
    found: list[str] = []
    for m in reversed(messages):
        if m["role"] == "user":
            found += [u.rstrip(_TRAILING) for u in _URL.findall(m["text"])]
    return list(dict.fromkeys(found))[:MAX_URLS]


def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or parts.username or parts.password or not parts.hostname:
        raise Refused("この形の URL は、読めません")
    if not is_public_host(parts.hostname):
        raise Refused("公開されているアドレスではないので、読みません")


class PublicRedirects(urllib.request.HTTPRedirectHandler):
    """転送先も、公開アドレスであることを確かめる。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http_get(url: str) -> Response:
    check_url(url)
    req = urllib.request.Request(ascii_url(url), headers={"User-Agent": BROWSER_UA, "Accept-Language": "ja,en;q=0.8"})
    with urllib.request.build_opener(PublicRedirects).open(req, timeout=TIMEOUT) as res:
        ctype = res.headers.get("Content-Type", "")
        raw = res.read(MAX_BODY)
        charset = res.headers.get_content_charset()
        if not charset:
            meta = re.search(rb"charset=[\"']?([\w-]+)", raw[:4096])
            charset = meta[1].decode("ascii") if meta else "utf-8"
        try:
            body = raw.decode(charset, errors="replace")
        except LookupError:
            body = raw.decode("utf-8", errors="replace")
        return Response(res.status, res.url, ctype, body)


class _Text(HTMLParser):
    """画面に出る文字だけを集める。`<main>`・`<article>` の中は、別にも集める。"""

    SKIP = frozenset({"script", "style", "template", "noscript", "svg", "nav", "header", "footer", "aside", "form"})
    BLOCK = frozenset({"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "section", "title"})
    MAIN = frozenset({"main", "article"})

    def __init__(self):
        super().__init__()
        self.all: list[str] = []
        self.main: list[str] = []
        self.skip = 0
        self.inside = 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in self.SKIP
        self.inside += tag in self.MAIN
        if tag in self.BLOCK:
            self.handle_data("\n")

    def handle_endtag(self, tag):
        if tag in self.BLOCK:
            self.handle_data("\n")
        self.skip -= tag in self.SKIP and self.skip > 0
        self.inside -= tag in self.MAIN and self.inside > 0

    def handle_data(self, data):
        if not self.skip:
            self.all.append(data)
            if self.inside:
                self.main.append(data)


def _tidy(parts: list[str]) -> str:
    lines = (" ".join(line.split()) for line in "".join(parts).splitlines())
    return "\n".join(line for line in lines if line)


def _read(url: str, get) -> str:
    res = get(url)
    ctype = res.content_type.split(";")[0].strip().lower()
    is_html = "html" in ctype
    if not (is_html or not ctype or ctype.startswith("text/") or any(t in ctype for t in _TEXT_TYPES)):
        raise Refused(f"文字として読めない形式です（{ctype}）")
    result = classify(res.status, res.url, res.body if is_html else "", url)
    if result.status != "ok":
        reason = "ログインが必要なページです" if result.status == "login" else "ページがありません"
        raise Refused(f"{reason}（{result.note}）")
    if not is_html:
        return res.body
    parser = _Text()
    parser.feed(res.body)
    parser.close()
    main = _tidy(parser.main)
    text = main if len(main) >= 20 else _tidy(parser.all)
    if not text:
        raise Refused("本文が取れませんでした（JavaScript で表示するページかもしれません）")
    return text


def _repo(owner: str, name: str, ref: str | None, get) -> str:
    api = f"https://api.github.com/repos/{owner}/{name}"
    if not ref:
        ref = str(json.loads(get(api).body)["default_branch"])
    tree = json.loads(get(f"{api}/git/trees/{ref}?recursive=1").body)["tree"]
    files = [str(e["path"]) for e in tree if e.get("type") == "blob"]
    listed = sorted((f for f in files if not f.lower().endswith(_BINARY)), key=lambda f: f.startswith(_LAST))
    shown = listed[:MAX_FILES]
    parts = ["ファイルの一覧（中身を渡していないファイルは、その URL を書けば読めます）:", *shown]
    if len(listed) > len(shown):
        parts.append(f"（ほか {len(listed) - len(shown)} 件）")
    readme = [f for f in files if "/" not in f and f.lower().startswith("readme")][:1]
    # README と設定ファイルを先に置く（長いときに切られるのは、ファイルの一覧の後ろ）
    wanted = readme + [f for f in _CONFIG if f in files]
    contents = []
    for path in wanted[:4]:
        body = get(f"https://raw.githubusercontent.com/{owner}/{name}/{ref}/{path}").body
        contents.append(f"--- {path} ---\n{body[:MAX_FILE]}")
    return "\n".join([*contents, *parts])


def _page(url: str, get) -> str:
    if m := _BLOB.fullmatch(url):
        return _read(f"https://raw.githubusercontent.com/{m[1]}/{m[2]}/{m[3]}", get)
    if m := _REPO.fullmatch(url):
        return _repo(m[1], m[2], m[3], get)
    return _read(url, get)


def _why(error: Exception) -> str:
    if isinstance(error, Refused):
        return str(error)
    if isinstance(error, urllib.error.HTTPError):
        if error.code == 404:
            return "非公開か、ありません（404）"
        if error.code in (401, 403, 429):
            return f"アクセスを断られました（{error.code}。GitHub は、回数の制限のこともあります）"
        return f"相手のサイトがエラーを返しました（{error.code}）"
    if isinstance(error, (urllib.error.URLError, OSError)):
        return "つながりませんでした"
    return "内容を読み取れませんでした"


def material(messages: list[dict], get=http_get) -> str:
    """質問にある URL の中身（読めなかったものは、理由）。URL が無ければ空。"""
    parts: list[str] = []
    left = MAX_TOTAL
    for url in find_urls(messages):
        try:
            text = _page(url, get)
            if len(text) > min(MAX_PAGE, left):
                text = text[: max(min(MAX_PAGE, left), 0)] + "\n（長いので、ここまで）"
            left -= len(text)
        except (ValueError, KeyError, TypeError, OSError) as e:  # URLError・HTTPError は OSError
            text = f"読めませんでした: {_why(e)}"
        parts.append(f"## {url}\n\n{text}")
    return "\n\n".join(parts)

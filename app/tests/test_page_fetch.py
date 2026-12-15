"""「質問して確かめる」で、質問に書いた URL の中身を読む（ui/page_fetch.py）。ネットワークにはつながない。"""

from __future__ import annotations

import json
import urllib.error

import pytest

from ui import chat, page_fetch

REPO = "https://github.com/me/app"
API = "https://api.github.com/repos/me/app"
RAW = "https://raw.githubusercontent.com/me/app"


def fake(pages: dict):
    """URL → 本文（文字列か、(Content-Type, 本文)）。無い URL は 404。"""
    seen: list[str] = []

    def get(url):
        seen.append(url)
        if url not in pages:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        found = pages[url]
        ctype, body = found if isinstance(found, tuple) else ("text/plain", found)
        return page_fetch.Response(200, url, ctype, body)

    get.seen = seen
    return get


def user(text):
    return {"role": "user", "text": text}


def test_urls_come_from_the_persons_messages_newest_first():
    messages = [
        user("https://a.example/1 を見て"),
        {"role": "assistant", "text": "https://claude.example/ignored"},
        user(f"{REPO}ここなら確認できるはず。（https://b.example/x?q=1）。https://a.example/1"),
    ]
    assert page_fetch.find_urls(messages) == [REPO, "https://b.example/x?q=1", "https://a.example/1"]


def test_only_the_first_few_urls_are_read():
    text = " ".join(f"https://a.example/{i}" for i in range(10))
    assert len(page_fetch.find_urls([user(text)])) == page_fetch.MAX_URLS


def test_no_url_reads_nothing():
    get = fake({})
    assert page_fetch.material([user("一体資産って何")], get) == ""
    assert get.seen == []


def test_html_page_gives_the_article_text_without_scripts():
    body = (
        "<html><head><title>題</title><style>x{}</style></head><body><nav>メニュー</nav>"
        "<article><h1>見出し</h1><p>本文の<b>説明</b>です。</p><script>alert(1)</script></article></body></html>"
    )
    text = page_fetch.material(
        [user("https://blog.example/post")], fake({"https://blog.example/post": ("text/html", body)})
    )
    assert "https://blog.example/post" in text
    assert "見出し\n本文の説明です。" in text
    for gone in ("alert", "x{}", "メニュー"):
        assert gone not in text


def test_github_repo_gives_file_names_readme_and_config_files():
    get = fake(
        {
            API: json.dumps({"default_branch": "main", "private": False}),
            f"{API}/git/trees/main?recursive=1": json.dumps(
                {
                    "tree": [
                        {"path": "README.md", "type": "blob"},
                        {"path": "pubspec.yaml", "type": "blob"},
                        {"path": "lib", "type": "tree"},
                        {"path": "lib/main.dart", "type": "blob"},
                    ]
                }
            ),
            f"{RAW}/main/README.md": "アプリの説明",
            f"{RAW}/main/pubspec.yaml": "name: coffee",
        }
    )
    text = page_fetch.material([user(f"{REPO}.git/")], get)
    assert "lib/main.dart" in text
    assert "アプリの説明" in text and "name: coffee" in text
    assert f"{RAW}/main/lib/main.dart" not in get.seen  # コードは、ファイルの URL を貼ったときだけ


def test_github_file_url_gives_the_file():
    get = fake({f"{RAW}/main/lib/main.dart": "void main() {}"})
    assert "void main() {}" in page_fetch.material([user(f"{REPO}/blob/main/lib/main.dart")], get)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (404, "非公開か、ありません"),
        (403, "回数の制限"),
        (500, "500"),
    ],
)
def test_unreadable_url_says_why(error, reason):
    def get(url):
        raise urllib.error.HTTPError(url, error, "x", None, None)

    text = page_fetch.material([user(REPO)], get)
    assert "読めませんでした" in text and reason in text


def test_login_page_is_not_passed_as_content():
    def get(url):
        return page_fetch.Response(200, "https://a.example/login?next=x", "text/html", "<p>ID とパスワード</p>")

    text = page_fetch.material([user("https://a.example/members")], get)
    assert "読めませんでした" in text and "パスワード" not in text


def test_binary_content_is_refused():
    get = fake({"https://a.example/a.pdf": ("application/pdf", "%PDF-1.7")})
    text = page_fetch.material([user("https://a.example/a.pdf")], get)
    assert "読めませんでした" in text and "%PDF" not in text


def test_long_pages_are_cut():
    get = fake({"https://a.example/big": "あ" * 100000})
    assert len(page_fetch.material([user("https://a.example/big")], get)) < page_fetch.MAX_PAGE + 500


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/api",
        "http://localhost/",
        "http://169.254.169.254/computeMetadata/v1/",
        "http://10.0.0.1/",
        "http://user:pw@93.184.216.34/",
        "file:///etc/passwd",
    ],
)
def test_internal_addresses_are_refused_before_connecting(url):
    with pytest.raises(page_fetch.Refused):
        page_fetch.check_url(url)


def test_redirect_to_an_internal_address_is_refused():
    handler = page_fetch.PublicRedirects()
    with pytest.raises(page_fetch.Refused):
        handler.redirect_request(None, None, 302, "Found", {}, "http://169.254.169.254/")


def test_ask_gives_the_page_to_claude():
    seen = []
    chat.ask(
        "消費税",
        "資料の中身",
        [user("https://a.example/ を読んで")],
        runner=lambda p: seen.append(p) or "はい",
        fetcher=lambda messages: "## https://a.example/\n\nページの中身",
    )
    prompt = seen[0]
    assert "ページの中身" in prompt
    assert prompt.index("<<<URL") < prompt.index("<<<質問")


def test_ask_without_url_has_no_url_block():
    seen = []
    chat.ask("消費税", "資料の中身", [user("何？")], runner=lambda p: seen.append(p) or "はい")
    assert "<<<URL\n" not in seen[0]


def test_source_files_stay_in_the_list_of_a_big_repo():
    noise = [f"android/app/src/main/res/mipmap/{i:04}.xml" for i in range(400)]
    noise += [f"assets/images/{i:04}.png" for i in range(400)]
    tree = [{"path": p, "type": "blob"} for p in [*noise, "lib/main.dart", "lib/ui/cart_page.dart"]]
    get = fake(
        {
            API: json.dumps({"default_branch": "main"}),
            f"{API}/git/trees/main?recursive=1": json.dumps({"tree": tree}),
        }
    )
    text = page_fetch.material([user(REPO)], get)
    assert "lib/main.dart" in text and "lib/ui/cart_page.dart" in text
    assert ".png" not in text  # 画像などは、名前を並べない

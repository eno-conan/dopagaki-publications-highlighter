"""画面の HTML が、フロントエンドのチェック表（.claude/skills/frontend-checklist/）の「自動」の項目を満たすかのテスト。

PAGES のすべてのページを対象にする。新しいページを足すと、自動でここの対象に入る。
応答ヘッダの項目は、サーバーを立てる test_web.py で確かめる。
"""

from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser

import pytest

from ui import web_pages


class Collector(HTMLParser):
    """タグの並びと属性を集める（<script> の中身はタグとして数えない）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, {k: v or "" for k, v in attrs}))
        self._in_title = tag == "title"

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def render(path: str) -> str:
    return web_pages.render_page(path, "token")


def parse(path: str) -> tuple[str, Collector]:
    html = render(path)
    c = Collector()
    c.feed(html)
    return html, c


PATHS = [*web_pages.PAGES]


@pytest.mark.parametrize("path", PATHS)
def test_doctype_lang_and_charset_come_first(path):
    html, c = parse(path)
    assert html.lower().startswith("<!doctype html>")
    names = [t for t, _ in c.tags]
    assert names[:3] == ["html", "head", "meta"]
    assert c.tags[0][1].get("lang") == "ja"
    assert c.tags[2][1].get("charset", "").lower() == "utf-8"  # head の最初が charset


@pytest.mark.parametrize("path", PATHS)
def test_viewport_does_not_block_zoom(path):
    _, c = parse(path)
    viewports = [a["content"] for t, a in c.tags if t == "meta" and a.get("name") == "viewport"]
    assert len(viewports) == 1
    content = viewports[0].replace(" ", "")
    assert "width=device-width" in content
    assert "user-scalable=no" not in content and "user-scalable=0" not in content
    assert "maximum-scale" not in content


def test_titles_are_present_and_differ_between_pages():
    titles = [parse(p)[1].title.strip() for p in PATHS]
    assert all(titles)
    assert len(set(titles)) == len(titles), titles


@pytest.mark.parametrize("path", PATHS)
def test_ids_are_unique_and_there_is_one_h1(path):
    _, c = parse(path)
    dups = [k for k, n in Counter(a["id"] for _, a in c.tags if "id" in a).items() if n > 1]
    assert dups == []
    assert sum(1 for t, _ in c.tags if t == "h1") == 1


@pytest.mark.parametrize("path", PATHS)
def test_scripts_are_inline_at_the_end_of_body(path):
    html, c = parse(path)
    scripts = [a for t, a in c.tags if t == "script"]
    assert scripts and all("src" not in a for a in scripts)  # 外部のスクリプトを読まない
    assert re.search(r"<script>.*</script></body></html>\s*$", html, re.S)  # body の最後


@pytest.mark.parametrize("path", PATHS)
def test_no_external_stylesheets_or_resources(path):
    _, c = parse(path)
    for tag, a in c.tags:
        if tag == "link":
            assert a.get("rel") != "stylesheet", a
        for attr in ("src", "srcset"):
            assert not re.match(r"(https?:)?//", a.get(attr, "")), (tag, a)


@pytest.mark.parametrize("path", PATHS)
def test_new_tab_links_have_noopener(path):
    """HTML と、JS の中で組み立てるリンクの両方を見る。"""
    html, _ = parse(path)
    for m in re.finditer(r"""target=\\?["']?_blank\\?["']?([^>]*)""", html):
        assert "noopener" in m.group(1), m.group(0)

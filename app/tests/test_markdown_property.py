"""要約の Markdown → HTML（core/markdown_lite.py）の安全性と形の性質のテスト（Hypothesis が入力を作る）。

個別の例は test_markdown_lite.py。

要約は、Issue や Web ページから来た文章を、そのまま画面に出す。だから、どんな文章でも次が守られることを確かめる。
1. 例外にならず、HTML は、出してよいタグと属性だけでできている（`<script>`・`onerror=`・`javascript:` を通さない）
2. タグの開きと閉じが、対応している
3. 記法を含まない普通の文章は、`<` や `&` を含んでいても、画面に出る文字が元と同じになる
"""

from __future__ import annotations

from html import unescape
from html.parser import HTMLParser

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from core import markdown_lite as md

SETTINGS = settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])

# 出してよいタグと、そのタグに付けてよい属性
ALLOWED = {
    "p": {"class"}, "br": set(), "strong": set(), "em": set(), "code": set(), "blockquote": set(),
    "h3": set(), "h4": set(), "h5": set(), "h6": set(),
    "ul": set(), "ol": {"start"}, "li": set(),
    "a": {"href", "target", "rel"}, "span": {"class"},
    "details": {"class"}, "summary": set(),
    "div": {"class", "role", "aria-label", "tabindex"}, "pre": {"class", "role", "aria-label", "tabindex"},
    "table": set(), "thead": set(), "tbody": set(), "tr": set(), "th": {"scope"}, "td": set(),
}  # fmt: skip
VOID = {"br"}

FRAGMENTS = [
    "# 見出し", "## 小見出し", "> 引用", "> [!NOTE]", "> [!WARNING]", "- 項目", "  - 入れ子", "1. 番号", "10) 番号",
    "| a | b |", "|---|---|", "| 1 | 2 |", "<details>", "<summary>題</summary>", "</details>",
    "```", "```python", "~~~", "**太字**", "*斜体*", "`コード`", "[リンク](https://example.com/a?b=1&c=2)",
    "[悪](javascript:alert)", "[悪](data:text/html,x)", "[悪](//evil.example/x)",
    "[悪](https://x.y/\" onmouseover=\"alert(1))", "<script>alert(1)</script>", "<img src=x onerror=alert(1)>",
    "<a href=\"javascript:alert(1)\">x</a>", "&lt;b&gt;", "&", "<", ">", "\"", "'", "日本語の文", "text", " ",
    "**", "*", "`", "[", "](", "|",
]  # fmt: skip
MARKDOWN = st.lists(st.sampled_from(FRAGMENTS), max_size=14).flatmap(
    lambda parts: st.lists(st.sampled_from(["\n", "\n\n", " ", ""]), min_size=len(parts), max_size=len(parts)).map(
        lambda seps: "".join(p + s for p, s in zip(parts, seps, strict=True))
    )
)


class Audit(HTMLParser):
    """出力のタグを調べる。許可されていないタグ・属性・リンク先があれば記録し、開きと閉じの対応も見る。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.problems: list[str] = []
        self.stack: list[str] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED:
            self.problems.append(f"許可されていないタグ <{tag}>")
            return
        for name, value in attrs:
            if name not in ALLOWED[tag]:
                self.problems.append(f"許可されていない属性 {tag}[{name}]")
            if name == "href" and not (value or "").startswith(("https://", "http://")):
                self.problems.append(f"http(s) でないリンク {value!r}")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack.pop() != tag:
            self.problems.append(f"閉じタグ </{tag}> が対応していない")

    def handle_data(self, data):
        self.text.append(data)


def audit(html: str) -> Audit:
    a = Audit()
    a.feed(html)
    a.close()
    if a.stack:
        a.problems.append(f"閉じていないタグ {a.stack}")
    return a


@SETTINGS
@given(MARKDOWN)
def test_rendered_html_only_has_allowed_tags_and_links(text):
    """性質1・2: 出してよいタグ・属性・リンクだけで、開きと閉じが対応している。"""
    assert audit(md.render(text)).problems == []


@SETTINGS
@given(st.text(max_size=60))
def test_any_text_is_safe_even_when_it_is_random(text):
    """文字化けや想定外の文字でも、例外にならず、安全な HTML になる。"""
    assert audit(md.render(text)).problems == []
    assert audit(md.render_inline(text)).problems == []


@SETTINGS
@given(
    st.text(st.sampled_from(list("abc日本語 <>&\"'")), min_size=1, max_size=30)
    .map(str.strip)
    .filter(lambda t: t and t[0] != ">")  # 行頭の > は、引用の記法
)
def test_plain_text_is_shown_as_it_was_written(text):
    """性質3: 記法を含まない1行の文章は、`<`・`&`・引用符を含んでいても、画面に出る文字が元と同じ。"""
    a = audit(md.render(text))
    assert a.problems == []
    assert unescape("".join(a.text)) == text

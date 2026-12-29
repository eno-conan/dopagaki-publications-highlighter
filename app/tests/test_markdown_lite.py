"""要約用の Markdown 変換（markdown_lite）のテスト。GitHub と同じ書き方が、同じ形になること・HTML を通さないこと。"""

from __future__ import annotations

import pytest

from core import markdown_lite as md


def test_paragraphs_are_split_by_blank_lines():
    assert md.render("一つ目。\n\n二つ目。") == "<p>一つ目。</p><p>二つ目。</p>"


def test_lines_in_one_paragraph_keep_their_line_breaks():
    assert md.render("一行目\n二行目") == "<p>一行目<br>二行目</p>"


def test_inline_bold_italic_code_and_link():
    html = md.render_inline("**太字** と *斜体* と `a*b*c` と [公式](https://example.com/x)")
    assert "<strong>太字</strong>" in html
    assert "<em>斜体</em>" in html
    assert "<code>a*b*c</code>" in html  # コードの中は、記法として読まない
    assert 'href="https://example.com/x"' in html and 'rel="noopener noreferrer"' in html


def test_lists_become_ul_and_ol():
    assert md.render("- A\n- **B**") == "<ul><li>A</li><li><strong>B</strong></li></ul>"
    assert md.render("1. A\n2. B") == "<ol><li>A</li><li>B</li></ol>"


def test_a_list_ends_at_a_blank_line_and_the_next_paragraph_follows():
    assert md.render("- A\n\n本文") == "<ul><li>A</li></ul><p>本文</p>"


@pytest.mark.parametrize(
    ("kind", "css", "label"),
    [
        ("NOTE", "note", "ノート"),
        ("TIP", "tip", "ヒント"),
        ("IMPORTANT", "important", "重要"),
        ("WARNING", "warning", "警告"),
        ("CAUTION", "caution", "注意"),
    ],
)
def test_github_alerts_become_labelled_boxes(kind, css, label):
    html = md.render(f"> [!{kind}]\n> 中身です。\n> 二行目。")
    assert f'class="malert malert-{css}"' in html and 'role="note"' in html
    assert f'<p class="malert-title">{label}</p>' in html  # 色だけでなく、言葉でも種類が分かる
    assert "<p>中身です。<br>二行目。</p>" in html


def test_alert_name_is_case_insensitive_and_body_can_have_a_list():
    html = md.render("> [!tip]\n> 先に読む:\n>\n> - A\n> - B")
    assert "malert-tip" in html and "<ul><li>A</li><li>B</li></ul>" in html


def test_plain_quote_is_a_blockquote_not_an_alert():
    assert md.render("> 引用です") == "<blockquote><p>引用です</p></blockquote>"
    assert "malert" not in md.render("> [!UNKNOWN]\n> 中身")  # 知らない種類は、ふつうの引用


def test_headings_are_smaller_than_the_chapter_title():
    assert md.render("### 小見出し") == "<h5>小見出し</h5>"
    assert md.render("# 大") == "<h3>大</h3>"


@pytest.mark.parametrize(
    "evil",
    [
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(1)>",
        "[x](javascript:alert(1))",
        "[x](data:text/html;base64,AAAA)",
        '**<b onclick="x">**',
        "`<script>`",
        "> [!NOTE]\n> <iframe src=//evil></iframe>",
    ],
)
def test_html_and_non_http_links_never_pass_through(evil):
    html = md.render(evil)
    for bad in ("<script", "<img", "<iframe", "<b ", 'href="javascript', 'href="data'):
        assert bad not in html


def test_link_text_and_url_are_escaped():
    html = md.render_inline('[a<b>](https://e.com/?q="x"&y=1)')
    assert "<b>" not in html
    assert 'href="https://e.com/?q=&quot;x&quot;&amp;y=1"' in html


def test_empty_text_gives_empty_html():
    assert md.render("") == "" and md.render("  \n\n") == ""


def test_table_becomes_a_scrollable_region_with_column_headers():
    html = md.render("| 指標 | 値 |\n| --- | :---: |\n| 件数 | **12** |\n| 日数 | 0.8 |")
    assert html.startswith('<div class="mtable" role="region" aria-label="表" tabindex="0"><table>')
    assert '<th scope="col">指標</th><th scope="col">値</th>' in html
    assert "<td>件数</td><td><strong>12</strong></td>" in html
    assert html.count("<tr>") == 3


def test_table_cells_are_escaped_and_pipes_can_be_escaped():
    html = md.render("| a | b |\n| --- | --- |\n| <script> | x\\|y |")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<td>x|y</td>" in html


def test_short_rows_are_padded_and_table_ends_at_a_blank_line():
    html = md.render("| a | b |\n|---|---|\n| 1 |\n\n後の段落")
    assert "<td>1</td><td></td>" in html
    assert html.endswith("<p>後の段落</p>")


@pytest.mark.parametrize("text", ["a | b\nただの文", "| a | b |\n| --- |\n| 1 | 2 |", "| a |\n本文"])
def test_pipes_without_a_proper_header_row_stay_a_paragraph(text):
    assert "<table" not in md.render(text)


def test_indented_items_nest_and_numbering_continues():
    assert md.render("1. A\n    - a\n    - b\n2. B") == "<ol><li>A<ul><li>a</li><li>b</li></ul></li><li>B</li></ol>"
    assert md.render("2. B") == '<ol start="2"><li>B</li></ol>'


def test_details_becomes_a_native_fold_with_rendered_body():
    html = md.render("<details>\n<summary>くわしく **見る**</summary>\n\n- 一つ目\n- 二つ目\n\n</details>")
    assert html.startswith('<details class="mfold"><summary>くわしく <strong>見る</strong></summary>')
    assert "<ul><li>一つ目</li><li>二つ目</li></ul>" in html and html.endswith("</details>")


@pytest.mark.parametrize(
    "text",
    [
        "<details>\n本文だけ\n</details>",  # summary が無い
        "<details>\n<summary>題</summary>\n本文",  # 閉じていない
        "<details open onclick=x>\n<summary>題</summary>\n本文\n</details>",  # 属性つきは通さない
    ],
)
def test_malformed_details_stays_plain_text(text):
    html = md.render(text)
    assert "<details" not in html and "&lt;details" in html


def test_html_inside_details_is_still_escaped():
    html = md.render("<details>\n<summary><b>題</b></summary>\n\n<script>x</script>\n\n</details>")
    assert "<b>" not in html and "<script" not in html


def test_fenced_code_is_shown_as_is():
    html = md.render("前\n```python\ndef f():\n\n    return '**x**' < 1\n# not a heading\n```\n後")
    assert html == (
        '<p>前</p><pre class="mcode" role="region" aria-label="コード" tabindex="0"><code>'
        "def f():\n\n    return '**x**' &lt; 1\n# not a heading</code></pre><p>後</p>"
    )


def test_a_longer_fence_can_hold_a_shorter_one_and_an_unclosed_fence_runs_to_the_end():
    assert "<code>```\na\n```</code>" in md.render("````\n```\na\n```\n````")
    assert md.render("~~~\na\n- b").endswith("<code>a\n- b</code></pre>")


def test_a_fence_inside_details_does_not_end_the_fold():
    html = md.render("<details>\n<summary>例</summary>\n\n```html\n</details>\n```\n\n</details>")
    assert html.count("<details") == 1 and "&lt;/details&gt;" in html and html.endswith("</details>")

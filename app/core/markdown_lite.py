"""要約用の、小さな Markdown → HTML 変換。GitHub の Issue と、アプリの「よむ」で、同じ Markdown を同じ見た目にするため。

    from core import markdown_lite
    markdown_lite.render("結論。\\n\\n> [!TIP]\\n> 先に読むとよい")      # 段落・アラートなど（ブロック）
    markdown_lite.render_inline("**要点** と `code`")                   # 1行（要点の箇条書きの中身）

使える記法（GitHub と同じ書き方。これ以外は、文字のまま出る）:
    段落（空行で分ける）/ 見出し（# 〜 ######）/ 箇条書き（- / * / 1.）/ 引用（>）
    アラート（> [!NOTE] / [!TIP] / [!IMPORTANT] / [!WARNING] / [!CAUTION]）
    折り畳み（<details> の行・<summary>題</summary> の行・本文・</details> の行。GitHub と同じ。属性は付けられない）
    コードブロック（``` か ~~~ の行で囲む。中身は、記法として読まない。言語の名前は書いてもよいが、色は付かない）
    表（| 見出し | 見出し | と、| --- | --- | の行で始まるもの。Web ページの要約で、表にしたほうが伝わるときだけ使う）
    **太字** / *斜体* / `コード` / [文字](https://…)

HTML は通さない（`<` などは、すべて文字として出す）。リンクは http(s) だけ。画像は、扱わない。
箇条書きの入れ子は、2文字以上の字下げで書く。
表は、セルの中を1行の文字（太字・コード・リンクは可）として扱い、左右の寄せ（:---:）は無視する。
"""

from __future__ import annotations

import re
from html import escape

ALERTS = {  # GitHub のアラートの種類 → (CSS の種類, 画面に出す見出し)
    "NOTE": ("note", "ノート"),
    "TIP": ("tip", "ヒント"),
    "IMPORTANT": ("important", "重要"),
    "WARNING": ("warning", "警告"),
    "CAUTION": ("caution", "注意"),
}

_ALERT_HEAD = re.compile(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*$", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_BULLET = re.compile(r"^\s{0,3}[-*+]\s+(.*)$")
_NUMBERED = re.compile(r"^\s{0,3}\d{1,9}[.)]\s+(.*)$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_DETAILS_OPEN = re.compile(r"^\s*<details>\s*$", re.IGNORECASE)
_DETAILS_CLOSE = re.compile(r"^\s*</details>\s*$", re.IGNORECASE)
_SUMMARY = re.compile(r"^\s*<summary>(.+?)</summary>\s*$", re.IGNORECASE)
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^`]*$")
_CODE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\[\]\n]+)\]\((https?://[^\s()<>]+)\)")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_ITALIC = re.compile(r"(?<![*\w])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![*\w])")


def render_inline(text: str) -> str:
    """1行ぶんの記法（コード・リンク・太字・斜体）を HTML にする。全体を文字として扱い、記法の部分だけ HTML にする。"""
    kept: list[str] = []

    def keep(html: str) -> str:
        kept.append(html)
        return f"\x00{len(kept) - 1}\x00"

    # コードとリンクは、中の `*` などを記法として読まないよう、先に取り出す
    s = _CODE.sub(lambda m: keep(f"<code>{escape(m.group(1))}</code>"), text)
    s = _LINK.sub(
        lambda m: keep(
            f'<a href="{escape(m.group(2), quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{render_inline(m.group(1))}<span class="sr-only">（新しいタブ）</span></a>'
        ),
        s,
    )
    s = escape(s, quote=False)
    s = _BOLD.sub(r"<strong>\1</strong>", s)
    s = _ITALIC.sub(r"<em>\1</em>", s)
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], s)


def _paragraph(lines: list[str]) -> str:
    return "<p>" + "<br>".join(render_inline(x.strip()) for x in lines) + "</p>"


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _list(lines: list[str], i: int) -> tuple[str, int]:
    """i 行目から始まる箇条書きを HTML にする。字下げした行は、直前の項目の中身（入れ子）。次に読む行の番号も返す。"""
    pattern = _BULLET if _BULLET.match(lines[i]) else _NUMBERED
    base = _indent(lines[i])
    first = 1 if pattern is _BULLET else int(re.match(r"\d+", lines[i].lstrip()).group())
    items: list[str] = []
    while i < len(lines) and _indent(lines[i]) < base + 2 and (b := pattern.match(lines[i])):
        item = render_inline(b.group(1).strip())
        i += 1
        child: list[str] = []
        while i < len(lines) and lines[i].strip() and _indent(lines[i]) >= base + 2:
            child.append(lines[i])
            i += 1
        if child:
            pad = min(_indent(x) for x in child)
            item += render("\n".join(x[pad:] for x in child))
        items.append(f"<li>{item}</li>")
    tag = "ul" if pattern is _BULLET else "ol"
    start = f' start="{first}"' if first != 1 else ""  # 間に空行や段落があっても、番号を 1 に戻さない
    return f"<{tag}{start}>{''.join(items)}</{tag}>", i


def _cells(line: str) -> list[str]:
    """表の1行を、セルに分ける。`\\|` は、区切りではなく文字の `|`。"""
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") and not s.endswith("\\|") else s
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def _is_table_start(lines: list[str], i: int) -> bool:
    if i + 1 >= len(lines) or "|" not in lines[i] or not _TABLE_SEP.match(lines[i + 1]) or "|" not in lines[i + 1]:
        return False
    return len(_cells(lines[i])) == len(_cells(lines[i + 1]))


def _table(head: list[str], rows: list[list[str]]) -> str:
    """幅の狭い画面では、表だけを横にスクロールできるようにする（キーボードでも動かせるよう、フォーカスできる領域にする）。"""
    n = len(head)
    th = "".join(f'<th scope="col">{render_inline(c)}</th>' for c in head)
    body = "".join("<tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in (r + [""] * n)[:n]) + "</tr>" for r in rows)
    return (
        f'<div class="mtable" role="region" aria-label="表" tabindex="0">'
        f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>"
    )


def _alert(kind: str, body: list[str]) -> str:
    css, label = ALERTS[kind.upper()]
    inner = render("\n".join(body))
    return f'<div class="malert malert-{css}" role="note"><p class="malert-title">{label}</p>{inner}</div>'


def _fence_end(lines: list[str], i: int) -> int:
    """i 行目から始まるコードブロックの、閉じる行の番号。閉じていなければ、最後まで（GitHub と同じ）。"""
    mark = _FENCE.match(lines[i]).group(1)
    for k in range(i + 1, len(lines)):
        s = lines[k].strip()
        if len(s) >= len(mark) and set(s) == {mark[0]}:
            return k
    return len(lines)


def _code_block(lines: list[str]) -> str:
    """長い行は、折り返さずに横スクロールする（表と同じく、キーボードでも動かせるように）。"""
    code = escape("\n".join(lines), quote=False)
    return f'<pre class="mcode" role="region" aria-label="コード" tabindex="0"><code>{code}</code></pre>'


def _details(lines: list[str], i: int) -> tuple[str, int] | None:
    """`<details>` から `</details>` までを折り畳みにする。題が無い・閉じていなければ None（文字のまま）。"""
    j = i + 1
    while j < len(lines) and not lines[j].strip():
        j += 1
    m = _SUMMARY.match(lines[j]) if j < len(lines) else None
    if not m:
        return None
    k = j + 1
    while k < len(lines) and not _DETAILS_CLOSE.match(lines[k]):
        k = _fence_end(lines, k) + 1 if _FENCE.match(lines[k]) else k + 1  # コードの中の </details> では閉じない
    if k >= len(lines):
        return None
    inner = render("\n".join(lines[j + 1 : k]))
    return f'<details class="mfold"><summary>{render_inline(m.group(1))}</summary>{inner}</details>', k + 1


def render(text: str) -> str:  # noqa: C901
    """Markdown（上の記法）を、ブロックの HTML にする。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    para: list[str] = []
    i = 0

    def flush() -> None:
        if para:
            out.append(_paragraph(para))
            para.clear()

    while i < len(lines):
        line = lines[i]
        if not line.strip():
            flush()
            i += 1
        elif _FENCE.match(line):
            flush()
            end = _fence_end(lines, i)
            out.append(_code_block(lines[i + 1 : end]))
            i = end + 1
        elif m := _HEADING.match(line):
            flush()
            level = min(len(m.group(1)) + 2, 6)  # 章の題（h4）より小さくする
            out.append(f"<h{level}>{render_inline(m.group(2))}</h{level}>")
            i += 1
        elif _DETAILS_OPEN.match(line) and (fold := _details(lines, i)):
            flush()
            html, i = fold
            out.append(html)
        elif _QUOTE.match(line):
            flush()
            quoted: list[str] = []
            while i < len(lines) and (q := _QUOTE.match(lines[i])):
                quoted.append(q.group(1))
                i += 1
            head = _ALERT_HEAD.match(quoted[0].strip())
            if head:
                out.append(_alert(head.group(1), quoted[1:]))
            else:
                out.append(f"<blockquote>{render(chr(10).join(quoted))}</blockquote>")
        elif _is_table_start(lines, i):
            flush()
            head = _cells(line)
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append(_cells(lines[i]))
                i += 1
            out.append(_table(head, rows))
        elif _BULLET.match(line) or _NUMBERED.match(line):
            flush()
            html, i = _list(lines, i)
            out.append(html)
        else:
            para.append(line)
            i += 1
    flush()
    return "".join(out)

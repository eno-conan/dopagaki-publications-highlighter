"""章・記事の要約JSONから、Issue と画面で共通の Markdown を組み立てる。"""

from __future__ import annotations

import re


def gist_block(gist: str) -> str:
    """冒頭に置く、結論の囲み。「要は」は書き手の心の中の言葉なので、書き出しにあっても出さない。"""
    text = re.sub(r"^(\*\*)?要は(\*\*)?[、,:：…]+\s*", "", gist.strip())
    rows = [row.strip() for row in text.splitlines() if row.strip()]
    return "\n".join(["> [!IMPORTANT]", *[f"> {row}" for row in rows]])


def with_gist(data: dict) -> str:
    """要約の本文の前に、結論の囲みを付けた Markdown。`gist` の無い古い要約は、本文のまま。"""
    gist = data.get("gist")
    body = data["summary"].strip()
    return f"{gist_block(gist)}\n\n{body}" if isinstance(gist, str) and gist.strip() else body

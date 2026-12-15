"""構成図（docs/architecture-gcp.html）のテスト。色は design/tokens.json の値だけ、公開してよい内容だけ。"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HTML = ROOT / "docs" / "architecture-gcp.html"


def token_colors() -> set[str]:
    """tokens.json に書かれた色（#RRGGBB）。{color.xxx} の参照は、参照先の値に含まれる。"""
    text = (ROOT / "design" / "tokens.json").read_text(encoding="utf-8")
    return {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", json.dumps(json.loads(text)))}


def test_every_color_in_the_diagram_comes_from_the_design_tokens():
    used = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", HTML.read_text(encoding="utf-8"))}
    assert used, "色が見つかりません"
    assert used <= token_colors(), f"tokens.json に無い色: {sorted(used - token_colors())}"


def test_the_diagram_has_nothing_that_should_not_be_published():
    """メールアドレス・実際のプロジェクト ID・URL・本の名前は書かない（docs/ は公開側にも送られる）。"""
    text = re.sub(r'xmlns="[^"]*"', "", HTML.read_text(encoding="utf-8"))  # SVG の名前空間は URL ではない
    assert "@" not in text.replace("@page", "")  # メールアドレス
    assert not re.search(r"run\.app|iap\.googleapis\.com/v1/oauth|https?://", text)  # 実際の URL
    # 実際のプロジェクト ID とメールアドレス。値は、手元の infra/terraform.tfvars から読む（無ければ、照合しない）
    tfvars = ROOT / "infra" / "terraform.tfvars"
    if tfvars.is_file():
        values = re.findall(r'"([^"]+)"', tfvars.read_text(encoding="utf-8"))
        for v in values:
            if "/" not in v and ":" not in v:  # gh_repo・image は、公開してよい形なので除く
                assert v not in text, "実際の値が、構成図に入っています"
    assert "&lt;プロジェクトID&gt;" in text  # 代わりに、仮の名前を使っている


def test_the_flow_numbers_in_the_diagram_exist_in_the_steps():
    """図の丸の番号（アプリの動き 1〜5）と記号（運用 A）が、2 ページ目の「図」のタグに出てくる。"""
    text = HTML.read_text(encoding="utf-8")
    tags = " ".join(re.findall(r'class="fig">([^<]*)<', text))
    in_diagram = set(re.findall(r'class="num-t"[^>]*>(\d)<', text))
    assert in_diagram == set(re.findall(r"\d", tags)) == {str(n) for n in range(1, 6)}
    # 運用（デプロイ）の流れは、アプリの動きの番号とは別の記号（英字）にする
    ops_in_diagram = set(re.findall(r'class="ops-t"[^>]*>([A-Z])<', text))
    ops_in_steps = set(re.findall(r"[A-Z]", tags))
    assert ops_in_diagram == ops_in_steps == {"A"}


def test_the_local_diagram_uses_token_colors_and_has_nothing_private():
    text = (ROOT / "docs" / "architecture-local.html").read_text(encoding="utf-8")
    used = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", text)}
    assert used and used <= token_colors(), f"tokens.json に無い色: {sorted(used - token_colors())}"
    body = re.sub(r'xmlns="[^"]*"', "", text).replace("@page", "").replace("@media", "")
    assert "@" not in body
    assert not re.search(r"https?://", body)

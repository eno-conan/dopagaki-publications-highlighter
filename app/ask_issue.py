"""分け方・対象・読み方を、1つの GitHub Issue（チェックボックス）にまとめて聞く。

    uv run python ask_issue.py --plan ../output/pdf/<書名>/articles.json --title "<書名>"  # 本文を表示するだけ
    uv run python ask_issue.py --plan ../output/pdf/<書名>/articles.json --title "<書名>" --create # 作る
    uv run python ask_issue.py --plan ... --title "<書名>" --update 20      # 分け方を変えたとき、本文を書き換える

人は、スマホで Issue にチェックを付けるだけでよい（「提案どおり」を1つ選べば、個別の選択は要らない）。
答えは `read_answers.py` が読んで、`split.approved`・`target`・`reading.json` に写す。

提案（推奨）は、最初からチェックを付けて本文へ書く（★と「← 推奨」。入力を省くため。付け替えられる）。
推奨の無い設問は、チェックを付けない。人が「作業開始OK」を付けるまで、何も始めない。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import subprocess
import sys
from pathlib import Path

import continuation
import digest
import figure_index
import translation
from core import layout, live, repo_guard
from core.proc import PENDING_PLAN_MARK
from plan_issue import MIN_CHARS, is_matter_title

PURPOSES = {
    "概要をつかむ": "各章の主張と、全体の骨子",
    "実務に使う": "手順・設計上の注意",
    "体系的に学ぶ": "用語・概念の定義、因果関係",
    "後で探すための索引にする": "用語・概念を引けるようにする",
}
# 色の選択肢: ラベル -> (使う色, warning の扱い)
COLOR_CHOICES = {
    "3色（注意は主張に直結するものだけ）": (["know", "do", "warn"], "記事の主張に直結するものだけ"),
    "3色（注意を積極的に）": (["know", "do", "warn"], "積極的に拾う"),
    "2色（「用語・根拠」と「方針・実践」。注意・限界は使わない）": (["know", "do"], None),
    "2色（「方針・実践」と「注意・限界」。用語・根拠は使わない）": (["do", "warn"], "積極的に拾う"),
}
# 旧ラベル（中黒で色名が並んで紛らわしかった）。すでに作った Issue のチェックも読めるようにする
LEGACY_COLOR_LABELS = {
    "2色（知る・方針・実践。注意は使わない）": "2色（「用語・根拠」と「方針・実践」。注意・限界は使わない）",
    "2色（方針・実践・注意。知るは使わない）": "2色（「方針・実践」と「注意・限界」。用語・根拠は使わない）",
    "2色（「知る」と「方針・実践」。注意は使わない）": "2色（「用語・根拠」と「方針・実践」。注意・限界は使わない）",
    "2色（「方針・実践」と「注意」。知るは使わない）": "2色（「方針・実践」と「注意・限界」。用語・根拠は使わない）",
}
# 目的ごとの既定の色（docs/workflow.md の「目的ごとの配色」）
DEFAULT_COLOR = {
    "概要をつかむ": "2色（「用語・根拠」と「方針・実践」。注意・限界は使わない）",
    "実務に使う": "3色（注意を積極的に）",
    "体系的に学ぶ": "3色（注意は主張に直結するものだけ）",
    "後で探すための索引にする": "2色（「用語・根拠」と「方針・実践」。注意・限界は使わない）",
}
# 日本語の要約: ラベル（「（」より前）-> reading.json の summary。「付けない」は None（キーを作らない）
SUMMARY_CHOICES = {
    "付けない": ("", None),
    "短め": ("章ごとに3〜5行", "short"),
    "標準": ("章ごとに10〜15行と要点", "standard"),
}
SUMMARY_SHOWN = ("短め", "標準")  # Issue に出す選択肢。「付けない」は、古い Issue のチェックを読むためだけに残す
# 仕上がり: ラベル（「（」より前）-> (説明, reading.json の output)。PDF（既定）は、キーを作らない
OUTPUT_CHOICES = {
    "PDFにマーカー": ("切り出したPDFに、重要箇所のマーカーを付ける", "pdf"),
    "サマリーIssueのみ": ("PDFは作らず、別のIssueに章ごとの要約・参考文献をまとめる", "issue"),
    "両方": ("マーカー付きPDFと、サマリーIssue", "both"),
}
START = "作業開始OK（上の回答を終えました）"
TRANSLATE = "全文の和訳も作る（時間と Claude の使用量が増えます）"  # 推奨（既定はオン。人の指示）
CHANGE = "分け方を変えたい（コメントに書く）"
RECOMMENDED = " ← 推奨"  # 太字だと見づらいので、文字で示す
NO_EMPHASIS = "特になし（全章を同じ密度で）"
IDS_MARK = "<!-- plan-ids: "
INFERRED_MARK = "目次が無かった"  # plan_issue.INFERRED_NOTE の先頭


def recommended_ids(articles: list[dict]) -> list[str]:
    """対象にすることを提案する記事。本編と関係が薄いもの・文字が取れないものは外す。"""
    return [
        a["id"]
        for a in articles
        if a.get("readable", "ok") == "ok"
        and a.get("chars", MIN_CHARS) >= MIN_CHARS  # 部の扉など、文字がほとんど無いもの
        and (a.get("merged") or not is_matter_title(a["title"]))  # 前書き・索引・付録など
    ]


def label(a: dict, pages: bool = False) -> str:
    title = a["name"] if a.get("merged") and a.get("name") else a["title"]  # 合体した記事は、短い名前で
    ranges = a.get("ranges") or [[a["first"], a["last"]]]  # 離れた記事の合体は、範囲が複数
    total = sum(last - first + 1 for first, last in ranges)
    count = f"・{total}ページ" if pages else ""
    shown = ", ".join(f"{f}-{last}" for f, last in ranges)
    return f"{title.replace(chr(0x3000), ' ')}（`{a['id']}` p.{shown}{count}）"


def contents(a: dict) -> list[str]:
    """合体した記事に含まれる章・見出しを、1行ずつ（インデントした箇条書き）。短い名前だけでは、中身が分からないため。"""
    if not a.get("merged"):
        return []
    return [f"  - {t.strip().replace(chr(0x3000), ' ')}" for t in a["title"].split("+") if t.strip()]


def item(
    box: str,
    a: dict,
    *,
    pages: bool = False,
    star: bool = False,
    rec: bool = False,
    figures: dict | None = None,
) -> list[str]:
    """チェックボックス1行と、その下に含まれる章の見出し、図・表・コード例の数。"""
    head = f"- [{box}] {'★ ' if star else ''}{label(a, pages=pages)}{RECOMMENDED if rec else ''}"
    return [head, *contents(a), *(figure_index.issue_lines(a, figures) if pages else [])]


def mark(on: bool) -> str:
    """チェックボックスの中身。推奨は、最初からチェック済みにする（入力を省くため。人が付け替えられる）。"""
    return "x" if on else " "


def render_body(
    plan: dict,
    book: str,
    *,
    purpose: str,
    recommend: list[str],
    emphasis: list[str],
    summary: str = "",
    output: str = "PDFにマーカー",
    figures: dict | None = None,
    video: bool = False,
    pasted: bool = False,
    parent: dict | None = None,
    translate: bool = False,
) -> str:
    arts = plan["articles"]
    star = set(recommend)
    color = DEFAULT_COLOR[purpose]
    summary = summary or "標準"  # 日本語の要約は、付けないことはまず無いので、標準を推奨にする
    issue_only = OUTPUT_CHOICES[output][1] == "issue"
    out = [
        f"{IDS_MARK}{','.join(a['id'] for a in arts)} -->",
        *([continuation.body_line(parent), ""] if parent else []),  # 続きの資料: 何の続きかを、Issue を開いた人に見せる
        f"**{book}** を取り込みます。チェックを付けるだけで答えられます（スマホのアプリで可）。",
        "★と「← 推奨」は私（Claude）の提案で、最初からチェック済みにしてあります（入力を省くため）。",
        "違うものにしたいときだけ、チェックを付け替えてください。「（1つ）」の設問は、別のものにチェックを付ければ、推奨は外れます。",
        "",
        "## 1. 分け方と対象",
        "",
        "一覧は、分け方（章とページ範囲）の案です。チェックが付いた記事が対象になります（外すと対象外）。",
        *(
            [
                "このPDFには目次（ブックマーク）が無かったので、本文を読んで推定した案です。"
                "章の見出しが見つからないときは、全体を1つにしています。違っていたら、下の「分け方を変えたい」で伝えてください。"
            ]
            if any(INFERRED_MARK in a.get("note", "") for a in arts)
            else []
        ),
        *(
            [
                "各章の下の「図○ / 表○ / コード例○」は、本文から数えた図表の数、「画像○枚」は、埋め込まれた画像の数です"
                "（図そのものは載せません）。"
                "「（推定）」は、見出しではなく、本文での言及から数えたものです（言及があっても、そのページに本体があるとは限りません）。"
                "読み方を選ぶときの、本の構成（図解が中心か、表が多いか、コード例が中心か）の目安にしてください。"
            ]
            if any(a.get("figures") or a.get("images") for a in arts)
            else []
        ),
        "この分け方でよければ、何もしなくて大丈夫です（最後の「作業開始OK」で、承認したことになります）。",
        "",
        *[
            line
            for a in arts
            for line in item("x" if a["id"] in star else " ", a, pages=True, star=a["id"] in star, figures=figures)
        ],
        "",
        "章の合体・分割・ページ範囲を直したいときだけ、下のチェックを付けて、どう変えたいかをコメントに書いてください。",
        "チェックを付けると、Claude が「上で付けたチェック」と「コメント」をあわせて読み、意図をくみ取ります。",
        "（分け方は今のままで、補足を伝えたいだけなら、チェックは付けず、コメントだけ書いてください）",
        "",
        f"- [ ] {CHANGE}",
        "",
        "## 2. 読み方",
        "",
        "### 目的（1つ）",
        "",
        *[f"- [{mark(k == purpose)}] {k}（{v}）{RECOMMENDED if k == purpose else ''}" for k, v in PURPOSES.items()],
        "",
        "### 重点にする章（複数可）",
        "",
        *[
            line
            for a in arts
            if a["id"] in star
            for line in item(mark(a["id"] in emphasis), a, rec=a["id"] in emphasis)
        ],
        f"- [ ] {NO_EMPHASIS}",
        "",
        "### 仕上がり（1つ）",
        "",
        (
            "YouTube の動画は、字幕が音声と違うことがあるので、PDF にはせず、サマリー Issue にまとめます。"
            if video
            else "テキストから作った資料は、PDF にはせず、サマリー Issue にまとめます。"
            if pasted
            else "Web ページは、PDFより Issue で読む方が楽なことがあります（選ばないと「PDFにマーカー」になります）。"
        ),
        "",
        *[
            f"- [{mark(k == output)}] {k}（{v}）{RECOMMENDED if k == output else ''}"
            for k, (v, _) in OUTPUT_CHOICES.items()
            if not (video or pasted) or k == output
        ],
        "",
        "### 日本語の要約（1つ）",
        "",
        "章ごとの要約を付けます。" if translate else "全文は訳さず、章ごとの要約を付けます。",
        "",
        *[
            f"- [{mark(k == summary)}] {k}{f'（{v}）' if v else ''}{RECOMMENDED if k == summary else ''}"
            for k, (v, _) in SUMMARY_CHOICES.items()
            if k in SUMMARY_SHOWN
        ],
        "",
        "### 使う色（1つ）",
        "",
        "「サマリーIssueのみ」を選んだときは、PDFにマーカーを付けないので、色は選びません。",
        "",
        # サマリーIssueのみ: 色は選ばない（チェックは付けない。推奨の印は、PDF に戻したときの既定として残す）
        *[f"- [{mark(k == color and not issue_only)}] {k}{RECOMMENDED if k == color else ''}" for k in COLOR_CHOICES],
        "",
        "## 3. その他",
        "",
        "自由に書きたいことは、コメントにお願いします（例: 「2章の設定例は読み飛ばす」）。",
        "",
        "---",
        "",
        "## 4. 作業開始",
        "",
        "ここまで答え終わったら、最後にこれをチェックしてください。チェックが付くまで、作業は始めません。",
        "",
        *([f"- [x] {TRANSLATE}{RECOMMENDED}"] if translate else []),
        f"- [ ] {START}",
        "",
        "「作業開始OK」が付くと、自動で反映して次へ進みます（合図は要りません）。",
        "画面で答えることもできます（回答フォームと、Claude とのやりとり）。",
    ]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(
        description="分け方・対象・読み方を、1つの Issue にまとめて聞く（既定は本文を表示するだけ）"
    )
    p.add_argument("--plan", type=Path, required=True, help="articles.json")
    p.add_argument("--title", required=True, help="書名または号（Issue のタイトルに使う）")
    p.add_argument("--purpose", default="実務に使う", choices=list(PURPOSES), help="目的の推奨")
    p.add_argument(
        "--summary", default="", choices=["", *SUMMARY_CHOICES], help="日本語の要約の推奨（英語の本は 標準 など）"
    )
    p.add_argument(
        "--output",
        default=None,
        choices=list(OUTPUT_CHOICES),
        help="仕上がりの推奨（省略時は、Web ページ由来なら サマリーIssueのみ、それ以外は PDFにマーカー）",
    )
    p.add_argument("--recommend", nargs="*", metavar="ID", help="対象にすることを提案する記事（省略時は自動）")
    p.add_argument("--emphasis", nargs="*", default=[], metavar="ID", help="重点にすることを提案する記事")
    p.add_argument("--create", action="store_true", help="Issue を作る")
    p.add_argument("--update", type=int, metavar="ISSUE", help="すでにある Issue の本文を、新しい分割案で書き換える")
    p.add_argument("--allow-public", action="store_true", help="書き込み先が公開リポジトリでも止めない（既定は止める）")
    args = p.parse_args(argv)
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        known = {a["id"] for a in plan["articles"]}
        recommend = args.recommend if args.recommend is not None else recommended_ids(plan["articles"])
        bad = [i for i in [*recommend, *args.emphasis] if i not in known]
        if bad:
            raise ValueError(f"記事 {', '.join(bad)} が {args.plan.name} にありません")
        source = layout.source_of(args.plan.parent)
        video = source.get("kind") == "video"
        pasted = source.get("kind") == "text"
        output = "サマリーIssueのみ" if video or pasted else args.output  # 動画・テキストは、PDF を作らない
        output = output or ("サマリーIssueのみ" if (args.plan.parent / "source.json").is_file() else "PDFにマーカー")
        body = render_body(
            plan,
            args.title,
            purpose=args.purpose,
            recommend=recommend,
            emphasis=args.emphasis,
            summary=args.summary,
            output=output,
            figures=figure_index.load_index(args.plan.with_name(figure_index.FIGURES_NAME)),
            video=video,
            pasted=pasted,
            parent=continuation.read(args.plan.parent),
            translate=translation.offered(args.plan),
        )
        if not (args.create or args.update):
            print(body)
            return 0
        repo_guard.require_private(args.allow_public)
        if args.update:
            subprocess.run(
                ["gh", "issue", "edit", str(args.update), "--body-file", "-"],
                input=body,
                text=True,
                encoding="utf-8",
                check=True,
                stdout=subprocess.DEVNULL,
            )
            print(f"#{args.update} の本文を書き換えました")
            continuation.attach_question(args.plan.parent, args.update)  # 前回、親につなげなかったときのやり直し
            return 0
        out = subprocess.run(
            ["gh", "issue", "create", "--title", f"取り込み確認: {args.title}", "--body-file", "-"],
            input=body,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
    except (ValueError, OSError, KeyError, json.JSONDecodeError, subprocess.CalledProcessError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    print(out.stdout.strip())
    with contextlib.suppress(ValueError, IndexError):  # 作ってから親につなぐ（失敗しても、Issue はできている）
        continuation.attach_question(args.plan.parent, digest.parse_issue_url(out.stdout.strip().splitlines()[-1])[1])
    # 案づくりは終わり。印は、画面への知らせ（live.ping）の直前に消す（古い Issue の一覧のまま「未着手」に見せない）
    (args.plan.parent / PENDING_PLAN_MARK).unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    code = main()
    live.ping()  # 開いている画面へ、変わったことをすぐ知らせる（ローカルだけ）
    sys.exit(code)

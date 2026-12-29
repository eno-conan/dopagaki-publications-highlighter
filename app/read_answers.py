"""`ask_issue.py` で作った Issue のチェックを読み、`articles.json` と `reading.json` に写す。

    uv run python read_answers.py --plan ../output/pdf/<書名>/articles.json --issue 20 # 表示のみ
    uv run python read_answers.py --plan ../output/pdf/<書名>/articles.json --issue 20 --apply # 写して閉じる
    uv run python read_answers.py --plan ... --issue 20 --apply --wait                       # 揃うまで待つ

終了コード: 0 = 回答が揃った（--apply なら反映した） / 2 = まだ揃っていない / 3 = 「分け方を変えたい」 / 1 = エラー。

写すのは、Issue のチェック。対象は、チェックの付いた記事。
★と、読み方の「← 推奨」は、最初からチェック済み（入力を省くため）。
人が別のものにチェックを付ければ、推奨は外れる（「（1つ）」の設問は、推奨と別のものの両方にチェックがあれば、別のものを採る）。
チェックが矛盾しているとき（提案どおりと個別の両方、目的が複数など）は、揃っていない扱いにして理由を表示する。
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ask_issue import (
    CHANGE,
    COLOR_CHOICES,
    IDS_MARK,
    LEGACY_COLOR_LABELS,
    NO_EMPHASIS,
    OUTPUT_CHOICES,
    PURPOSES,
    START,
    SUMMARY_CHOICES,
    TRANSLATE,
)
from core import issue_io, layout, live, repo_guard

CHECKBOX = re.compile(r"^- \[([ xX])\] (.*)$")
ID_IN_TEXT = re.compile(r"`(p\d+(?:-\d+)?[a-z]?)`")
RECOMMENDED = " ← 推奨"


@dataclass
class Answers:
    plan_ids: list[str] = field(default_factory=list)
    start: bool = False
    change: bool = False
    translate: bool = False
    target_ids: list[str] = field(default_factory=list)
    purposes: list[str] = field(default_factory=list)
    emphasis: list[str] = field(default_factory=list)
    no_emphasis: bool = False
    colors: list[str] = field(default_factory=list)
    summaries: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    recommended: set[str] = field(
        default_factory=set
    )  # 「← 推奨」が付いていて、チェックされている項目（最初からのチェックかもしれない）


def only_one(values: list[str], recommended: set[str]) -> list[str]:
    """「（1つ）」の設問で、複数にチェックがあるとき。推奨は最初からのチェックかもしれないので、推奨でないほうを人の選択とする。

    画面の丸（ラジオ）と同じ動き（別のものを選べば、推奨は外れる）。推奨でないものが複数あれば、そのまま返す（矛盾として扱う）。
    """
    if len(values) > 1:
        chosen = [v for v in values if v not in recommended]
        if chosen:
            return chosen
    return values


@dataclass
class Result:
    status: str  # ready / incomplete / change
    problems: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)
    reading: dict = field(default_factory=dict)


def parse_body(body: str) -> Answers:  # noqa: C901
    a = Answers()
    section = sub = ""
    for raw in body.splitlines():
        line = raw.rstrip()
        if line.startswith(IDS_MARK):
            a.plan_ids = [i for i in line[len(IDS_MARK) :].removesuffix("-->").strip().split(",") if i]
        elif line.startswith("### "):
            sub = line[4:]
        elif line.startswith("## "):
            section, sub = line[3:], ""
        m = CHECKBOX.match(line)
        if not m:
            continue
        checked, text = m.group(1) != " ", m.group(2)
        # 記事の ID は、行の末尾の「（`ID` p.…）」。章の名前の中の `p5` などは読まない
        ids = ID_IN_TEXT.findall(text)[-1:]
        rec = text.endswith(RECOMMENDED)
        text = text.removesuffix(RECOMMENDED)
        if section.startswith("1."):
            if text == CHANGE:
                a.change = checked
            elif ids and checked:
                a.target_ids += ids
        elif section.startswith("4."):
            if text == START:
                a.start = checked
            elif text == TRANSLATE:
                a.translate = checked
        elif section.startswith("2."):
            if sub.startswith("目的"):
                key = text.split("（")[0]
                if key in PURPOSES and checked:
                    a.purposes.append(key)
                    if rec:
                        a.recommended.add(key)
            elif sub.startswith("重点"):
                if text == NO_EMPHASIS:
                    a.no_emphasis = checked
                elif ids and checked:
                    a.emphasis += ids
                    if rec:
                        a.recommended.update(ids)
            elif sub.startswith("使う色") and LEGACY_COLOR_LABELS.get(text, text) in COLOR_CHOICES and checked:
                a.colors.append(LEGACY_COLOR_LABELS.get(text, text))
                if rec:
                    a.recommended.add(LEGACY_COLOR_LABELS.get(text, text))
            elif sub.startswith("仕上がり") and checked and text.split("（")[0] in OUTPUT_CHOICES:
                a.outputs.append(text.split("（")[0])
                if rec:
                    a.recommended.add(text.split("（")[0])
            elif sub.startswith("日本語の要約") and checked and text.split("（")[0] in SUMMARY_CHOICES:
                a.summaries.append(text.split("（")[0])
                if rec:
                    a.recommended.add(text.split("（")[0])
    return a


def resolve(  # noqa: C901
    a: Answers, titles: dict[str, str], note: str = "", today: str | None = None, ignore_change: bool = False
) -> Result:
    if a.change and not ignore_change:
        return Result("change", ["「分け方を変えたい」が選ばれています。コメントを読んで、分け方を直してください"])
    problems: list[str] = []
    if not a.start:
        problems.append("4. 最後の「作業開始OK」が未チェックです（チェックが付くまで、作業は始めません）")

    targets: list[str] = []
    if a.target_ids:
        targets = list(a.target_ids)
    else:
        problems.append("1. 対象が1つも選ばれていません")
    unknown = [i for i in targets if i not in titles]
    if unknown:
        problems.append(f"1. 一覧にない記事です: {', '.join(unknown)}")

    # 「（1つ）」の設問は、推奨と別のものの両方にチェックがあれば、別のもの（人の選択）を採る
    purposes = only_one(a.purposes, a.recommended)
    colors_ = only_one(a.colors, a.recommended)
    summaries = only_one(a.summaries, a.recommended)
    outputs = only_one(a.outputs, a.recommended)
    # 重点の「特になし」を選んだときは、最初からチェックの推奨の章は外れる
    emphasis = [i for i in a.emphasis if not (a.no_emphasis and i in a.recommended)]

    purpose, color = "", ""
    if len(purposes) != 1:
        problems.append(f"2. 目的は1つだけ選んでください（いま {len(purposes)} 個）")
    else:
        purpose = purposes[0]
    outputs_one = len(outputs) == 1
    issue_only = (
        outputs_one and OUTPUT_CHOICES[outputs[0]][1] == "issue"
    )  # PDF を作らないので、色は選ばない（選んであっても使わない）
    if issue_only:
        pass
    elif len(colors_) != 1:
        problems.append(f"2. 使う色は1つだけ選んでください（いま {len(colors_)} 個）")
    else:
        color = colors_[0]
    if len(summaries) > 1:  # 選ばない（古い Issue など）ときは「付けない」
        problems.append(f"2. 日本語の要約は1つだけ選んでください（いま {len(summaries)} 個）")
    if len(outputs) > 1:  # 選ばない（古い Issue など）ときは「PDFにマーカー」
        problems.append(f"2. 仕上がりは1つだけ選んでください（いま {len(outputs)} 個）")
    out_kind = OUTPUT_CHOICES[outputs[0]][1] if len(outputs) == 1 else "pdf"
    if out_kind != "pdf" and not (summaries and SUMMARY_CHOICES[summaries[0]][1]):
        problems.append("2. 仕上がりでサマリーIssueを選ぶときは、日本語の要約（短め・標準）も選んでください")
    if a.no_emphasis and emphasis:
        problems.append("2. 重点の「特になし」と章のチェックが両方あります")

    if problems:
        return Result("incomplete", problems)
    reading = {
        "answered": today or date.today().isoformat(),
        "purpose": purpose,
        "emphasis": [titles[i] for i in emphasis if i in titles],
    }
    if not issue_only:  # サマリーIssueのみは、PDF にマーカーを付けないので、色を決めない
        colors, warning = COLOR_CHOICES[color]
        reading["colors"] = colors
        if warning:
            reading["warning"] = warning
    if summaries and SUMMARY_CHOICES[summaries[0]][1]:  # 推奨でなく、人の選択（only_one のあと）を写す
        reading["summary"] = SUMMARY_CHOICES[summaries[0]][1]
    if out_kind != "pdf":
        reading["output"] = out_kind
    if a.translate:
        reading["translation"] = True
    if note:
        reading["note"] = note
    return Result("ready", [], targets, reading)


def write_plan(path: Path, plan: dict) -> None:
    """plan_issue.py の保存形式（記事は1行ずつ）に合わせて書く。"""
    head = f'  "pdf": {json.dumps(plan["pdf"], ensure_ascii=False)},\n'
    if "split" in plan:
        head += f'  "split": {json.dumps(plan["split"], ensure_ascii=False)},\n'
    lines = ",\n".join("    " + json.dumps(a, ensure_ascii=False) for a in plan["articles"])
    text = f'{{\n{head}  "articles": [\n{lines}\n  ]\n}}\n'
    assert json.loads(text) == plan
    layout.write_atomic(path, text)


# 作業中の Claude が、分け方の返事を待っている印（中身は Issue の番号）。回答を反映したら消す
SPLIT_QUESTION = "claude-split-question"


def content_digest(content: tuple[str, str]) -> str:
    """Issue の内容（本文と、人のコメント）の指紋。見張りが、同じ内容を二度 Claude に渡さないために使う。"""
    return hashlib.sha256(json.dumps(content, ensure_ascii=False).encode("utf-8")).hexdigest()


def split_question(folder: Path) -> int | None:
    """分け方の返事を待っている Issue の番号（待っていなければ None）。"""
    with contextlib.suppress(OSError, ValueError):
        return int((folder / SPLIT_QUESTION).read_text(encoding="utf-8").strip())
    return None


def await_split(plan_path: Path, issue: int, fetch=None) -> None:
    """作業中の Claude が、補足を読んで分け方を聞いたあとに呼ぶ。回答の反映を取り消して、返事を待つ状態にする。

    見張りは、Issue がいまのまま（返事が無い）なら「質問あり」にし、返事が付いたら、分け方の確認の Claude に渡す。
    Issue のチェックは変えない（人の回答のため）。
    """
    folder = plan_path.parent
    content = (fetch or fetch_issue)(issue)  # 質問を投稿したあとの内容（Claude のコメントは含まれない）
    (folder / "claude-change.hash").write_text(content_digest(content), encoding="utf-8")
    (folder / SPLIT_QUESTION).write_text(f"{issue}\n", encoding="utf-8")
    plan = layout.read_plan(plan_path)
    plan.setdefault("split", {})["approved"] = []  # 最後に書く（見張りは、これが空になってから読む）
    write_plan(plan_path, plan)


def apply_answers(plan_path: Path, plan: dict, result: Result) -> None:
    (plan_path.parent / SPLIT_QUESTION).unlink(missing_ok=True)
    plan.setdefault("split", {})["approved"] = [a["id"] for a in plan["articles"]]
    for a in plan["articles"]:
        a["target"] = a["id"] in result.targets
    write_plan(plan_path, plan)
    (plan_path.parent / "reading.json").write_text(
        json.dumps(result.reading, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def apply_and_comment(plan_path: Path, plan: dict, result: Result, issue: int) -> None:
    """回答を articles.json と reading.json に写し、反映したことを Issue にコメントする（閉じない）。"""
    apply_answers(plan_path, plan, result)
    names = ", ".join(a["id"] for a in plan["articles"] if a.get("target"))
    body = (
        f"<!-- applied -->\n反映しました（対象: {names}）。`articles.json` と `reading.json` に写しました。"
        "作業が終わったら閉じます。"
    )
    try:
        subprocess.run(
            ["gh", "issue", "comment", str(issue), "--body", body], check=True, stdout=subprocess.DEVNULL, timeout=60
        )
    except (OSError, subprocess.SubprocessError) as e:  # 反映は済んでいる。ここで止めると、作業が始まらないまま残る
        print(f"警告: Issue #{issue} に、反映したことを書けませんでした: {e}", file=sys.stderr)


def fetch_issue(issue: int) -> tuple[str, str]:
    """Issue の本文と、人が書いたコメント（自動投稿や Claude の `<!--` で始まるものを除く。issue_io.who）を返す。"""
    out = subprocess.run(
        ["gh", "issue", "view", str(issue), "--json", "body,comments"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=60,  # gh が固まっても、見張りが止まらないように
    )
    data = json.loads(out.stdout)
    notes = [c["body"].strip() for c in data["comments"] if issue_io.who(c["body"]) == "human"]
    return data["body"], "\n\n".join(n for n in notes if n)


def evaluate(plan: dict, issue: int, ignore_change: bool = False) -> Result:
    """ignore_change: 「分け方を変えたい」を、コメントを読んだ Claude が「補足だけ」と判断したときだけ使う。"""
    body, note = fetch_issue(issue)
    return evaluate_body(plan, body, note, ignore_change)


def evaluate_body(plan: dict, body: str, note: str = "", ignore_change: bool = False) -> Result:
    """Issue の本文（まだ書き込んでいないものでもよい）から、回答が揃っているかを判定する。"""
    a = parse_body(body)
    current = [x["id"] for x in plan["articles"]]
    if a.plan_ids and a.plan_ids != current:
        return Result(
            "incomplete",
            ["Issue の分割案が articles.json と違います（分け方を変えたあとは Issue を作り直してください）"],
        )
    titles = {x["id"]: x["title"].replace("　", " ") for x in plan["articles"]}
    return resolve(a, titles, note, ignore_change=ignore_change)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="取り込み確認の Issue を読んで、articles.json と reading.json に写す")
    p.add_argument("--plan", type=Path, required=True, help="articles.json")
    p.add_argument("--issue", type=int, required=True, help="ask_issue.py で作った Issue の番号")
    p.add_argument(
        "--apply",
        action="store_true",
        help="揃っていれば写して、Issue にコメントする（閉じるのは、作業が終わってから。pipeline.py --close）",
    )
    p.add_argument("--wait", action="store_true", help="揃う（または分け方の変更が選ばれる）まで待つ")
    p.add_argument(
        "--await-split",
        action="store_true",
        help="分け方を Issue で聞いたあとに使う。回答の反映を取り消して、画面を「質問あり」にする",
    )
    p.add_argument("--interval", type=int, default=120, help="待つときの確認間隔（秒）")
    p.add_argument("--timeout", type=int, default=6 * 3600, help="待つ最長の時間（秒）")
    p.add_argument(
        "--ignore-change",
        action="store_true",
        help="「分け方を変えたい」のチェックを無視する（コメントを読んで、補足だけだと確かめたときだけ）",
    )
    p.add_argument("--allow-public", action="store_true", help="書き込み先が公開リポジトリでも止めない（既定は止める）")
    args = p.parse_args(argv)
    try:
        if args.apply:
            repo_guard.require_private(args.allow_public)
        if args.await_split:
            repo_guard.require_private(args.allow_public)
            await_split(args.plan, args.issue)
            print("回答の反映を取り消しました。画面は「質問あり」になり、返事が付くと、分け方の確認に進みます")
            return 0
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        deadline = time.monotonic() + args.timeout
        while True:
            result = evaluate(plan, args.issue, args.ignore_change)
            if result.status != "incomplete" or not args.wait or time.monotonic() >= deadline:
                break
            time.sleep(args.interval)
        if result.status == "ready" and args.apply:
            apply_and_comment(args.plan, plan, result, args.issue)
    except (ValueError, OSError, KeyError, json.JSONDecodeError, subprocess.CalledProcessError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    if result.status == "ready":
        print(f"回答が揃っています。対象: {', '.join(result.targets)}")
        print(json.dumps(result.reading, ensure_ascii=False, indent=2))
        return 0
    for line in result.problems:
        print(line)
    return 3 if result.status == "change" else 2


if __name__ == "__main__":
    code = main()
    live.ping()  # 開いている画面へ、変わったことをすぐ知らせる（ローカルだけ）
    sys.exit(code)

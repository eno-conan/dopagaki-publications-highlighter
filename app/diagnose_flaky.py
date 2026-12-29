"""落ちたテストが、決定的な失敗か、flaky かを切り分ける。再実行は、合否の判定ではなく実験に使う。

    uv run --with pytest-repeat python diagnose_flaky.py "tests/test_e2e.py::テスト名"

単独で繰り返し、全部通ったら、条件（同じファイル・全体を並列・負荷）を1つずつ足して、再現するかを見る。
コードは変えないで走らせる。パラメータ付きのテストは、[..] まで指定する。
"""

import argparse
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from importlib.util import find_spec
from pathlib import Path
from typing import NamedTuple

FIXED = "決定的な失敗"
VARYING = "非決定的な要素がある"
FLAKY = "flaky"
CONDITIONAL = "条件つきで再現（flaky の疑い）"
UNRESOLVED = "未解決（再現しない。OK ではない）"

NEXT = {
    FIXED: "仕様と差分を見て、コードと期待値のどちらが誤りかを決める。日付や時刻を使うテストは、別の日に通ることがある",
    VARYING: "実測値を揺らしている原因（描画前の測定、順序の決まらない集まり、時刻、乱数）を探す",
    FLAKY: "固定時間の待ち、描画前の測定、時刻、乱数を疑う",
    CONDITIONAL: "再現した条件から原因を探す",
    UNRESOLVED: "CI（Linux）でだけ落ちるなら、OS・フォント・ブラウザの違いを疑う。失敗の記録を残しておく",
}


class NotRun(Exception):
    """対象のテストの結果が取れない（通った扱いにしない）"""


class Diagnosis(NamedTuple):
    label: str
    stage: str
    results: list[tuple[bool, str]]
    suspect: str = ""


def base_name(name: str) -> str:
    """pytest-repeat が足す回数（[3-30]、[a-3-30]）を外す"""
    name = re.sub(r"\[\d+-\d+\]$", "", name)
    return re.sub(r"-\d+-\d+\]$", "]", name)


def normalize(message: str) -> str:
    """実行のたびに変わるだけの部分（一時フォルダ、ポート、アドレス）をそろえる"""
    message = re.sub(r"[^\s'\"]*pytest-of-[^\s'\"]*", "<tmp>", message)
    message = re.sub(r"(127\.0\.0\.1|localhost):\d+", r"\1:<port>", message)
    return re.sub(r"0x[0-9a-fA-F]+", "0x<addr>", message)


def read_report(path: Path, nodeid: str) -> list[tuple[bool, str]]:
    """junit の XML から、対象のテストの（通ったか, 失敗の文）を読む。飛ばした回は数えない"""
    file, *parts = nodeid.replace("\\", "/").split("::")
    classname = ".".join([file.removesuffix(".py").replace("/", "."), *parts[:-1]])
    target = parts[-1]
    found, names = [], set()
    for case in ET.parse(path).iter("testcase"):
        name = base_name(case.get("name", ""))
        if case.get("classname") != classname or target not in (name, name.split("[")[0]):
            continue
        names.add(name)
        if case.find("skipped") is not None:
            continue
        bad = [e for e in case if e.tag in ("failure", "error")]
        found.append((not bad, bad[0].get("message", "") if bad else ""))
    if len(names) > 1:
        raise NotRun(f"パラメータ付きのテストは、[..] まで指定する: {', '.join(sorted(names))}")
    return found


def classify(results: list[tuple[bool, str]]) -> str | None:
    """全部通ったら None"""
    failed = [normalize(m) for ok, m in results if not ok]
    if not failed:
        return None
    if len(failed) < len(results):
        return FLAKY
    return FIXED if len(set(failed)) == 1 else VARYING


def diagnose(nodeid: str, run, count: int, rounds: int) -> Diagnosis:
    """run(pytest の引数) は、対象のテストの結果の一覧を返す"""
    nodeid = nodeid.replace("\\", "/")
    repeat = ["--count", str(count)]
    stages = [
        ("単独", [nodeid, *repeat], 1, ""),
        ("同じファイル全体", [nodeid.split("::")[0]], rounds, "前のテストが残した状態"),
        ("全体を -n 2", ["-n", "2"], rounds, "並列実行での共有物（ファイル、グローバル変数）"),
        ("負荷をかける（-n 8）", [nodeid, *repeat, "-n", "8"], 1, "固定時間の待ち、描画前の測定"),
    ]
    total = []
    for stage, args, times, suspect in stages:
        results = []
        for _ in range(times):
            got = run(args)
            if not got:
                raise NotRun(f"{stage}: 対象のテストの結果がない（テスト名、収集の失敗、skip を確かめる）")
            results += got
            if classify(results):
                break
        print(f"  {stage}: {len(results)}回中 {sum(not ok for ok, _ in results)}回失敗", flush=True)
        label = classify(results)
        if label:
            return Diagnosis(label if stage == "単独" else CONDITIONAL, stage, results, suspect)
        total += results
    return Diagnosis(UNRESOLVED, "すべて", total)


def run_pytest(nodeid: str):
    def run(args: list[str]) -> list[tuple[bool, str]]:
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.xml"
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-vv", f"--junitxml={report}", *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if not report.exists():
                raise NotRun("pytest が結果を書かなかった:\n" + (done.stdout + done.stderr)[-2000:])
            return read_report(report, nodeid)

    return run


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("nodeid", help="tests/ファイル.py::テスト名（app/ で実行する）")
    parser.add_argument("--count", type=int, default=30, help="単独・負荷で繰り返す回数（既定 30）")
    parser.add_argument("--rounds", type=int, default=3, help="ファイル全体・全体を走らせる回数（既定 3）")
    args = parser.parse_args(argv)
    if "::" not in args.nodeid:
        parser.error("tests/ファイル.py::テスト名 の形で指定する")
    if not find_spec("pytest_repeat"):
        parser.error("pytest-repeat がない。uv run --with pytest-repeat python diagnose_flaky.py で実行する")
    try:
        got = diagnose(args.nodeid, run_pytest(args.nodeid), args.count, args.rounds)
    except NotRun as e:
        print(f"切り分けできない: {e}")
        return 2

    print(f"\n判定: {got.label}")
    print(f"条件: {got.stage}" + (f"（疑うもの: {got.suspect}）" if got.suspect else ""))
    for message, n in Counter(normalize(m) for ok, m in got.results if not ok).most_common(3):
        print(f"\n--- 同じ失敗が {n}回 ---\n{message[:1500]}")
    print(f"\n次にすること: {NEXT[got.label]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

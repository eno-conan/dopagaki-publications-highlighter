"""Issue #40 の試験: GCS をマウントした場所で、`O_EXCL` が2つのうち1つだけを成功させるかを確かめる（使い捨て）。

見張りの Job（`.tick.lock`、`run_state.TickLock`）は、作業フォルダ（GCS FUSE）に `O_CREAT | O_EXCL` でファイルを
作ることで、同時に2本動かないようにしている。これが本当に効くかを、実際の Cloud Run で、2つの実行を同じ時刻に
ぶつけて数える。標準ライブラリだけ。手元では gcloud を使う（ログイン済みであること）。

サブコマンド:
  run    手元の PC で動かす。この試験のファイルをバケット（output/.lockprobe/）に置き、見張りの Job を、引数だけ
         差し替えて2つ同時に実行する。両方の結果と、GCS に残った中身（どちらが書いたか）を集めて、集計する
  probe  Job の中で動く（run が起動する）。決めた時刻に、ロックを取りに行き、結果をマウント先に書く
  collect  run が途中で止まったときに、バケットに残った結果だけを集めて集計する
  local  手元の普通のフォルダで、2つのプロセスを使って同じことをする（試験そのものの確認用。普通のディスクなら、
         必ず1つだけが成功する）

1回の試験（ラウンド）では、次の2つを順に行う。
  excl      `os.open(O_CREAT | O_EXCL | O_WRONLY)` → 書く → `fsync` → `close`。どの段階で失敗したかも残す
  ticklock  本物の `run_state.TickLock(...).acquire()`
片方（B）は、ラウンドごとに、少しずつ遅らせて取りに行く（`--offsets`。0 秒のときが本当の同時）。

使い方（app/ で。値は terraform output などで確かめる）:
  uv run python lock_probe.py run --project <PROJECT_ID> --region <REGION> --bucket <data_bucket>
  uv run python lock_probe.py local          # 試験そのものの確認（GCS は使わない）

結果は `work-dev/lockprobe/<試験ID>.json` にも保存する。バケットに置いたものは、終わったら消す（`--keep` で残す）。
画面には出ない（output/ の下でも、PDF の無いフォルダは本・号として扱われない）。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE_PREFIX = "output/.lockprobe"  # バケットの中の置き場所
CONTAINER_OUTPUT = "/home/app/repo/output"  # Job の中で、バケットの output/ がマウントされている場所
CONTAINER_APP = "/home/app/repo/app"
ROLES = ("A", "B")
METHODS = ("excl", "ticklock")
GCLOUD_TIMEOUT = 180  # gcloud を1回呼ぶときの上限（秒）
DEFAULT_OFFSETS = "0:0:0:0.01:0.03:0.1:0.3"  # B の遅れ（秒）。カンマは gcloud の --args の区切りなので使わない


# ---------------------------------------------------------------- probe（Job の中で動く）


def excl_name(i: int) -> str:
    return f"r{i:03d}-excl"


def ticklock_dir(i: int) -> str:
    return f"r{i:03d}-tl"


def _now() -> float:
    return time.time()


def _sleep_until(t: float) -> None:
    while (left := t - _now()) > 0:
        time.sleep(min(left, 0.5) if left > 0.01 else left)


def try_excl(path: Path, tag: dict) -> dict:
    """O_EXCL で作って、書いて、閉じる。どの段階まで進めたかを返す。claimed は、閉じるまで成功したときだけ True。"""
    r: dict = {"start": _now()}
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        r.update(open="exists", claimed=False, end=_now())
        return r
    except OSError as e:
        r.update(open=f"error: {e!r}", claimed=False, end=_now())
        return r
    r["open"] = "ok"
    r["opened"] = _now()
    stage = "write"
    try:
        os.write(fd, (json.dumps(tag) + "\n").encode())
        stage = "fsync"
        os.fsync(fd)
        stage = "close"
        os.close(fd)
        fd = -1
        r.update(close="ok", claimed=True)
    except OSError as e:
        r.update(close=f"{stage} error: {e!r}", claimed=False)
    finally:
        if fd >= 0:
            with contextlib.suppress(OSError):
                os.close(fd)
    r["end"] = _now()
    return r


def try_ticklock(folder: Path) -> dict:
    """本物の TickLock で取る。acquire が例外を出したら、それも残す（本番では、見張りが落ちることになる）。"""
    from core import run_state

    r: dict = {"start": _now()}
    try:
        r["claimed"] = bool(run_state.TickLock(folder).acquire())
    except Exception as e:  # noqa: BLE001  何が起きたかを残すのが目的
        r.update(claimed=False, error=repr(e))
    r["end"] = _now()
    return r


def read_owner(path: Path) -> dict | None:
    """残ったファイルの1行目（JSON）。読めなければ None。"""
    try:
        line = path.read_text(encoding="utf-8").splitlines()[0]
        return json.loads(line)
    except (OSError, IndexError, ValueError):
        return None


def parse_offsets(s: str) -> list[float]:
    return [float(x) for x in s.split(":") if x != ""] or [0.0]


def probe(
    folder: Path, role: str, t0: float, rounds: int, interval: float, offsets: list[float], settle: float = 5
) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    execution = os.environ.get("CLOUD_RUN_EXECUTION", f"local-{os.getpid()}")
    result: dict = {
        "role": role,
        "execution": execution,
        "started": _now(),
        "t0": t0,
        "interval": interval,
        "offsets": offsets,
        "rounds": [],
    }
    for i in range(rounds):
        delay = offsets[i % len(offsets)] if role == "B" else 0.0
        target = t0 + i * interval + delay
        rec: dict = {"round": i, "delay": delay, "target": target}
        if _now() > target + 0.2:
            rec["late"] = True  # 起動が間に合わなかった。比べない
            result["rounds"].append(rec)
            continue
        _sleep_until(target)
        rec["excl"] = try_excl(folder / excl_name(i), {"role": role, "round": i, "execution": execution})
        _sleep_until(target + interval / 2)
        rec["ticklock"] = try_ticklock(folder / ticklock_dir(i))
        result["rounds"].append(rec)
    # 落ち着いてから、マウント越しに、どちらの中身が残って見えるかを読む（GCS の本当の中身は、run が別に読む）
    time.sleep(settle)
    for rec in result["rounds"]:
        if rec.get("late"):
            continue
        i = rec["round"]
        rec["excl"]["seen"] = read_owner(folder / excl_name(i))
        rec["ticklock"]["seen"] = read_owner(folder / ticklock_dir(i) / ".tick.lock")
    result["finished"] = _now()
    out = folder / f"result-{role}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


# ---------------------------------------------------------------- 集計


def owner_excl(content: dict | None) -> str | None:
    return content.get("role") if content else None


def owner_ticklock(content: dict | None, recs: dict[str, dict]) -> str | None:
    """TickLock の中身は pid と時刻だけなので、時刻が、どちらの acquire の間に入るかで、書いた側を決める。"""
    if not content or "at" not in content:
        return None
    hits = [
        role
        for role, r in recs.items()
        if r.get("claimed") or r.get("error")
        if r["start"] - 0.05 <= content["at"] <= r["end"] + 0.05
    ]
    return hits[0] if len(hits) == 1 else ("?" if hits else None)


def analyze(results: dict[str, dict], truth: dict[str, dict[int, dict | None]]) -> dict:
    """両方の結果と、残った中身（truth[method][round]）から、ラウンドごとの判定と、方法ごとの集計を作る。

    判定:
      ok          1つだけが取れた（残った中身も、その側のもの）
      double      2つとも「取れた」と思った（二重起動になる）
      none        どちらも取れなかった（安全だが、見張りが動かない）
      error       例外や、close での失敗があった（本番の TickLock なら、見張りが落ちる）
      mismatch    1つだけが取れたが、残った中身がもう片方のもの
      skipped     片方の起動が間に合わなかった
    """
    by_round: dict[int, dict[str, dict]] = {}
    for role in ROLES:
        for rec in results.get(role, {}).get("rounds", []):
            by_round.setdefault(rec["round"], {})[role] = rec
    rows = []
    summary = {m: Counter() for m in METHODS}
    by_delay = {m: {} for m in METHODS}
    for i in sorted(by_round):
        pair = by_round[i]
        delay = pair.get("B", {}).get("delay", 0.0)
        row: dict = {"round": i, "delay": delay}
        for m in METHODS:
            if len(pair) < 2 or any(r.get("late") for r in pair.values()):
                verdict = "skipped"
            else:
                recs = {role: pair[role][m] for role in ROLES}
                claimed = [role for role in ROLES if recs[role].get("claimed")]
                content = truth.get(m, {}).get(i)
                owner = owner_excl(content) if m == "excl" else owner_ticklock(content, recs)
                errored = any(
                    r.get("error") or str(r.get("open", "")).startswith("error") or "error" in str(r.get("close", ""))
                    for r in recs.values()
                )
                row[f"{m}_claimed"] = claimed
                row[f"{m}_owner"] = owner
                if len(claimed) == 2:
                    verdict = "double"
                elif errored:
                    verdict = "error"
                elif not claimed:
                    verdict = "none"
                elif owner not in (claimed[0], "?"):
                    verdict = "mismatch"
                else:
                    verdict = "ok"
            row[m] = verdict
            summary[m][verdict] += 1
            by_delay[m].setdefault(str(delay), Counter())[verdict] += 1
        rows.append(row)
    compared = {m: sum(n for v, n in summary[m].items() if v != "skipped") for m in METHODS}
    passed = all(compared[m] > 0 and summary[m]["ok"] == compared[m] for m in METHODS)
    return {
        "rows": rows,
        "summary": {m: dict(summary[m]) for m in METHODS},
        "by_delay": {m: {d: dict(c) for d, c in by_delay[m].items()} for m in METHODS},
        "compared": compared,
        "passed": passed,
    }


LABELS = {
    "ok": "1つだけ成功",
    "double": "二重に成功",
    "none": "どちらも失敗",
    "error": "例外・close で失敗",
    "mismatch": "中身が食い違い",
    "skipped": "比べられず",
}


def report(analysis: dict, title: str) -> str:
    """Issue に貼れる Markdown。"""
    lines = [f"### {title}", ""]
    verdicts = list(LABELS)
    lines.append("| 方法 | " + " | ".join(LABELS[v] for v in verdicts) + " |")
    lines.append("|---|" + "---:|" * len(verdicts))
    for m in METHODS:
        s = analysis["summary"][m]
        lines.append(f"| `{m}` | " + " | ".join(str(s.get(v, 0)) for v in verdicts) + " |")
    lines += ["", "B の遅れ（秒）ごと:", ""]
    for m in METHODS:
        parts = []
        for d, c in sorted(analysis["by_delay"][m].items(), key=lambda kv: float(kv[0])):
            parts.append(f"{d}s: " + ", ".join(f"{LABELS[v]} {n}" for v, n in c.items()))
        lines.append(f"- `{m}`: " + " / ".join(parts))
    bad = [r for r in analysis["rows"] if any(r[m] not in ("ok", "skipped") for m in METHODS)]
    if bad:
        lines += ["", "問題のあったラウンド:", ""]
        for r in bad[:20]:
            lines.append(
                f"- r{r['round']}（遅れ {r['delay']}s）: "
                + ", ".join(f"{m}={r[m]} 取れた側={r.get(f'{m}_claimed')} 中身={r.get(f'{m}_owner')}" for m in METHODS)
            )
    lines += [
        "",
        "**判定: " + ("毎回1つだけが成功した" if analysis["passed"] else "1つだけ、にならないことがあった") + "**",
    ]
    return "\n".join(lines)


def save(run_id: str, data: dict) -> Path:
    path = ROOT / "work-dev" / "lockprobe" / f"{run_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def parse_lines(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        with contextlib.suppress(ValueError):
            if line.strip():
                out.append(json.loads(line))
    return out


# ---------------------------------------------------------------- local（試験そのものの確認）


def run_local(args: argparse.Namespace) -> int:
    run_id = time.strftime("local-%Y%m%d-%H%M%S")
    base = Path(args.dir) if args.dir else Path(tempfile.mkdtemp(prefix="lockprobe-"))
    folder = base / run_id
    t0 = _now() + 2
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "probe",
                "--dir",
                str(folder),
                "--role",
                role,
                "--t0",
                f"{t0:.3f}",
                "--rounds",
                str(args.rounds),
                "--interval",
                str(args.interval),
                "--offsets",
                args.offsets,
                "--settle",
                "0.5",
            ]
        )
        for role in ROLES
    ]
    for p in procs:
        p.wait()
    results = {role: json.loads((folder / f"result-{role}.json").read_text(encoding="utf-8")) for role in ROLES}
    truth = {
        "excl": {i: read_owner(folder / excl_name(i)) for i in range(args.rounds)},
        "ticklock": {i: read_owner(folder / ticklock_dir(i) / ".tick.lock") for i in range(args.rounds)},
    }
    analysis = analyze(results, truth)
    print(report(analysis, f"手元のフォルダ（{folder}）"))
    if not args.dir:
        shutil.rmtree(base, ignore_errors=True)
    return 0 if analysis["passed"] else 1


# ---------------------------------------------------------------- run（手元の PC から、Cloud Run で試す）


def gcloud(*args: str, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    exe = shutil.which("gcloud")
    if not exe:
        raise SystemExit("gcloud が見つかりません。Google Cloud CLI を入れて、ログインしてください")
    # 入力はつながない（gcloud が y/N を聞いてきても、見えないまま待ち続けないように）。
    # Windows では、ターミナルからも切り離す（gcloud がターミナルの設定を変え、改行が効かなくなるのを防ぐ）
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(
            [exe, *args],
            check=check,
            text=True,
            encoding="utf-8",
            capture_output=capture,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            timeout=GCLOUD_TIMEOUT,
        )
    except subprocess.TimeoutExpired as e:
        raise SystemExit(f"gcloud が {GCLOUD_TIMEOUT} 秒で返ってきませんでした: gcloud {' '.join(args[:3])} …") from e


def run_remote(args: argparse.Namespace) -> int:  # noqa: C901
    run_id = time.strftime("%Y%m%d-%H%M%S")
    gs_base = f"gs://{args.bucket}/{PROBE_PREFIX}"
    gs_run = f"{gs_base}/{run_id}"
    container_dir = f"{CONTAINER_OUTPUT}/.lockprobe/{run_id}"
    where = ["--project", args.project, "--region", args.region]

    print(f"試験ID: {run_id}")
    print(f"1) この試験のファイルを {gs_base}/lock_probe.py に置きます")
    gcloud("storage", "cp", str(Path(__file__).resolve()), f"{gs_base}/lock_probe.py", "--project", args.project)

    t0 = _now() + args.lead
    print(f"2) Job {args.job} を、引数を差し替えて2つ同時に実行します（{args.lead:.0f} 秒後に、ぶつけ始めます）")
    names: dict[str, str] = {}
    errors: dict[str, str] = {}

    def launch(role: str) -> None:
        probe_args = [
            f"{CONTAINER_OUTPUT}/.lockprobe/lock_probe.py",
            "probe",
            "--dir",
            container_dir,
            "--role",
            role,
            "--t0",
            f"{t0:.3f}",
            "--rounds",
            str(args.rounds),
            "--interval",
            str(args.interval),
            "--offsets",
            args.offsets,
            "--app",
            CONTAINER_APP,
        ]
        p = gcloud(
            "run",
            "jobs",
            "execute",
            args.job,
            *where,
            "--async",
            f"--args={','.join(probe_args)}",
            "--format=value(metadata.name)",
            check=False,
        )
        if p.returncode == 0:
            names[role] = p.stdout.strip()
        else:
            errors[role] = p.stderr.strip()

    threads = [threading.Thread(target=launch, args=(role,)) for role in ROLES]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        for role, e in errors.items():
            print(f"   {role} の起動に失敗しました:\n{e}", file=sys.stderr)
        return 2
    for role in ROLES:
        print(f"   {role}: {names[role]}")

    deadline = t0 + args.rounds * args.interval + max(offset for offset in parse_offsets(args.offsets)) + 300
    print("3) 両方の結果を待ちます", end="", flush=True)
    while True:
        ls = gcloud("storage", "ls", f"{gs_run}/result-*.json", "--project", args.project, check=False)
        if len([x for x in ls.stdout.split() if x.endswith(".json")]) >= len(ROLES):
            break
        if _now() > deadline:
            print(f"\n   時間内に結果が揃いませんでした。Job の実行のログを見てください（{', '.join(names.values())}）")
            return 2
        print(".", end="", flush=True)
        time.sleep(10)
    print()

    return collect(args.project, args.bucket, run_id, names, args.keep)


def ticklock_round(content: dict, results: dict[str, dict]) -> int | None:
    """TickLock の中身（時刻）が、どのラウンドの acquire の間に入るか。"""
    for role in ROLES:
        for rec in results.get(role, {}).get("rounds", []):
            r = rec.get("ticklock")
            if r and r["start"] - 0.05 <= content.get("at", -1) <= r["end"] + 0.05:
                return rec["round"]
    return None


def collect(project: str, bucket: str, run_id: str, names: dict[str, str], keep: bool) -> int:
    """バケットに残った結果を集めて、集計する（run の続き。run が途中で止まったときは、collect で、これだけ行う）。"""
    gs_base = f"gs://{bucket}/{PROBE_PREFIX}"
    gs_run = f"{gs_base}/{run_id}"
    results = {}
    for role in ROLES:
        p = gcloud("storage", "cat", f"{gs_run}/result-{role}.json", "--project", project, check=False)
        if p.returncode != 0:
            print(f"{gs_run}/result-{role}.json が読めません。Job の実行のログを見てください", file=sys.stderr)
            return 2
        results[role] = json.loads(p.stdout)
    # GCS に本当に残った中身（マウントのキャッシュを通さない）。どちらも、まとめて1回で読む
    excl = gcloud("storage", "cat", f"{gs_run}/r*-excl", "--project", project, check=False).stdout
    tl = gcloud("storage", "cat", f"{gs_run}/r*-tl/.tick.lock", "--project", project, check=False).stdout
    truth: dict[str, dict[int, dict | None]] = {"excl": {}, "ticklock": {}}
    for c in parse_lines(excl):
        truth["excl"][c["round"]] = c
    for c in parse_lines(tl):
        i = ticklock_round(c, results)
        if i is not None:
            truth["ticklock"][i] = c

    if not names:
        names = {role: results[role].get("execution", "?") for role in ROLES}
    analysis = analyze(results, truth)
    text = report(analysis, f"Cloud Run（2つの実行: {', '.join(names.values())}）")
    print()
    print(text)
    path = save(run_id, {"executions": names, "results": results, "truth": truth, "analysis": analysis})
    print(f"\n詳しい結果: {path}")

    if not keep:
        gcloud("storage", "rm", "-r", gs_base, "--project", project, check=False)
        print(f"バケットの {gs_base} を片づけました")
    return 0 if analysis["passed"] else 1


# ---------------------------------------------------------------- 入口


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="GCS マウント上の O_EXCL が、1つだけを成功させるかを確かめる（Issue #40）")
    sub = p.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--rounds", type=int, default=40, help="ぶつける回数（既定 40）")
    common.add_argument("--interval", type=float, default=4.0, help="ラウンドの間隔（秒。既定 4）")
    common.add_argument("--offsets", default=DEFAULT_OFFSETS, help=f"B の遅れ（秒、: 区切り。既定 {DEFAULT_OFFSETS}）")

    r = sub.add_parser("run", parents=[common], help="Cloud Run の Job で試す（手元の PC で動かす）")
    r.add_argument("--project", required=True)
    r.add_argument("--region", required=True)
    r.add_argument("--bucket", required=True, help="作業フォルダのバケット（terraform output data_bucket）")
    r.add_argument("--job", default="dopagaki-tick", help="引数を差し替えて使う Job（既定 dopagaki-tick）")
    r.add_argument("--lead", type=float, default=180, help="起動してから、ぶつけ始めるまでの秒数（既定 180）")
    r.add_argument("--keep", action="store_true", help="バケットに置いたものを消さない")

    co = sub.add_parser("collect", help="バケットに残った結果だけを集めて集計する（run が途中で止まったとき）")
    co.add_argument("--project", required=True)
    co.add_argument("--bucket", required=True)
    co.add_argument("--run-id", required=True, help="run の最初に出た「試験ID」")
    co.add_argument("--keep", action="store_true", help="バケットに置いたものを消さない")

    lo = sub.add_parser("local", parents=[common], help="手元の普通のフォルダで試す（試験そのものの確認）")
    lo.add_argument("--dir", help="使うフォルダ（既定: 一時フォルダ。終わったら消す）")

    pr = sub.add_parser("probe", parents=[common], help="（Job の中で動く）ロックを取りに行き、結果を書く")
    pr.add_argument("--dir", required=True)
    pr.add_argument("--role", choices=ROLES, required=True)
    pr.add_argument("--t0", type=float, required=True)
    pr.add_argument("--settle", type=float, default=5)
    pr.add_argument("--app", help="app/ のフォルダ（core/run_state.py を import する）")

    args = p.parse_args(argv)
    if args.cmd == "probe":
        sys.path.insert(0, args.app or str(Path(__file__).resolve().parent))
        probe(Path(args.dir), args.role, args.t0, args.rounds, args.interval, parse_offsets(args.offsets), args.settle)
        return 0
    if args.cmd == "local":
        return run_local(args)
    if args.cmd == "collect":
        return collect(args.project, args.bucket, args.run_id, {}, args.keep)
    return run_remote(args)


if __name__ == "__main__":
    sys.exit(main())

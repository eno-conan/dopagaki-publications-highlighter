"""参考文献に載せたサイトを、ドメイン（ホスト名）ごとに集計して JSON に書く。リモートとローカルで共有もできる。

`output/` の `references/*.json`（pdf / url の本・号ごとの参考文献。古い `output/<本>/` の形も読む）を読み、
ドメインごとに「確認できた（ok）数・載せられなかった数（status 別）・種類（kind）・
出てきた本・号の数・最初と最後に確認した日」を数える。
パスは見ない（`https://example.com/a/b` も `example.com/c` も `example.com`）。

## 持ち方（同期できるように）
`by_source`（本・号ごとの小計）が正で、`domains`（ドメイン別の合計）は、そこから出した読むための一覧。
各側（リモート・ローカル）は、自分が持っている本・号の小計だけを作り直し、すでにある小計と合わせる。
合わせ方は、同じ本・号なら版（最後に確認した日・リンク数）が新しいほうを採る。違う本・号は両方残す。
何回合わせても結果が変わらないので、二重に数えない。本・号の名前は `by_source` のキーに入る（`output/` は公開しない）。

## 共有
- リモート（Cloud Run）は、GCS の `output/` をマウントしているので、
  `output/reference-domains.json` が、そのままバケット上のファイル。
- ローカルは、環境変数 `DOPAGAKI_SYNC_BUCKET`（バケット名）か `--bucket` があれば、
  同じオブジェクトを `gcloud storage` で読んで合わせ、世代の条件付きで書き戻す。
  同時に書かれたら、読み直して合わせ直す。通信に失敗しても、集計は止めない。

使い方（`app/` で）:
    uv run python reference_domains.py                      # 集計して書き、上位を表示する
    uv run python reference_domains.py --bucket <バケット>   # バケットとも合わせる
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "output"
DEFAULT_OUT = OUTPUT / "reference-domains.json"
BUCKET_ENV = "DOPAGAKI_SYNC_BUCKET"
OBJECT = "output/reference-domains.json"  # バケット上の場所（`output/` をマウントしているので、リモートの書き先と同じ）
STAMP = OUTPUT / ".reference-domains.synced"  # 最後にバケットと合わせた時刻（このファイルの更新時刻）。コミットしない
HOURS_ENV = "DOPAGAKI_SYNC_HOURS"
DEFAULT_HOURS = 6.0
MAX_RETRY = 5
GCLOUD_TIMEOUT = 60


def domain_of(url: str) -> str | None:
    """URL のホスト名（小文字・先頭の `www.` なし・ポートなし）。取れなければ None"""
    try:
        host = urlsplit(url.strip()).hostname
    except ValueError:
        return None
    if not host:
        return None
    return host.lower().removeprefix("www.")


# ---- 数える（本・号ごとの小計） ----


def collect_sources(output: Path = OUTPUT) -> dict[str, dict]:
    """`references/*.json` を読んで、{本・号の名前: {"version": [...], "domains": {...}}} にする"""
    files = [*output.glob("*/*/references/*.json"), *output.glob("*/references/*.json")]  # 新旧どちらの形も
    per: dict[str, dict[str, dict]] = {}
    for path in sorted(files):
        source = path.parent.parent.name
        try:
            refs = json.loads(path.read_text(encoding="utf-8")).get("references", [])
        except (OSError, json.JSONDecodeError):
            continue
        doms = per.setdefault(source, {})
        for r in refs:
            dom = domain_of(r.get("url", "")) if isinstance(r, dict) else None
            if dom is None:
                continue
            d = doms.setdefault(dom, {"status": Counter(), "kinds": Counter(), "dates": []})
            d["status"][r.get("status") or "unchecked"] += 1
            d["kinds"][r.get("kind") or "unknown"] += 1
            if r.get("checked"):
                d["dates"].append(r["checked"])

    out: dict[str, dict] = {}
    for source, doms in per.items():
        entry: dict[str, dict] = {}
        all_dates: list[str] = []
        total = 0
        for dom, d in sorted(doms.items()):
            status = dict(sorted(d["status"].items()))
            n = sum(status.values())
            total += n
            all_dates += d["dates"]
            entry[dom] = {
                "total": n,
                "ok": status.get("ok", 0),
                "not_ok": {k: v for k, v in status.items() if k != "ok"},
                "kinds": dict(sorted(d["kinds"].items())),
                "first": min(d["dates"]) if d["dates"] else None,
                "last": max(d["dates"]) if d["dates"] else None,
            }
        out[source] = {"version": [max(all_dates) if all_dates else "", total], "domains": entry}
    return out


def _version(entry: dict) -> tuple[str, int]:
    v = entry.get("version") or ["", 0]
    return (str(v[0]), int(v[1]))


def merge(existing: dict[str, dict], local: dict[str, dict]) -> dict[str, dict]:
    """本・号ごとに、新しい版を採って合わせる（同じ版なら local）。何回合わせても同じ結果になる"""
    merged = dict(existing)
    for name, entry in local.items():
        old = merged.get(name)
        if old is None or _version(entry) >= _version(old):
            merged[name] = entry
    return dict(sorted(merged.items()))


# ---- 読むための一覧（ドメイン別の合計） ----


def totals(by_source: dict[str, dict]) -> list[dict]:
    acc: dict[str, dict] = {}
    for entry in by_source.values():
        for dom, s in entry.get("domains", {}).items():
            d = acc.setdefault(
                dom,
                {"total": 0, "ok": 0, "not_ok": Counter(), "kinds": Counter(), "sources": 0, "first": [], "last": []},
            )
            d["total"] += s["total"]
            d["ok"] += s["ok"]
            d["not_ok"].update(s["not_ok"])
            d["kinds"].update(s["kinds"])
            d["sources"] += 1
            if s.get("first"):
                d["first"].append(s["first"])
            if s.get("last"):
                d["last"].append(s["last"])
    rows = [
        {
            "domain": dom,
            "total": d["total"],
            "ok": d["ok"],
            "not_ok": dict(sorted(d["not_ok"].items())),
            "kinds": dict(d["kinds"].most_common()),
            "sources": d["sources"],
            "first_checked": min(d["first"]) if d["first"] else None,
            "last_checked": max(d["last"]) if d["last"] else None,
        }
        for dom, d in acc.items()
    ]
    rows.sort(key=lambda x: (-x["ok"], -x["total"], x["domain"]))
    return rows


def render(by_source: dict[str, dict]) -> dict:
    return {"updated": date.today().isoformat(), "domains": totals(by_source), "by_source": by_source}


def load_sources(path: Path) -> dict[str, dict]:
    """書き出したファイルの `by_source`。無い・壊れている・古い形のときは空"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    by = data.get("by_source") if isinstance(data, dict) else None
    return by if isinstance(by, dict) else {}


def dumps(by_source: dict[str, dict]) -> str:
    return json.dumps(render(by_source), ensure_ascii=False, indent=2) + "\n"


def write(out: Path = DEFAULT_OUT, output: Path = OUTPUT) -> dict:
    """今あるファイルと、読んだ参考文献の小計を合わせて書く（他方の本・号の小計は消さない）"""
    by_source = merge(load_sources(out), collect_sources(output))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dumps(by_source), encoding="utf-8")
    return render(by_source)


# ---- バケットとの同期（ローカル用） ----


def _gcloud(args: list[str], runner) -> subprocess.CompletedProcess:
    exe = shutil.which("gcloud") or "gcloud"
    return runner([exe, *args], capture_output=True, text=True, encoding="utf-8", timeout=GCLOUD_TIMEOUT)


def sync(out: Path, bucket: str, *, runner=subprocess.run) -> bool:
    """バケット上の集計を読んで合わせ、世代の条件付きで書き戻す。`out` にも、合わせた結果を書く。成功なら True"""
    url = f"gs://{bucket}/{OBJECT}"
    with tempfile.TemporaryDirectory() as tmp:
        tmpfile = Path(tmp) / "remote.json"
        for _ in range(MAX_RETRY):
            d = _gcloud(["storage", "objects", "describe", url, "--format=value(generation)"], runner)
            gen = d.stdout.strip() if d.returncode == 0 and d.stdout.strip() else "0"  # 無ければ、無い状態を条件にする
            remote: dict[str, dict] = {}
            if gen != "0":
                tmpfile.unlink(missing_ok=True)
                g = _gcloud(["storage", "cp", f"{url}#{gen}", str(tmpfile)], runner)
                if g.returncode != 0:
                    return False
                remote = load_sources(tmpfile)
            merged = merge(remote, load_sources(out))  # out は、write() で自分の小計を入れた後のもの
            text = dumps(merged)
            tmpfile.write_text(text, encoding="utf-8")
            up = _gcloud(["storage", "cp", str(tmpfile), url, f"--if-generation-match={gen}"], runner)
            if up.returncode == 0:
                out.write_text(text, encoding="utf-8")
                return True
            if "412" not in (up.stderr or "") and "precondition" not in (up.stderr or "").lower():
                return False  # 条件の失敗以外（権限・通信）は、やり直さない
    return False


def run(out: Path = DEFAULT_OUT, bucket: str | None = None, *, stamp: Path = STAMP) -> dict:
    """集計して書き、バケットがあれば同期する（失敗しても例外にしない）。pipeline.py から呼ぶ"""
    data = write(out)
    bucket = bucket or os.environ.get(BUCKET_ENV)
    if bucket:
        try:
            ok = sync(out, bucket)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"ドメイン別の集計をバケットと合わせられませんでした: {e}")
        else:
            print("ドメイン別の集計をバケットと" + ("合わせました" if ok else "合わせられませんでした"))
            if ok:
                with contextlib.suppress(OSError):
                    stamp.touch()  # 最後に合わせた時刻（sync_if_due が見る）
            data = render(load_sources(out))
    return data


def sync_hours() -> float:
    try:
        return float(os.environ.get(HOURS_ENV, DEFAULT_HOURS))
    except ValueError:
        return DEFAULT_HOURS


def sync_if_due(
    out: Path = DEFAULT_OUT, *, stamp: Path = STAMP, now: float | None = None, hours: float | None = None
) -> bool:
    """バケットが設定されていて、最後に合わせてから一定時間（既定 6 時間）たっていれば、合わせる。合わせたら True"""
    if not os.environ.get(BUCKET_ENV):
        return False
    limit = (sync_hours() if hours is None else hours) * 3600
    try:
        age = (time.time() if now is None else now) - stamp.stat().st_mtime
    except OSError:
        age = limit  # 一度も合わせていない
    if age < limit:
        return False
    run(out, stamp=stamp)
    return True


def sync_loop(check_every: int = 3600) -> None:
    """ローカルの画面が開いている間、一定時間ごとに、リモートの集計を拾って合わせる（別スレッド用）"""
    while True:
        with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError):
            sync_if_due()
        time.sleep(check_every)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="参考文献に載せたサイトを、ドメインごとに集計する")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="書き先（既定: output/reference-domains.json）")
    p.add_argument("--bucket", help=f"合わせるバケット名（既定: 環境変数 {BUCKET_ENV}。無ければ、ローカルだけ）")
    p.add_argument("--top", type=int, default=15, help="表示するドメイン数")
    args = p.parse_args(argv)
    data = run(args.out, args.bucket)
    doms = data["domains"]
    print(f"{len(doms)} ドメイン・{len(data['by_source'])} 本・号を集計しました → {args.out}")
    for d in doms[: args.top]:
        bad = f"  載せられず {sum(d['not_ok'].values())}" if d["not_ok"] else ""
        print(f"  {d['domain']:<40} ok {d['ok']:>3} / {d['total']:>3}  本・号 {d['sources']}{bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

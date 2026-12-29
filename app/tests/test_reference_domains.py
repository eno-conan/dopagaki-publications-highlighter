import json
import os
from pathlib import Path
from types import SimpleNamespace

import reference_domains as rd


def _refs(root, kind, book, name, refs):
    d = (root / kind / book if kind else root / book) / "references"
    d.mkdir(parents=True)
    (d / f"{name}.json").write_text(json.dumps({"title": "t", "references": refs}), encoding="utf-8")


def _ok(url, checked="2026-11-01", kind="official", status="ok"):
    return {"url": url, "kind": kind, "status": status, "checked": checked}


def test_domain_of():
    assert rd.domain_of("https://WWW.Example.com:8080/a/b?x=1") == "example.com"
    assert rd.domain_of("https://developer.android.com/guide") == "developer.android.com"
    assert rd.domain_of("not a url") is None
    assert rd.domain_of("") is None


def test_domain_ごとに数える(tmp_path):
    _refs(
        tmp_path,
        "pdf",
        "bookA",
        "a",
        [
            _ok("https://example.com/x"),
            _ok("https://www.example.com/y/z", "2026-11-05", "article"),
            _ok("https://example.com/z", "2026-11-03", "article", "login"),
            {"url": "https://other.org/", "kind": "tool"},
        ],
    )
    _refs(tmp_path, "url", "bookB", "b", [{"url": "https://example.com/", "kind": "official", "status": "ok"}])

    by = {d["domain"]: d for d in rd.render(rd.collect_sources(tmp_path))["domains"]}
    ex = by["example.com"]
    assert (ex["total"], ex["ok"], ex["not_ok"], ex["sources"]) == (4, 3, {"login": 1}, 2)
    assert ex["kinds"] == {"article": 2, "official": 2}
    assert (ex["first_checked"], ex["last_checked"]) == ("2026-11-01", "2026-11-05")
    assert by["other.org"]["not_ok"] == {"unchecked": 1}


def test_古い形のoutput_本も読む(tmp_path):
    _refs(tmp_path, "", "oldbook", "a", [_ok("https://example.com/x")])
    assert list(rd.collect_sources(tmp_path)) == ["oldbook"]


def test_合わせる_違う本は両方残り_同じ本は新しい版が勝つ():
    old = {"A": {"version": ["2026-11-01", 3], "domains": {"x.com": {"total": 3}}}, "B": {"version": ["2026-11-02", 1]}}
    new_a = {"version": ["2026-11-09", 3], "domains": {"y.com": {"total": 3}}}
    stale_a = {"version": ["2026-10-01", 9], "domains": {"z.com": {"total": 9}}}
    c = {"C": {"version": ["2026-11-03", 1]}}

    m = rd.merge(old, {"A": new_a, **c})
    assert set(m) == {"A", "B", "C"} and m["A"] is new_a
    assert rd.merge(old, {"A": stale_a})["A"] is old["A"]  # 古い版は、新しい版を上書きしない
    assert rd.merge(m, {"A": new_a, **c}) == m  # 何回合わせても同じ（二重に数えない）


def test_write_すでにある他方の小計を消さない(tmp_path):
    out = tmp_path / "out" / "reference-domains.json"
    _refs(tmp_path / "out", "pdf", "local-book", "a", [_ok("https://example.com/")])
    remote = {"remote-book": {"version": ["2026-11-02", 1], "domains": {"remote.dev": rd_stats()}}}
    out.write_text(json.dumps({"by_source": remote}), encoding="utf-8")

    data = rd.write(out, tmp_path / "out")
    assert {d["domain"] for d in data["domains"]} == {"example.com", "remote.dev"}
    assert set(json.loads(out.read_text(encoding="utf-8"))["by_source"]) == {"local-book", "remote-book"}


def rd_stats():
    return {"total": 1, "ok": 1, "not_ok": {}, "kinds": {"official": 1}, "first": "2026-11-02", "last": "2026-11-02"}


def test_集計にパスを書かない(tmp_path):
    _refs(tmp_path, "pdf", "book", "a", [_ok("https://example.com/secret/path")])
    out = tmp_path / "out.json"
    rd.write(out, tmp_path)
    assert "secret/path" not in out.read_text(encoding="utf-8")


class FakeBucket:
    """gcloud storage の、describe / cp だけをまねる（世代の条件つき）"""

    def __init__(self, content: str = "", fail_first_upload=False):
        self.content, self.gen, self.fail_first_upload, self.calls = content, 1 if content else 0, fail_first_upload, 0

    def __call__(self, cmd, **_kw):
        self.calls += 1
        a = cmd[1:]
        if a[1] == "objects":
            if not self.gen:
                return SimpleNamespace(returncode=1, stdout="", stderr="not found")
            return SimpleNamespace(returncode=0, stdout=f"{self.gen}\n", stderr="")
        src, dst = a[2], a[3]
        if src.startswith("gs://"):  # 読む
            Path(dst).write_text(self.content, encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        want = int(a[4].split("=")[1])  # 書く（--if-generation-match）
        if self.fail_first_upload:
            self.fail_first_upload = False
            self.gen += 1  # 他方が先に書いた
            self.content = json.dumps({"by_source": {"other": {"version": ["2026-11-09", 1], "domains": {}}}})
            return SimpleNamespace(returncode=1, stdout="", stderr="HTTPError 412: pre-condition")
        if want != self.gen:
            return SimpleNamespace(returncode=1, stdout="", stderr="HTTPError 412")
        self.content, self.gen = Path(src).read_text(encoding="utf-8"), self.gen + 1
        return SimpleNamespace(returncode=0, stdout="", stderr="")


def _local(tmp_path):
    out = tmp_path / "reference-domains.json"
    out.write_text(json.dumps({"by_source": {"mine": {"version": ["2026-11-05", 1], "domains": {}}}}), encoding="utf-8")
    return out


def test_sync_バケットに無ければ作り_あれば合わせる(tmp_path):
    out = _local(tmp_path)
    b = FakeBucket()
    assert rd.sync(out, "b", runner=b)
    assert set(json.loads(b.content)["by_source"]) == {"mine"}

    b2 = FakeBucket(json.dumps({"by_source": {"theirs": {"version": ["2026-11-01", 1], "domains": {}}}}))
    assert rd.sync(out, "b", runner=b2)
    assert set(json.loads(b2.content)["by_source"]) == {"mine", "theirs"}
    assert set(json.loads(out.read_text(encoding="utf-8"))["by_source"]) == {"mine", "theirs"}  # ローカルにも戻る


def test_sync_同時に書かれたら_読み直して合わせ直す(tmp_path):
    out = _local(tmp_path)
    b = FakeBucket(json.dumps({"by_source": {}}), fail_first_upload=True)
    assert rd.sync(out, "b", runner=b)
    assert set(json.loads(b.content)["by_source"]) == {"mine", "other"}


def test_sync_権限などの失敗では_やり直さず_False(tmp_path):
    out = _local(tmp_path)

    def denied(_cmd, **_kw):
        return SimpleNamespace(returncode=1, stdout="", stderr="403 Forbidden")

    assert rd.sync(out, "b", runner=denied) is False


def test_sync_if_due_バケット未設定なら何もしない(tmp_path, monkeypatch):
    monkeypatch.delenv(rd.BUCKET_ENV, raising=False)
    called = []
    monkeypatch.setattr(rd, "run", lambda *a, **k: called.append(1))
    assert rd.sync_if_due(tmp_path / "o.json", stamp=tmp_path / "s") is False
    assert called == []


def test_sync_if_due_一定時間たったときだけ合わせる(tmp_path, monkeypatch):
    monkeypatch.setenv(rd.BUCKET_ENV, "b")
    called = []
    monkeypatch.setattr(rd, "run", lambda *a, **k: called.append(1))
    stamp, out = tmp_path / "s", tmp_path / "o.json"

    assert rd.sync_if_due(out, stamp=stamp, hours=6) is True  # 一度も合わせていない
    stamp.touch()
    t = stamp.stat().st_mtime
    assert rd.sync_if_due(out, stamp=stamp, now=t + 5 * 3600, hours=6) is False  # まだ
    assert rd.sync_if_due(out, stamp=stamp, now=t + 7 * 3600, hours=6) is True  # たった
    assert len(called) == 2


def test_run_合わせられたら目印を更新する(tmp_path, monkeypatch):
    _refs(tmp_path, "pdf", "book", "a", [_ok("https://example.com/")])
    out, stamp = tmp_path / "o.json", tmp_path / "s"
    monkeypatch.setattr(rd, "OUTPUT", tmp_path)
    monkeypatch.setattr(rd, "sync", lambda *a, **k: True)
    rd.run(out, "b", stamp=stamp)
    assert stamp.exists()

    stamp.unlink()
    monkeypatch.setattr(rd, "sync", lambda *a, **k: False)
    rd.run(out, "b", stamp=stamp)
    assert not stamp.exists()  # 失敗したときは、次の機会にまたやる


def _remote_env(monkeypatch):
    for n in ("DOPAGAKI_GCP_PROJECT", "DOPAGAKI_GCP_REGION", "DOPAGAKI_JOB_IMPORT", "DOPAGAKI_JOB_TICK"):
        monkeypatch.setenv(n, "x")


def test_起動時_リモートの設定があるのにバケットが無ければエラー(monkeypatch):
    import web

    monkeypatch.delenv("DOPAGAKI_MONITOR", raising=False)
    monkeypatch.delenv(rd.BUCKET_ENV, raising=False)
    assert web.sync_setting_error() is None  # リモートの設定が無い（ローカルだけ）なら、要らない

    _remote_env(monkeypatch)
    assert rd.BUCKET_ENV in (web.sync_setting_error() or "")

    monkeypatch.setenv(rd.BUCKET_ENV, "b")
    assert web.sync_setting_error() is None

    monkeypatch.delenv(rd.BUCKET_ENV)
    monkeypatch.setenv("DOPAGAKI_MONITOR", "0")  # クラウドのサービス（見張りを止めている）は対象外
    assert web.sync_setting_error() is None


def test_tests_never_see_the_local_sync_bucket():
    """この PC に設定があっても、テストには入らない（conftest.py）。入ると、本物のバケットに触る"""
    assert rd.BUCKET_ENV not in os.environ

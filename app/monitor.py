"""開いている質問の Issue を、一定の間隔で見張り、回答が揃ったら、反映して Claude を起動する（`web.py` の中で動く）。

`dev.sh` のウィンドウ（= `web.py`）が開いている間、ずっと続く。毎回、Issue と articles.json を読み直すので、
分け方を変えたあとでも、古い状態のまま止まることはない。

- 回答が揃った（目的・色・最後の「作業開始OK」）→ 反映して Issue にコメントし、Claude を起動する
- 「分け方を変えたい」が選ばれた → チェックとコメントをあわせて意図を読み取るよう、Claude に渡す
  （Issue の内容が変わるまで、1回だけ）
- 回答が足りない・矛盾している → 何もしない（画面の状況は「回答待ち」のまま）
- Claude を同時に動かすのは、ローカルでは2本、リモートでは1本まで（環境変数 DOPAGAKI_PARALLEL で変えられる）。
  空きが無い間は「順番待ち」にして（反映もしない）、空いたあとの確認で始める
- すでに反映済み（split.approved が空でない）の本・号は、対象外
- 画面の「中断」で止めた本・号（作業フォルダに claude-stopped.json がある）は、「再開」されるまで触らない
"""

from __future__ import annotations

import argparse
import contextlib
import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import read_answers
import start
import watch
from core import layout, live, repo_guard, run_state, usage
from core.proc import STOP_MARK, kill_tree, parallel_limit


def stopped_stage(folder: Path) -> str:
    """中断した段階（work / change / queued / plan）。中断していなければ空。"""
    try:
        return str(json.loads((folder / STOP_MARK).read_text(encoding="utf-8")).get("stage", "")) or "work"
    except (OSError, ValueError):
        return ""


def mark_stopped(folder: Path, stage: str) -> None:
    data = {"stage": stage, "at": datetime.now().isoformat(timespec="seconds")}
    (folder / STOP_MARK).write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")


def _approved(plan_path: Path) -> bool:
    """回答を反映済みか。読めないときは False。"""
    try:
        return bool(layout.read_plan(plan_path).get("split", {}).get("approved"))
    except (OSError, ValueError, AttributeError):
        return False


class Monitor:
    def __init__(
        self,
        interval: int = 120,
        open_issues: Callable[[], dict[str, int]] = start.open_issues,
        evaluate: Callable[[dict, int], read_answers.Result] = read_answers.evaluate,
        apply: Callable[[Path, dict, read_answers.Result, int], None] = read_answers.apply_and_comment,
        launch: Callable[[Path, int], subprocess.Popen] = watch.launch_claude,
        launch_change: Callable[[Path, int], subprocess.Popen] = watch.launch_change_review,
        fetch: Callable[[int], tuple[str, str]] = read_answers.fetch_issue,
        output: Path | None = None,
        remote: bool | None = None,
        can_launch: bool = True,
        trigger_tick: Callable[[], None] | None = None,
        max_running: int | None = None,
    ) -> None:
        # remote: Cloud Run 上か。動いている Claude の状態を、メモリではなくファイル（run_state）でも持つ
        # can_launch: Claude を起動できるか。False は、リモートの画面（サービス）。確認と、Job への依頼だけを行う
        # trigger_tick: 見張り（Job）を、いますぐ1回動かす依頼。リモートでは、これが作業を始める唯一の入口
        #   （定期の起動は無い）
        self.remote = repo_guard.is_remote() if remote is None else remote
        self.max_running = max_running or parallel_limit(self.remote)
        self._can_launch = can_launch
        self._trigger_tick = trigger_tick
        self._ended: set[Path] = set()  # 終わった Claude の後始末（使用量の記録など）を済ませたもの
        self._began: dict[Path, float] = {}  # Claude を起動した時刻（所要時間の記録に使う）
        self._reap_lock = threading.Lock()
        self.interval = interval
        # 順番待ちがあるとき、空きができたかを見る間隔（秒）。Issue は読まず、動いている数だけ見る
        self.queue_poll = 3.0
        self._open_issues, self._evaluate, self._apply, self._launch = open_issues, evaluate, apply, launch
        self._launch_change, self._fetch = launch_change, fetch
        self._kind: dict[Path, str] = {}  # 動いている Claude の種類: "change"（意図の読み取り）/ "work"（作業）
        self._waiting: set[Path] = set()  # 意図を読み取って Issue に聞いたので、人の返事を待っているもの
        self._queued: set[Path] = set()  # 回答は揃ったが、ほかの本・号の Claude が動いているので、順番を待っているもの
        # 意図の読み取りが終わり、結果（質問した・Issue を作り直した）を知るための、Issue の読み直しを待っているもの
        self._settling: set[Path] = set()
        self._recheck = threading.Event()  # 読み直しを、定期の確認を待たずに行う合図（1回分）
        self._output = output
        self.running: dict[Path, subprocess.Popen] = {}
        self._starting: set[Path] = set()  # 反映してから、Claude を起動し終えるまでのもの
        self.last_check: datetime | None = None
        self.error = ""
        self.started: list[str] = []  # 起動した本・号の名前
        self._stop = threading.Event()
        self._lock = threading.Lock()

    @staticmethod
    def _handed_digest(plan_path: Path) -> str:
        """Claude に渡したときの Issue の内容。起動し直しても二度渡さないよう、ファイルに残す。"""
        try:
            return (plan_path.parent / "claude-change.hash").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _out(self) -> Path:
        return self._output or start.OUTPUT

    def _busy(self) -> bool:
        """同時に動かす数（max_running）に、空きが無いか。"""
        books = {p.parent.name for p, proc in self.running.items() if proc.poll() is None}
        if self.remote:
            books |= set(run_state.running_books(self._out()))  # 別のコンテナで動いているものも数える
        return len(books) >= self.max_running

    def _reap(self) -> None:
        """終わった Claude を見つけて、後始末をする（1回だけ）。使用量を記録し、リモートでは印も直す。

        ローカルでは、画面の状況の取得（info）のたびに呼ぶ。リモートでは、見張りの Job が、見届けるあいだに呼ぶ。
        """
        with self._reap_lock:
            for plan_path, proc in list(self.running.items()):
                code = proc.poll()
                if code is None or plan_path in self._ended:
                    continue
                self._ended.add(plan_path)
                folder, kind = plan_path.parent, self._kind.get(plan_path, "work")
                log = folder / ("claude-change.log" if kind == "change" else "claude-run.log")
                usage.record(folder, kind, log, self._began.get(plan_path, time.time()), time.time(), code)
                if kind == "work" and read_answers.split_question(folder) is not None:
                    self._waiting.add(plan_path)  # 分け方を聞いて終わった。次の確認を待たずに「質問あり」にする
                if kind == "change" and not self.remote:
                    self._review_ended(plan_path, code)
                if self.remote:
                    run_state.clear_running(folder)
                    if code == 0 and kind == "work":
                        run_state.mark_finished(folder)
                # 開いている画面へ、終わったことを知らせる（仕上げの知らせは、Claude が動いている間に届くため）
                live.ping()

    def _review_ended(self, plan_path: Path, code: int) -> None:
        """意図の読み取りが終わった。そのまま作業まで進めた（反映済み）なら、何もしない。

        異常終了は「中断」にする。質問は届いていないので、返事は待てない。自動でやり直すと利用枠を使い切りかねないので、人の「再開」を待つ。
        """
        folder = plan_path.parent
        # 中断の印があれば、人が止めたもの（止める直前に正常終了していても）。読み直しも待たず、印も上書きしない
        if not folder.is_dir() or _approved(plan_path) or stopped_stage(folder):
            return
        if code == 0:
            self._settling.add(plan_path)
            self._recheck.set()
        else:
            mark_stopped(folder, "change")

    def _settle(self, plan_path: Path) -> None:
        """読み直し待ちを外す（状態が決まった）。待っていたときだけ、画面に知らせる。"""
        if plan_path in self._settling:
            self._settling.discard(plan_path)
            live.ping()

    def _review_was_cut_off(self, plan_path: Path) -> bool:
        """前に起動したサーバーの意図の読み取りが、サーバーと一緒に途中で止まったか。質問は届いていないので、返事は待てない。

        この見張りが起動したものは、終わり方を _reap が見ている。
        作業中の Claude が質問した印（SPLIT_QUESTION）があれば、それより前に止まったログは、いまの質問とは関係ない。
        """
        if self.remote or plan_path in self._kind:
            return False
        log, asked = plan_path.parent / "claude-change.log", plan_path.parent / read_answers.SPLIT_QUESTION
        try:
            if asked.is_file() and log.stat().st_mtime < asked.stat().st_mtime:
                return False
        except OSError:
            return False
        return usage.cut_off(log)

    def _started(self, plan_path: Path, kind: str) -> None:
        """Claude を起動した直後の記録。リモートでは、別のコンテナからも分かるよう、ファイルにも残す。"""
        self._kind[plan_path] = kind
        self._ended.discard(plan_path)
        self._began[plan_path] = time.time()
        if self.remote:
            folder = plan_path.parent
            run_state.write_running(folder, kind)
            run_state.clear_resume_requested(folder)
            if kind == "work":
                run_state.clear_finished(folder)
                run_state.bump_attempts(folder)

    @contextlib.contextmanager
    def _starting_work(self, plan_path: Path):
        """反映してから Claude を起動し終えるまでの間も、「作業中」にする。

        反映は Issue へのコメントで数秒かかる。この間に画面が状況を取ると、「承認済みなのに動いていない」と見えて、
        「中断」と「再開」が出てしまう。リモートでは、画面（別のコンテナ）に分かるよう、先に印を書く。
        """
        self._starting.add(plan_path)
        if self.remote:
            run_state.write_running(plan_path.parent, "work")
        try:
            yield
        except BaseException:
            if self.remote:
                run_state.clear_running(plan_path.parent)
            raise
        finally:
            self._starting.discard(plan_path)

    def _process(self, plan_path: Path, number: int) -> read_answers.Result | None:  # noqa: C901
        """1つの本・号を確認し、揃っていれば反映して Claude を起動する。すでに動いていれば None。"""
        with self._lock:  # 定期の確認と画面のボタンが重なっても、二重に起動しない
            proc = self.running.get(plan_path)
            if proc is not None and proc.poll() is None:
                return None  # すでに Claude が動いている
            if stopped_stage(plan_path.parent):
                return None  # 画面で中断した（「再開」されるまで触らない）
            if self.remote and run_state.running_kind(plan_path.parent):
                return None  # 別のコンテナで、Claude が動いている
            plan = layout.read_plan(plan_path)
            if plan.get("split", {}).get("approved"):
                return None  # すでに反映済み
            # 読み直し待ち（_settling）は、次の状態が決まってから外す。先に外すと、その間（gh を呼ぶ間）や、
            # 途中で失敗したあとに、「回答待ち」に見える
            result = self._evaluate(plan, number)
            if result.status == "ready" and read_answers.split_question(plan_path.parent) == number:
                # 作業中の Claude が分け方を聞いた。「分け方を変えたい」が付いていなくても、返事を分け方の確認に回す
                result = read_answers.Result("change", ["分け方の返事を待っています"])
            if result.status == "change":
                content = self._fetch(number)
                digest = read_answers.content_digest(content)
                if self._handed_digest(plan_path) == digest and self._review_was_cut_off(plan_path):
                    mark_stopped(plan_path.parent, "change")
                    self._settle(plan_path)
                    return None
                if self._handed_digest(plan_path) == digest:  # 同じ内容で、何度も起動しない
                    self._waiting.add(plan_path)
                    self._settle(plan_path)
                elif self._busy():
                    self._queued.add(plan_path)  # 順番待ち（次の確認で、空いていれば渡す）
                    self._settle(plan_path)
                else:
                    self._queued.discard(plan_path)
                    self._waiting.discard(plan_path)
                    (plan_path.parent / "claude-change.hash").write_text(digest, encoding="utf-8")
                    self.running[plan_path] = self._launch_change(plan_path, number)
                    self._settle(plan_path)  # _started のあとだと、すぐ終わった新しい確認の読み直し待ちを消しかねない
                    self._started(plan_path, "change")
                    print(
                        f"[{datetime.now():%H:%M:%S}] Issue #{number} に「分け方を変えたい」が付いています。"
                        "チェックとコメントから意図を読み取っています。",
                        flush=True,
                    )
            if result.status != "change":
                self._waiting.discard(plan_path)
            if result.status not in ("ready", "change"):
                self._queued.discard(plan_path)
            if result.status == "ready" and self._busy():
                self._queued.add(plan_path)  # 順番待ち。反映もまだしない（次の確認で、空いていれば始める）
                self._settle(plan_path)
            elif result.status == "ready":
                self._queued.discard(plan_path)
                with self._starting_work(plan_path):
                    self._apply(plan_path, plan, result, number)
                    self.running[plan_path] = self._launch(plan_path, number)
                    self._settle(plan_path)
                    self._started(plan_path, "work")
                # 起動したウィンドウに出る
                print(
                    f"[{datetime.now():%H:%M:%S}] Issue #{number} の入力が完了しました。"
                    f"「{plan_path.parent.name}」の分割・ハイライト作業を開始しています。",
                    flush=True,
                )
            if result.status not in ("ready", "change"):
                self._settle(plan_path)
            return result

    def answer(self, name: str) -> dict:  # noqa: C901
        """画面の「GitHub の回答を読み込む」と、返事・確定のあとの確認。

        次の確認を待たずに、いま Issue を読む。足りないところは problems で返す。
        """
        if not self._can_launch:
            return self._answer_by_request(name)
        try:
            number = self._open_issues().get(name)
            plan_path = layout.find_book(self._output or start.OUTPUT, name) / "articles.json"
            if number is None or not plan_path.is_file():
                return {"ok": False, "problems": ["質問が見つかりません（すでに閉じていませんか）"]}
            result = self._process(plan_path, number)
        except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.SubprocessError) as e:
            return {"ok": False, "problems": [f"質問を確認できませんでした: {e}"]}
        if result is None and stopped_stage(plan_path.parent):
            return {"ok": False, "problems": ["中断しています。続けるときは「再開」を押してください"]}
        if result is None:
            if self._kind.get(plan_path) == "change":
                return {
                    "ok": True,
                    "message": "Claude が内容を確かめています。終わると、このカードが「質問あり」に変わります",
                }
            return {"ok": True, "message": "すでに作業を始めています"}
        if result.status == "ready" and plan_path in self._queued:
            return {"ok": True, "message": "回答を確認しました。ほかの作業が終わり次第、自動で始めます（順番待ち）"}
        if result.status == "ready":
            self.started.append(name)
            return {"ok": True, "message": "回答を確認しました。作業を始めました"}
        if result.status == "change" and plan_path in self._waiting:
            return {
                "ok": True,
                "message": "Claude は内容を確かめ済みで、あなたの返事を待っています。"
                "画面の「Claude からの質問」で返事を送ってください（分け方を変えないときは「今のままで進めて」）。"
                "「分け方を変えたい」を付けていた場合は、チェックを外して、もう一度押しても進めます",
            }
        if result.status == "change" and plan_path in self._queued:
            return {
                "ok": True,
                "message": "「分け方を変えたい」が付いています。ほかの作業が終わり次第、内容を確かめます",
            }
        if result.status == "change":
            return {
                "ok": True,
                "message": "内容の確認を始めました。終わると、このカードが「質問あり」に変わります（数分）",
            }
        return {"ok": False, "problems": result.problems or ["回答が揃っていません"]}

    def _answer_by_request(self, name: str) -> dict:
        """リモートの画面: 回答が揃っているかを読むだけ。反映と Claude の起動は、見張り（Job）が行う。"""
        try:
            number = self._open_issues().get(name)
            plan_path = layout.find_book(self._out(), name) / "articles.json"
            if number is None or not plan_path.is_file():
                return {"ok": False, "problems": ["質問が見つかりません（すでに閉じていませんか）"]}
            if stopped_stage(plan_path.parent):
                return {"ok": False, "problems": ["中断しています。続けるときは「再開」を押してください"]}
            plan = layout.read_plan(plan_path)
            kind = run_state.running_kind(plan_path.parent)
            if kind == "change":
                return {"ok": True, "message": "Claude が内容を確かめています。終わると「質問あり」に変わります"}
            if kind or plan.get("split", {}).get("approved"):
                return {"ok": True, "message": "すでに作業を始めています"}
            result = self._evaluate(plan, number)
        except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.SubprocessError) as e:
            return {"ok": False, "problems": [f"質問を確認できませんでした: {e}"]}
        if result.status in ("ready", "change"):
            self._request_tick()
            return {"ok": True, "message": "回答を確認しました。まもなく、見張りが作業を始めます（数分かかります）"}
        return {"ok": False, "problems": result.problems or ["回答が揃っていません"]}

    def _request_tick(self) -> bool:
        """見張りの Job を起動する。頼めなければ False。"""
        if self._trigger_tick is not None:
            try:
                self._trigger_tick()
            except (OSError, ValueError, RuntimeError) as e:
                self.error = f"作業の Job を起動できませんでした（もう一度「回答を確定」を押してください）: {e}"
                return False
        return True

    def interrupt(self, plan_path: Path) -> str:
        """画面の「中断」。動いている Claude を止めるか、順番待ちから外して、中断の印を置く。止めた段階を返す。"""
        with self._lock:
            proc = self.running.get(plan_path)
            if proc is not None and proc.poll() is None:
                stage = self._kind.get(plan_path, "work")
                kill_tree(proc)
            elif plan_path in self._settling:
                stage = "change"
            elif plan_path in self._queued:
                stage = "queued"
            elif self.remote and run_state.running_kind(plan_path.parent):
                stage = run_state.running_kind(plan_path.parent)  # 別のコンテナ。止める印を置けば、あちらが自分で終わる
            else:
                raise ValueError("止める作業がありません（すでに終わっていませんか）")
            self._queued.discard(plan_path)
            self._waiting.discard(plan_path)
            self._settling.discard(plan_path)
            mark_stopped(plan_path.parent, stage)
            if not self.remote:
                self._reap()  # いま後始末を済ませる。遅れて走ると、選び直し・再開のあとに、また「中断」にしかねない
            return stage

    def resume(self, plan_path: Path, number: int) -> dict:
        """画面の「再開」。作業の途中なら Claude を起動し直し、それ以外は印を外して、すぐ Issue を確かめる。"""
        folder = plan_path.parent
        with self._lock:
            proc = self.running.get(plan_path)
            if (proc is not None and proc.poll() is None) or (self.remote and run_state.running_kind(folder)):
                # 画面の表示が古かった。望みどおり動いているので、失敗にせず、そう伝える（画面は描き直される）
                return {"ok": True, "message": "すでに作業中です。再開の操作は要りません"}
            if not self._can_launch and run_state.resume_requested(folder):
                return {"ok": True, "message": "すでに再開を依頼しています。まもなく始まります"}
            approved = layout.read_plan(plan_path).get("split", {}).get("approved")
            if not stopped_stage(folder) and not approved:
                raise ValueError("中断していません")  # 反映済みなら、印が無くても（途中で止まったものを）再開できる
            if approved and self._busy():  # 空きが無い。印は外さない
                raise ValueError("ほかの資料の作業が動いています。終わってから、もう一度「再開」を押してください")
            (folder / STOP_MARK).unlink(missing_ok=True)
            # 意図の読み取りを途中で止めたときは、同じ内容でも、もう一度渡す（質問ありと見なさない）
            (folder / "claude-change.hash").unlink(missing_ok=True)
            if self.remote:
                run_state.reset_attempts(folder)  # 人が「再開」したので、自動の起動し直しの回数を数え直す
            if not self._can_launch:  # リモートの画面: 印を外して、見張り（Job）に頼む
                if approved:
                    run_state.clear_finished(folder)  # 残っていると、Job が「正常に終わった」と見て起動しない
                    run_state.mark_resume_requested(folder)
                if not self._request_tick():
                    run_state.clear_resume_requested(folder)
                    return {
                        "ok": False,
                        "problems": ["再開を依頼できませんでした。少し待って、もう一度「再開」を押してください"],
                    }
                return {"ok": True, "message": "再開を依頼しました。まもなく、見張りが続きを始めます"}
            if approved:  # 反映済み = 重要箇所の選定〜仕上げの途中。続きを起動する
                with self._starting_work(plan_path):
                    self.running[plan_path] = self._launch(plan_path, number)
                    self._started(plan_path, "work")
                return {"ok": True, "message": "作業を再開しました（途中まで選んだ重要箇所は、そのまま使います）"}
        result = self.answer(folder.name)
        return {**result, "ok": True, "message": result.get("message") or "再開しました。Issue の回答を確かめます"}

    def forget(self, plan_path: Path) -> None:
        """差し替えた本・号の、覚えている状態を捨てる（古い「質問あり」「順番待ち」が残らないように）。"""
        with self._lock:
            self._waiting.discard(plan_path)
            self._queued.discard(plan_path)
            self._settling.discard(plan_path)
            self._kind.pop(plan_path, None)
            proc = self.running.get(plan_path)
            if proc is not None and proc.poll() is not None:
                del self.running[plan_path]

    def tick(self) -> list[str]:
        """1回確認する。反映して Claude を起動した本・号の名前を返す。"""
        started = []
        self._recheck.clear()  # ここで読み直す。失敗したら、次は定期の確認で行う（gh を呼び続けない）
        try:
            layout.migrate(self._out())  # 古い置き場所が残っていれば、出どころごとのフォルダへ移す
            issues = self._open_issues()
            for p in list(self._settling):
                if p.parent.name not in issues or _approved(p):
                    self._settle(p)  # 質問の Issue が閉じた、または反映済み。下の確認の対象にならない
            for plan_path, number in start.pending_books(issues, self._out()):
                result = self._process(plan_path, number)
                if result is not None and result.status == "ready" and plan_path not in self._queued:
                    started.append(plan_path.parent.name)
            if self.remote and self._can_launch:
                started += self._restart_unfinished(issues)
            self.error = ""
        except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.SubprocessError) as e:
            # 一時的な失敗（ネットワークなど）。次の回で、もう一度試す
            # 画面の下に出るので、人が分かる文にし、詳細は1行だけ括弧に入れる
            detail = (str(e).strip().splitlines() or [type(e).__name__])[0][:120]
            self.error = f"Issue の確認に失敗しました。自動でやり直します（{detail}）"
        self.last_check = datetime.now()
        self.started += started
        return started

    def _restart_unfinished(self, issues: dict[str, int]) -> list[str]:
        """反映済みなのに、Claude が正常に終わらないまま止まった作業（時間切れ・落ちた）を、起動し直す。

        人が中断したもの、いま動いているもの、正常に終わったもの（Issue が閉じていないのは、人の確認待ち）は触らない。
        自動で起動し直すのは、run_state.MAX_ATTEMPTS 回まで（利用枠を使い切らないため）。人が「再開」すれば数え直す。
        """
        restarted = []
        for name, number in sorted(issues.items()):
            plan_path = layout.find_book(self._out(), name) / "articles.json"
            folder = plan_path.parent
            if not plan_path.is_file() or stopped_stage(folder) or run_state.finished(folder):
                continue
            if run_state.running_kind(folder) or run_state.attempts(folder) >= run_state.MAX_ATTEMPTS:
                continue
            plan = layout.read_plan(plan_path)
            if not plan.get("split", {}).get("approved") or self._busy():
                continue
            with self._lock:
                self.running[plan_path] = self._launch(plan_path, number)
                self._started(plan_path, "work")
            print(f"[{datetime.now():%H:%M:%S}] 「{name}」の作業が途中で止まっていたので起動し直しました", flush=True)
            restarted.append(name)
        return restarted

    def once(self, max_seconds: float = 1800, beat: float = 30) -> list[str]:
        """見張りを1回だけ動かす（Cloud Run の Job 用）。待たない。回答が揃っていなければ、何もせず終わる。

        回答が揃った本・号があれば、反映して Claude を起動し、終わるまで見届ける（max_seconds で打ち切る）。
        別の見張りが動いていれば、何もせず終わる。
        """
        lock = run_state.TickLock(self._out())
        if not lock.acquire():
            print("別の見張りが動いているので、何もせず終わります。", flush=True)
            return []
        try:
            deadline = time.time() + max_seconds
            started: list[str] = []
            # 同時に動かす数に限りがあるので、順番待ちの本・号は、前のものが終わったあとに、もう一度確かめて始める
            # （これをしないと、3本送ったとき、最後の1本が、次の Job の起動まで始まらない）
            while True:
                now = self.tick()
                started += now
                if not now:
                    break
                self._supervise(lock, deadline, beat)
                if not self._queued or time.time() >= deadline:
                    break  # 順番待ちが無い・時間切れなら、確かめ直さない
            return started
        finally:
            lock.release()

    def _supervise(self, lock: run_state.TickLock, deadline: float, beat: float) -> None:
        """起動した Claude が終わるまで見届ける。生きていることを知らせ続け、中断の印と時間切れで止める。"""
        while True:
            live = False
            for plan_path, proc in list(self.running.items()):
                if proc.poll() is not None:
                    continue
                live = True
                folder = plan_path.parent
                if stopped_stage(folder) or time.time() > deadline:
                    kill_tree(proc)  # 次の周で、異常終了として後始末する
                else:
                    run_state.write_running(folder, self._kind.get(plan_path, "work"))
            self._reap()
            lock.touch()
            if not live:
                return
            time.sleep(beat)

    def loop(self) -> None:
        # 想定外の失敗でも、見張りを止めない（止まると、順番待ちが二度と始まらない）
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001
                self._record_unexpected(e)
            try:
                self._wait_next(hurry=not self.error)
            except Exception as e:  # noqa: BLE001
                self._record_unexpected(e)
                self._stop.wait(self.queue_poll)  # 失敗が続いても、休みなく回り続けない

    def _record_unexpected(self, e: Exception) -> None:
        self.error = f"Issue の確認で想定外の失敗がありました。自動でやり直します（{type(e).__name__}）"
        print(f"[{datetime.now():%H:%M:%S}] 見張りの確認で例外: {e!r}", flush=True)

    def _wait_next(self, hurry: bool = True) -> None:
        """次の確認まで待つ。順番待ちがあるときは、空きができた時点で（定期の確認を待たずに）戻る。

        hurry=False（直前の確認が失敗した）では、順番待ちがあっても早めない（gh を呼び続けない）。
        """
        deadline = time.monotonic() + self.interval
        while not self._stop.is_set():
            left = deadline - time.monotonic()
            self._reap()  # 画面を開いていなくても、終わった Claude の後始末をする
            if left <= 0 or self._recheck.is_set() or (hurry and self._queued and not self._busy()):
                return
            self._stop.wait(min(left, self.queue_poll))

    def start_thread(self) -> threading.Thread:
        t = threading.Thread(target=self.loop, daemon=True, name="monitor")
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()

    def info(self) -> dict:
        self._reap()  # ローカルでは、ここ（画面の状況の取得）で、終わった Claude の使用量を記録する
        elsewhere = run_state.running_books(self._out()) if self.remote else {}  # 別のコンテナで動いているもの
        own = {p.parent.name: "change" for p in list(self._settling)}
        own |= {p.parent.name: "work" for p in list(self._starting)}
        own |= {
            p.parent.name: self._kind.get(p, "work") for p, proc in list(self.running.items()) if proc.poll() is None
        }
        return {
            "interval": self.interval,
            "last_check": self.last_check.strftime("%H:%M:%S") if self.last_check else "",
            "error": self.error,
            "started": self.started,
            "working": [*own, *(n for n in elsewhere if n not in own)],
            "kinds": {**elsewhere, **own},
            "queued": [p.parent.name for p in self._queued],
            "waiting": [p.parent.name for p in self._waiting],
        }


def main(argv: list[str] | None = None) -> int:
    """`python monitor.py --once`: 見張りを1回だけ動かして終わる（リモートでは、画面が Job として起動する）。"""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="質問の Issue を1回だけ確認し、揃っていれば反映して Claude を動かす")
    p.add_argument("--once", action="store_true", help="1回だけ確認して終わる（必須）")
    p.add_argument("--max-minutes", type=float, default=30, help="Claude を動かす最長の時間（分）。超えたら止める")
    p.add_argument("--beat", type=float, default=30, help="生きていることを知らせる間隔（秒）")
    p.add_argument("--allow-public", action="store_true", help="書き込み先が公開リポジトリでも止めない")
    args = p.parse_args(argv)
    if not args.once:
        p.error("--once を付けてください（常駐の見張りは web.py が行います）")
    try:
        repo_guard.require_private(args.allow_public)
    except repo_guard.PublicRepoError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    mon = Monitor(remote=True)
    started = mon.once(max_seconds=args.max_minutes * 60, beat=args.beat)
    if mon.error:
        print(f"エラー: {mon.error}", file=sys.stderr)
        return 1
    print(f"起動: {', '.join(started) or 'なし'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

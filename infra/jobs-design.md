# 見張り・取り込みの Job 化（設計メモ）

Issue #33。Cloud Run の**サービス**（画面）は、リクエストが無いと CPU が絞られ、ゼロスケールで消える。
今の `web.py` は、裏で子プロセスを起動して待つ作りなので、そのままでは動かない。重い処理は Cloud Run **Jobs** に出す。

## いまの作りで、サービスに置けないもの

| 箇所 | 中身 | 問題 |
|---|---|---|
| `web.py` の `MONITOR`（`monitor.py`） | 2分ごとに Issue を見て、揃ったら `Popen` で Claude を起動する | スレッドも、起動した子プロセスも、メモリ上の状態（`running` / `_queued` / `_kind`）も、インスタンスが消えると失われる |
| `web.py` の `start_import` | `start.py --no-watch` を `Popen` で起動する | 同上。レスポンスを返すと CPU が絞られ、取り込みが止まる |
| `web.py` の `notify_loop` | Windows のトースト通知 | Linux のコンテナでは意味が無い |
| `start.py` の見張り起動 | `cmd /c`、別ウィンドウ | Windows 専用（`--no-watch` なら使わない） |
| `monitor.interrupt`（中断） | `taskkill` / `proc.kill()` | 別コンテナで動く Job のプロセスには届かない |

`DOPAGAKI_MONITOR=0` で、見張りと通知のスレッドを止められる（実装済み）。Cloud Run のサービスは、これを付けて起動する。

## 方針

- **サービス（画面）は、Issue と作業フォルダを読み書きするだけにする。** Claude を起動する部分は Job に出す
- **Job は2種類。同じイメージで、コマンドだけ変える**
  1. `import`: `start.py --no-watch` をそのまま使える（1回で終わる。同期的に Claude を動かす）。画面の「取り込みを始める」は、この Job の実行を API で起動する
  2. `tick`: 回答の確定のとき、画面が、いますぐ起動する（定期の起動はしない。Cloud Scheduler は使わない）。`monitor.tick()` 相当を1回だけ行い、回答が揃った本・号があれば、反映して、**Claude を同期的に動かして**終わるのを待つ（Job の task timeout は最大24時間）
- **状態は、メモリではなくファイルに置く。** 画面の「作業中」「順番待ち」「質問あり」は、`Monitor.info()` ではなく、作業フォルダのファイルから読む
  - 動いている Claude: `claude-running.json`（実行ID・開始時刻・種類・心拍）
  - 順番待ち・質問あり: `claude-queued` / `claude-waiting`（今あるのは `claude-change.hash`、`claude-stopped.json`）
- **同時に動かすのは1本だけ**（今の「同時1本」を保つ）。Job の `parallelism` では、定期起動の重なりを防げない。そこで、GCS の条件付き書き込み（`if_generation_match=0`）で、ロックを原子的に取る。GCS FUSE のマウントでは、ファイルのロックは使えない
- **中断:** `claude-stopped.json` を置き、Job 側は、定期的にそれを見て自分で終わる（Run Jobs の API で実行をキャンセルする方法もある）

## 見つけた落とし穴

1. **`repo_guard` は、調べられないと止めずに通す。** コンテナには `.git` が無く、`gh repo view` が失敗する → **公開リポジトリのガードが黙って効かなくなる**。Job とサービスの両方に `GH_REPO=<owner>/<repo>` を渡す（`gh` は、これを見て対象を決める）。`gh issue list` なども同じ理由で、`GH_REPO` が要る
2. **Claude への指示（`watch.py` の `STEPS` の5）は、`git commit` / `git push` を前提にしている。** コンテナには git の作業コピーが無い。`docs/records.md` の更新は、リモート版では行わない（環境変数で、この手順を外す）か、別の方法にする
3. **Claude Code の認証:** `ANTHROPIC_API_KEY`（Secret Manager）で動かす。許可するツールの絞り方（`ALLOWED_TOOLS`）は、そのまま使える。`gh` は `GH_TOKEN`
4. **`read_answers.py --apply --wait` は、最大24時間、2分ごとに Issue を確認して待つ。** Job で待つと課金されるので、リモート版では待たない。`tick` が、揃っていなければ何もせず終わる
5. **GCS FUSE:** 同じファイルへの同時書き込みは、後勝ちで上書きされる。`articles.json` などを書くのは、同時に1本の Job だけにする（上のロックで守る）。画面は、Issue に書くだけで、これらのファイルは書かない
6. **ゼロスケール:** 画面のインスタンスが消えると、`_issue_cache`、`_last_poll` などのメモリ上のキャッシュも消える。画面を開いたときの待ちが増えるだけで、壊れはしない

## 実装済み（app/）

- `core/run_state.py`: 状態をファイルで持つ部品。`claude-running.json`（種類と心拍。10分途絶えたら止まったと見なす）、`claude-attempts.json`（起動回数。上限2）、`claude-finished.json`（正常に終わった印）、`.tick.lock`（`O_CREAT | O_EXCL`。閉じるまで成功したときだけ取れたことにする。1時間で古い印は取り直す）
- `monitor.py`
  - `Monitor(remote=..., can_launch=..., trigger_tick=...)`。リモートでは、`DOPAGAKI_REMOTE=1` で自動的に有効になる。ローカルの動き（メモリで持つ、`Popen`）は変えていない
  - `python monitor.py --once [--max-minutes 30]`: 1回確認して、揃っていれば反映して Claude を動かし、終わるまで見届けて終わる。揃っていなければ、待たずに終わる。別の見張りが動いていれば、何もせず終わる
  - 見届ける間は、心拍を書き続ける。人が画面で「中断」を押した（`claude-stopped.json`）、または上限の時間を超えたら、Claude を止める
  - 正常に終わらないまま止まった作業（時間切れ・落ちた）は、次の見張りが起動し直す。ただし、2回まで。人が「再開」を押せば、数え直す
  - 画面（`can_launch=False`）は、回答が揃っているかを読むだけで、反映も起動もしない。「作業を始めて」と、見張り（Job）に頼む（`trigger_tick`。無ければ、定期の起動を待つ）。画面の「作業中」の表示と「中断」は、別のコンテナの状態を、ファイルから読む
- `core/repo_guard.py`: `DOPAGAKI_REMOTE=1` のとき、`GH_REPO` が無い、または公開状態を調べられないなら、止める（ローカルは今までどおり、調べられないときは通す）
- `watch.py`: `DOPAGAKI_REMOTE=1` のとき、Claude への指示から、コミット・プッシュ・`docs/records.md` の更新を外し、`git add / commit / push` を許可しない

## 決めたこと・未確認のこと

- **Claude の認証は、サブスクリプション。** `claude setup-token` で作った1年有効のトークンを、`CLAUDE_CODE_OAUTH_TOKEN` として Secret Manager から渡す（`ANTHROPIC_API_KEY` は使わない。両方あると、API キーが優先されるため）。1年で切れるので、入れ替える。利用枠は、手元の利用と分け合う。API キーに切り替えるときは、Secret を入れ替えるだけ
- **確認済み（Issue #40）:** GCS をマウントした場所では、`O_EXCL` の `open` は両方で通ることがあるが、閉じる（GCS に確定させる）ときに、先に確定させた側だけが成功し、負けた側は `ESTALE`（116）になる。実際の Cloud Run で2つの Job を40回同時にぶつけ、二重に取れたことは一度も無かった。`TickLock` は、閉じるまで成功したときだけ取れたことにし、`OSError` は「取れなかった」として扱う。マウントの `precondition-errors`（既定で有効）を切ると、この守りが無くなるので切らない。試験は `app/lock_probe.py`（`uv run python lock_probe.py run --project … --region … --bucket …`。止まったときは `collect --run-id …`）
- **未実装:** 取り込み（`start.py --no-watch`）の Job 化と、画面からの Job の起動（Cloud Run の API）。いま `web.py` の `start_import` は、まだ `Popen` のまま

## 段階

1. （済）`DOPAGAKI_MONITOR=0`
2. （済）`monitor.py` を、状態をファイルで持てる形に直す
3. （一部済）起動の部分を「ランチャー」に分ける: ローカル = `Popen`（そのまま）、リモート = Cloud Run Jobs の実行を API で起動（`trigger_tick` の中身と、取り込みの起動）
4. （済）`monitor.py --once` のエントリポイント。取り込み用は、`start.py --no-watch` がそのまま使える
5. Terraform に Jobs を足す（Cloud Scheduler は、即時の起動で足りるため、足さない）

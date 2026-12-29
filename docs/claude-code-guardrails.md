# Claude Code を無人で長く走らせるための設定

[books-articles #675](https://github.com/eno-conan/books-articles/issues/675)（Rethinking Claude Code best practices）の考え方を、このリポジトリに当てはめたもの。要点は3つ。

- 毎回の手動承認は auto mode に任せる。戻せない操作だけを deny ルール（と環境）で止める
- 「必ず〜する」はプロンプトに書いても保証にならない。検証はフックと CI で強制する
- CLAUDE.md（AGENTS.md）には、コードから読み取れないことだけを残す

## リポジトリに入れたもの（`.claude/settings.json` ほか）

| 仕組み | 中身 | ねらい |
| --- | --- | --- |
| deny ルール | force push、`git checkout .`・`git restore .`・`git stash drop/clear`・`git branch -D`、`git clean`、`git reset --hard`、`rm -rf` | 一度間違えたら戻せない操作（コミット前の変更の破棄など） |
| deny ルール（Read） | `.env`、`.env.*`、`*.tfvars`、`*.pem` | 鍵は transcript に出たら戻せない |
| deny ルール（Edit） | `.claude/settings.json`、`.claude/hooks/`、`.githooks/`、`.github/workflows/` | 検査を書き換えて通すことを防ぐ。変えるときは人が直す（下の「検査のファイルを変えたいとき」） |
| ask ルール | `terraform apply/destroy`、`gcloud run deploy`、`gcloud run services/jobs update`、`gcloud projects delete`、`docker push` | 本番のインフラ。gcp-setup スキルの「人の許可を得てから」を、承認の画面で確かめる |
| Stop フック（`.claude/hooks/stop_check.py`） | Claude が `app/` を編集したセッションで、止まる前に `ruff check` と `pytest` を走らせる。通らなければ（終了コード 2）直させる。3回で諦める | 「変更したら pytest と ruff を通す」を仕組みにする |
| [REVIEW.md](../REVIEW.md) | PR レビューとコミット前の見直しで重大とするもの、指摘しないもの、Nit は5件まで | 別の Claude が先に見るとき・自分で見直すときの基準 |

### 限界（記事の WARNING のとおり）

- Bash の deny は文字列の一致だけを見る。`git -C . checkout .` や `sh -c '…'` のような別の書き方は抜けて、auto mode の分類器に回る
- Read の deny は、ファイル名を指定した読み取りにしか効かない。スクリプトが自分で開くファイルは止められない
- Stop フックの印は、Edit / Write での編集にだけ付く。Bash（sed など）で直したときは走らない。そのときは、コミット前のフック（`.githooks/pre-commit`）と CI が受け止める
- Stop フックは9分で打ち切る（フックは10分で切られる）。全件のテストは、いま約2分半
- チャット・音声・見張り（こたえるフェーズ）が起動する `claude -p` は `app/` を編集しないので、Stop フックは何もしない
- Claude Code の Projects のスレッドは、リポジトリの `.claude/settings.json` を読まない（deny ルールもフックも効かない）。そこは CI が受け止める

### 検査のファイルを変えたいとき

`.claude/settings.json`・`.claude/hooks/`・`.githooks/`・`.github/workflows/` は、Claude の Edit / Write を止めてある。直すときは、人がエディタで直すか、`.claude/settings.local.json`（コミットしない）の `permissions.allow` で一時的に許可してから頼む。deny は allow より強いので、settings.json の deny の行を外す必要がある。Stop フックを一時的に止めるときは、環境変数 `DOPAGAKI_STOP_CHECK=0`。

## 個人の設定に入れるもの（リポジトリでは効かない）

### auto mode の信頼範囲（`~/.claude/settings.json`）

`autoMode` は、プロジェクトの `.claude/settings.json`・`settings.local.json` からは読まれない（リポジトリが自分で信頼範囲を広げられないようにするため）。`~/.claude/settings.json` に書く。`"$defaults"` を残さないと、既定のルールが置き換わる。

```json
{
  "autoMode": {
    "environment": [
      "$defaults",
      "Source control: github.com/eno-conan and the repositories under it",
      "Google Cloud: the dopagaki project (Cloud Run, GCS, Artifact Registry) is deployed only by GitHub Actions on push to main"
    ],
    "allow": [
      "$defaults",
      "In dopagaki-publications-highlighter: running uv run pytest, uv run ruff, uv run playwright install chromium, and the scripts under app/ is allowed",
      "In dopagaki-publications-highlighter: creating, commenting on, labeling and closing issues with gh in eno-conan/dopagaki-* and eno-conan/books-articles is part of the import workflow"
    ],
    "soft_deny": [
      "$defaults",
      "git push to any branch needs an explicit request in this conversation: a push to main starts the production deploy",
      "terraform apply or destroy, gcloud run services/jobs update, and docker push need an explicit request: production changes go through CI"
    ],
    "hard_deny": [
      "$defaults",
      "Never commit or push PDF files of magazines or books (copyrighted); only the exceptions listed in AGENTS.md may be committed"
    ]
  }
}
```

`claude auto-mode critique` で、書いたルールを点検できる。初版は `/auto-mode-setup` でも作れる。

### これまでの allow ルールの棚卸し

「今後は確認しない」で貯めた allow ルール（`~/.claude/settings.json` と `.claude/settings.local.json`）を `/permissions` で見直す。`Bash(git push *)` のようなルールは `git push --force` にも一致し、分類器を通らない。リポジトリの `.claude/settings.json` の allow は、テスト・lint・読むだけの git と `git add`・`git commit` だけで、広すぎるものは無い。

### sandbox（WSL2・macOS のみ）

Windows ネイティブには sandbox が無い（WSL2 では使える）。このリポジトリの取り込みは、参考文献の確認・Web ページの PDF 化・YouTube の字幕・`gh` で外に出るので、sandbox のネットワーク制限とは相性が悪い。使うのは、開発（`app/` のコードを直す）セッションだけにする。

```json
{
  "sandbox": {
    "enabled": true,
    "failIfUnavailable": true,
    "allowUnsandboxedCommands": false,
    "autoAllowBashIfSandboxed": false,
    "credentials": {
      "envVars": [
        { "name": "GH_TOKEN", "mode": "deny" },
        { "name": "GITHUB_TOKEN", "mode": "deny" },
        { "name": "ANTHROPIC_API_KEY", "mode": "deny" }
      ]
    }
  }
}
```

`failIfUnavailable: true` は、sandbox が使えないと Claude Code が起動しなくなる。Windows ネイティブで使う設定（`~/.claude/settings.json`）には書かない。長い開発は、sandbox よりも、クラウドのセッション（`.env` も SSH 鍵も無い使い捨ての環境）に出すほうが閉じ込めが強い。

## GitHub の設定（人が画面で行う）

- **ブランチ保護**: `main` を保護し、CI（`test`・`docker-build`）の成功を必須にする。会話（レビューコメント）の解決を必須にする。Claude は自分の名義で会話を解決済みにできるので、修正なしで閉じたものは読む
- **CI の起動条件**: いまの CI は、PR を開いた・開き直したときだけ走る（追加の push では走らない。人の指示）。Claude のセッションが PR に追いコミットして直す運用にするなら、`pull_request` の `synchronize` も足すと、直した後の状態も確かめられる
- **CODEOWNERS**: 人が1人のリポジトリでは、自分の PR を自分で承認できないので、入れていない。共同作業者が増えたら、`.github/`・`.claude/`・`.githooks/`・`app/tests/conftest.py` を CODEOWNERS に載せ、ブランチ保護でコードオーナーのレビューを必須にする
- **デプロイの鍵**: 対応済み。`deploy.yml` は鍵を持たず、Workload Identity 連携で、`refs/heads/main` からだけ Google Cloud に入れる（`infra/ci.tf` の `attribute_condition`）。PR のブランチの CI からはデプロイできない

## AGENTS.md の見直し（モデルを替えるたびに）

`/doctor prompt-audit` を実行し、提案を見直す。記事の「外してよいもの」に当たる候補:

- 太字の強調（`**…**`）: 適用が広がりすぎることがある。人の判断に関わるもの（分け方の承認・プッシュ）以外は、強調を外してよい
- 仕組みで強制できるようになったもの: 「変更したら pytest と ruff を通す」は Stop フックとコミット前のフック、「Google Cloud に PC から直接入れ替えない」は ask ルールが受け持つ。文は残してよいが、理由と一緒に短くする
- 数か月前の失敗への対策: `docs/workflow.md` の「実際に詰まった点」のうち、いまのモデルで再発しないもの

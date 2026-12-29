# CONTRIBUTING.md

雑誌・書籍のPDFから記事（書籍は章）を切り出し、重要箇所にマーカーを付けるツール。概要は [README.md](README.md)、PDFを取り込む手順の詳細は [docs/workflow.md](docs/workflow.md)。コマンドの実行方法は、このファイルの「動かし方」。

このツールの言葉の定義は [GLOSSARY.md](GLOSSARY.md)。

## 開発の始め方

[uv](https://docs.astral.sh/uv/) と Python 3.11 以上が必要。コマンドは `app/` で実行する。

```bash
cd app
uv sync
```

変更したら、次を通す。

```bash
uv run pytest
uv run ruff check .
```

- コミット前に、`ruff` と `pytest` が全件通るかを自動で確認する。clone したら、次を一度だけ実行する（`app/` を変更するコミットのときだけ動く）

  ```bash
  git config core.hooksPath .githooks
  ```

- Claude Code では、Claude が `app/` を編集したセッションで、止まる前に Stop フック（`.claude/hooks/stop_check.py`）が `ruff check` と `pytest` を走らせ、通るまで直させる（3回で諦める）。deny ルール・ask ルールとあわせて、[docs/claude-code-guardrails.md](docs/claude-code-guardrails.md)
- GitHub Actions でも、PRを開いたとき（と開き直したとき）に同じ確認が走る。追加のpushでは走らないので、コミット前のフックを有効にしておく。手動で走らせたいときは、Actions の「Run workflow」から。通らないPRはマージしない
- 1ファイル・1テストだけ実行する: `uv run pytest tests/test_plan_issue.py -k <名前>`
- **テストが落ちて、flaky か分からないとき**: コードを変える前に、`app/` で `uv run --with pytest-repeat python diagnose_flaky.py "tests/ファイル.py::テスト名"` を走らせる。単独で繰り返し、全部通ったら、同じファイル全体・全体を `-n 2`・負荷（`-n 8`）の順に条件を足して、再現するかを見る（全部通る場合は、全体を何度も走らせるので、十数分かかることがある）。「未解決」は OK ではない
- **E2E が落ちたとき**: そのときの画面の画像・HTML・失敗の内容が、`work-dev/e2e-failures/` に残る（Git には入らない。見終わったら消してよい）
- テストはダミーPDFを生成するので、実PDFがなくても動く。実PDFを使うテストは書かない
- **性質のテスト**（Hypothesis）: 「どんな入力でも崩れない性質」を、入力を自動で作って確かめる。例は `tests/test_answers_roundtrip.py`（質問の Issue を作る → チェックを付け替える → 読む、で人の選択に戻る往復）。ほかに `test_plan_roundtrip.py`（分割案の保存と読み込み、自動の合体案）、`test_paths_toc_property.py`（ファイル名としおり）、`test_markdown_property.py`（要約の HTML が安全であること）、`test_state_property.py`（チェックの書き戻しとピン止め）。入力は辻褄の合うもの（ページ範囲が重ならない、ID が一意など）を作る。反例が見つかったら、直すのと一緒に、個別の例のテストにも足す
- **期待値の変更**: 落ちたテストを、期待値を書き換えて通さない（直すのはコード）。要求が変わって期待値を変えるときは、コードの修正と別のコミットにし、何の要求が変わったかをメッセージに書く。テストの期待値の決め方の考え方は [.claude/skills/mutation-testing/references/test-oracle.md](.claude/skills/mutation-testing/references/test-oracle.md)（期待値を実装と独立に決める、など6つの問い）
- テストは、PC の認証・環境変数・ネットワークに頼らない。`gh` と `claude` を呼ぶ処理は `monkeypatch` で差し替える（差し替え忘れは、`tests/conftest.py` が手元でも落とす。この仕掛けは外さない）
- **画面の E2E テスト**（`tests/test_e2e.py`）: Playwright で本物のサーバーを操作し、ブラウザの中の JS の動き（読み込みの失敗からの自動回復、書きかけのチェックの保持、作業中の自動更新、完了までの流れ）を確かめる。偽の GitHub・Claude は `ui_tour.py` と同じもの。`uv run pytest` に含まれる。手元に Chromium が無ければ飛ばす（初回だけ `uv run playwright install chromium`）。CI は Chromium を入れて走らせ、無ければ落とす。画面の動きを変えたら、ここにも確かめる流れを足す
- Windows では日本語の出力で文字化けすることがあるため、必要なら `PYTHONIOENCODING=utf-8` を付ける
- コメント・コミットメッセージは日本語で書く

## 動かし方（コマンド）

コマンドは `app/` で実行する（セットアップは、上の「開発の始め方」の `uv sync`）。

**画面から**: リポジトリ直下の `./dev.sh` を実行する（Windows では、`dev.bat` のダブルクリックでもよい）。PDF をアップロードすると、取り込みから、回答待ち（Issue）までを自動で行う（[docs/workflow.md](docs/workflow.md) の「ダブルクリックで始める」）。

**手で**: **PDF 1つ（雑誌は1号、書籍は1冊）ごとに**、PDF と同じ名前（拡張子なし）のフォルダ `output/pdf/<PDF名>/` を作り、その中に PDF を置く。そのあと、次の順に実行する。

```bash
cd app
# 1. 記事（書籍は章）を一覧にする。結果は output/pdf/<PDF名>/articles.json に残る
uv run python plan_issue.py --pdf ../output/pdf/<PDF名>/<PDF名>.pdf
# 2. 対象にする記事を記録する（ID は一覧に出るページ範囲。例: p100-105）
uv run python plan_issue.py --pdf ../output/pdf/<PDF名>/<PDF名>.pdf --include p100-105 p120-126
# 3. 本文を読み、重要箇所を output/pdf/<PDF名>/highlights/<ID>.json に書く
# 4. 切り出したPDF（分割/<記事名>.pdf）と、マーカー付きPDF（マーカー付き/<記事名>.pdf）を一括で作る
uv run python build_issue.py --plan ../output/pdf/<PDF名>/articles.json
```

- 書籍は、章に分ける案を作り、人が分け方を承認してから切り出す（PDF は `inbox/` に置く）。コマンドは [docs/workflow.md](docs/workflow.md) の「書籍を取り込む手順」
- 質問の Issue、回答の反映、参考文献の投稿までを続けて行うコマンドは、[docs/workflow.md](docs/workflow.md) の「自動で進める」
- 実際に動かした例は [examples/](examples/README.md)（架空の本。`uv run python build_issue.py --plan ../examples/sample-book/articles.json`）
- **画面の見た目を確かめる**: `uv run python ui_tour.py`（`--open` で、作ったあと開く）。**ユーザーが明示的に指示するまで、実行しない**（画面を変えたコミットの前でも、勝手に作らない）。指示されたら、コミットの直前に `ui-tour.pdf` を差し替え、画面を変えたコミットに含める。新しい表示は、`ui_tour.py` のダミーデータにも足す。Playwright が画面を一通り操作し（アップロード → 回答 → 質問あり → 作業中 → 中断・再開 → 完了 → 再アップロードの警告、ダークモード、スマホの幅）、スクリーンショットを `app-captures/ui-tour.pdf` にまとめる（この PDF だけはコミットする。公開側には送らない）。サンプルの PDF（`examples/sample-book/`）を使い、GitHub にも Claude にもつながない。初回だけ `uv run playwright install chromium` でブラウザを入れる
- Issue への書き込み（`ask_issue.py --create`、`post_references.py --post`、`pipeline.py --issue` など）は、git の `origin` が公開リポジトリのとき、止まる。意図して書くときだけ `--allow-public`（または環境変数 `BOOK_MARKER_ALLOW_PUBLIC=1`）を付ける

## 依存関係の更新（Dependabot）

[.github/dependabot.yml](.github/dependabot.yml) で、毎週 木曜 7:00（日本時間）に、更新を確かめる。Python（`app/` の uv）・GitHub Actions・Docker（`Dockerfile`）・Terraform（`infra/`・`infra/bootstrap/`）の4種類を、**1本の PR** にまとめる（`multi-ecosystem-groups`）。更新が無い週は、PR は作られない。

- PR を開くと CI（ruff・pytest）が走る。通ったら、PR をマージする（`main` に入ると、`app/` や `Dockerfile` の変更は、デプロイが拾う）
- Terraform の更新は、マージしても反映されない。PC から `terraform plan` で差分を確かめてから `apply` する（[gcp-setup スキル](.claude/skills/gcp-setup/SKILL.md)）
- 設定の読み込み結果と、実行の記録は、GitHub の Insights → Dependency graph → Dependabot で見られる。すぐ試したいときは、そこの「Check for updates」を押す

## コミットするもの・しないもの

- PDF（元・切り出し・ハイライト付き）はコミットしない。著作物なので `.gitignore` で除外している
- 正は `highlights/*.json`・`references/*.json`・`articles.json`。切り出したPDFは `app/build_issue.py` で作り直せる生成物なので、直接編集しない
- 色とラベルの定義は `app/apply_highlights.py` の `GROUPS` / `CATEGORIES` だけに置く。他に複製しない

## 人が判断すること

次は人の判断で、コードや AI が勝手に決めない。

- `articles.json` の `target`（対象にするか）
- 書籍の分け方（記事・章の単位とページ範囲）と、その承認の記録 `split.approved`。承認するまで、切り出しも重要箇所の選定も始めない（流れは [docs/workflow.md](docs/workflow.md) の「書籍を取り込む手順」）
- 読み方（目的・重点にする章・使う色）。重要箇所を選ぶ前に選択式で聞き、`reading.json` に残す（[docs/workflow.md](docs/workflow.md) の「読み方を確認する」）

## 重要箇所を選ぶとき

選ぶ前に [docs/highlight-criteria.md](docs/highlight-criteria.md) を読み、`reading.json`（あれば）の答えを確かめる。号や書籍を処理したら、[docs/records.md](docs/records.md) の実績の表に行を足す。実績にないことは推測で補わず、「分かっていないこと」に足す。

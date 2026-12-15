# AGENTS.md

雑誌・書籍のPDFの記事（書籍は章）を切り出し、重要箇所にマーカーを付けるツール。使い方は [docs/workflow.md](docs/workflow.md)、概要は [README.md](README.md)、言葉の定義は [GLOSSARY.md](GLOSSARY.md)、人にも共通のルール（PDFをコミットしない、JSON が正、色とラベルの定義の置き場所）は [CONTRIBUTING.md](CONTRIBUTING.md)、スクリプトとスキルの一覧は [docs/scripts.md](docs/scripts.md)。

## 進め方

人の作業は「PDF を `inbox/` に置いて『作業開始』と言う」と「Issue にチェックを付ける」の2つだけ。AI は次の順で進める。コマンドと細部は [docs/workflow.md](docs/workflow.md) の「自動で進める」（チャットで進める従来の流れも、同じ節）。

1. `output/pdf/<PDF名>/` に PDF を移し（Web ページの URL から作ったものは `output/url/<名前>/`、YouTube の動画の字幕から作ったものは `output/video/<名前>/`、貼り付けたテキスト・テキストファイルから作ったものは `output/text/<名前>/`。画面のカードに「PDF」「URL」「動画」「テキスト」と出る）、分割案を作り（`plan_issue.py`）、対象の本文を読む
2. 分け方の承認・対象・読み方を、1つの Issue にまとめて聞く（`ask_issue.py --create`）。番号とリンクを報告する
3. 回答と最後の「作業開始OK」を待つ（`read_answers.py --apply --wait`）。Issue は作業が終わるまで閉じない
4. 重要箇所と参考文献の候補を選び、`pipeline.py` で仕上げて（サマリー Issue を作る仕上がりでは、リポジトリのラベルから選んで `--label` で付ける。付けるまでが作業）、問題が無ければ `--close` で Issue を閉じる
5. 仕上がりと、人が見ること（未適用のマーカー、載せられなかったリンク）を報告する

「分け方を変えたい」が選ばれたとき（終了コード 3）と、回答が矛盾して揃わないときは、止めて人に聞き直す。
範囲の指示が曖昧で、分け方の変更を含むときは、承認として受け取らず、聞き直す。範囲の指示に含まれない記事の `target` を `false` にするのは、人の指示にもとづく判断。

## 守ること

### 人の判断

- **分け方（記事・章の単位とページ範囲）は、人の承認を得るまで、切り出しも重要箇所の選定も始めない**。承認は、チャット、または Issue の最後の「作業開始OK」で行う。分割案は、ID・ページ範囲・ページ数・章名・合体箇所を一覧にして見せる
- `articles.json` の `target` と `split.approved` は、ユーザーに聞かずに変えない。`split.approved` は、「作業開始OK」のあと `read_answers.py` が写す（`plan_issue.py` は書き換えない）
- **重要箇所を選ぶ前に、対象の本文を読んだうえで、読み方（目的・重点にする章・使う色）を選択式でユーザーに聞く**。答えは `reading.json` に残す。ユーザーに代わって答えない（[docs/workflow.md](docs/workflow.md) の「読み方を確認する」）
- Issue でチェックを付けてよいのは、「対象」の★と、「← 推奨」の項目だけ（人が外せる・付け替えられる）。推奨の無い設問と「作業開始OK」は、AI が埋めない。画面の回答フォームも、推奨を最初から選んで見せ、足りない項目があるときは、確定ボタンを押せなくして、項目をボタンの上に出す
- 書籍の分割案は `plan_issue.py --unit book --auto-merge` で作る（30ページ未満の章は、隣とまとめる。基準は [docs/workflow.md](docs/workflow.md) の「書籍を取り込む手順」）。前書き・おわりに・索引・奥付・部の扉など、本編でないものを省く（`target` を `false` にする）ことは、提案してよい。決めるのは人

### ファイルの扱い

- 書籍のPDFは `inbox/` に置かれる。ユーザーに聞かずに、PDF名（拡張子なし）のフォルダを `output/` の下に作って移し、そこで作業する。移すだけで中身は書き換えない
- 元PDF（作業フォルダ直下の、名前に `_` を含まないPDF）は書き換えない。出力はコピーに対して行う。例外は、読み方の仕上がりが「サマリーIssueのみ」のとき: `pipeline.py` が仕上げたあと、作業フォルダの PDF を消す（自分で消さない）
- 作業中の一時ファイルは、本・号ごとに `work-gai/<本・号の名前>/` に作る（`pipeline.py --close` で自動で消える。本・号に関係しないものは、終わったら自分で消す）。成果物（`articles.json`、`highlights/`、`references/`、`reading.json`）とツールの本体（`app/`、`docs/`）以外を、ほかの場所に置かない
- `work-gai/` の片づけを頼まれたら、`chrome-profile/`・`browser-profile/`・`ui-tour/`・`fare-video/`・`dopagaki-intro/` と `.gitkeep` を残して、ほかはすべて消す
- `accounting/` の記載例（サンプル）には手を加えない。補足は、サンプルの抜粋などを使った、別のドキュメントに作る

### 出すもの

- 参考文献は、`check_links.py` で `ok` になったものだけを載せる。404・ログインが必要・取得できないページは載せない。ボット対策の回避はしない。実ブラウザ（Claude in Chrome）で開けたものだけ `verified_by: "browser"` を付けてよい（[docs/workflow.md](docs/workflow.md) の「参考文献を集める」）
- サマリー Issue のラベルが `accounting/money` の資料は、仕訳例・実例（数字を置いた計算例）・表の図を積極的に入れる。本文にない例は `> [!NOTE]` で断る（[docs/workflow.md](docs/workflow.md) の「会計・税金・お金の資料は…」）
- 実績の表（`docs/records.md`）は、`pipeline.py` が `output/` の JSON から作り直す。**手で書き足さない**。判断メモ（偏り・例外・判断・注意）は、本・号ごとの `notes.json` に1件ずつ書く（形は `app/records_table.py` の冒頭）

### コミットとプッシュ

- **開発（ターミナルでの作業）**: コミットは、変更がまとまったら、聞かずに行ってよい（`main` への直接も可）。軽微な修正（誤字・文言・1行程度）は、単独でコミットせず、次の変更と一緒にする。PDF はコミットしない（例外: `docs/architecture-gcp.pdf`、`work-gai/ui-tour/ui-tour.pdf`、`accounting/記載例/` の架空の記載例 PDF と `別表四のひも付き図.pdf`）
- **プッシュは、ユーザーに言われるまで行わない**（`main` へのプッシュで CI のデプロイが始まる）。コミットと同じコマンドに `git push` を付けない
- **こたえるフェーズ（画面で回答したあと、見張りが無人で起動する作業）**: コミットもプッシュもしない

## 開発

コマンド（`app/` で実行）、テスト、コミットのルールは [CONTRIBUTING.md](CONTRIBUTING.md)。変更したら `uv run pytest` と `uv run ruff check .` を通す。

- 返答・コメント・コミットメッセージは日本語で書く
- 開発では、Superpowers のスキル（グローバル）を、このリポジトリのスキルと合わせて使う。手順が食い違うときは、こちらを優先する。取り込みと、こたえるフェーズでは使わない
  - 不具合は `systematic-debugging`、機能の追加・修正は `test-driven-development`、終わる前は `verification-before-completion`。仕様が決まっていない変更は `brainstorming` から
  - 設計書・計画は `work-gai/<作業名>/` に書き、コミットしない
  - プッシュと PR の作成は、言われるまでしない。サブエージェントは、言われたときだけ使う（ふだんは `executing-plans` で自分で進め、レビューも自分で行う）
- **Chromium が無い・合わないときは、飛ばさずに入れる**: `app/` で `uv run playwright install chromium`（E2E と `ui_tour.py` に必要）。`output/reference-domains.json` はテストのたびに書き換わるので、コミットに含めず `git checkout` で戻す
- **画面（ブラウザに出す HTML・CSS・JS、応答ヘッダ）を作る・変えるときは、先に次のスキルを読む**（ユーザーに言われなくても）。既存の画面を直すときは、無関係な部分まで書き換えず、最小限にとどめる
  - `fixing-accessibility`（ボタン・入力・ダイアログ・フォーカス・キーボード・コントラスト）
  - `frontend-checklist`（HTML・CSS・JS・セキュリティ・性能。新しいページは `test_frontend_checklist.py` の `PAGES` に足す）
  - `ui-states`（データを取って表示する画面の5状態。「読み込み中…」のまま止まる経路を作らない）
  - `usability-heuristics`（操作・ボタン・文言・メッセージ・流れ）
  - `crap-design-principles`（C.R.A.P. 4原則: コントラスト・反復・整列・近接。**画面に触る開発では、見た目の変更に限らず、ボタン・文言・カード・フォーム・一覧の追加や、状態（空・エラー・読み込み）の表示でも、常にこの原則を念頭に置く**（人の指示）。ほかの画面のスキルを使うときも、合わせて見る。色・余白・字の大きさは `ui/web_pages.py` の `:root` の変数を使い、新しい値を足さない。字の大きさ・余白の変数・主ボタンの数は `test_crap_design.py` が確かめる）
- **色を変えたら、`uv run pytest tests/test_contrast.py tests/test_axe.py` を通す**。新しい色の組は `test_contrast.py` の `PAIRS` に足す
- **画面に、プログラムのフォルダ構造（`output/pdf/<本>/`、`inbox/`、`work-gai/` などのパスやフォルダ名）を出さない**。使う人に必要なのは「どこに置いたか」ではなく「何ができたか・次に何をするか」。Issue のコメントや、ログ・コードのコメントは対象外
- **`ui-tour.pdf` は、ユーザーが明示的に指示するまで作らない**。`ui_tour.py` を勝手に実行しない（手順は [CONTRIBUTING.md](CONTRIBUTING.md)）
- 人に見せる図（構成図・仕組みの図）を作る・直すときは、先に [docs/diagram-guidelines.md](docs/diagram-guidelines.md) を読む
- MP4 の動画を作る・直すときは、先に `mp4-video` スキルを読む
- Google Cloud（Cloud Run・IAP・Terraform・CI・構成図）に触るときは、先に `gcp-setup` スキルを読む。デプロイは CI が行う。PC から `docker push` や `gcloud run … update` で直接入れ替えない

## そのほか

詰まりやすい点は [docs/workflow.md](docs/workflow.md) の「実際に詰まった点」。Claude が Issue に書くコメントは、1行目を `<!-- claude -->` にする（`read_answers.py` は、印の無いものだけを人の補足として読む）。

`.steering/` は、これまでの人の指示をテーマ別にまとめたもの（索引は `.steering/README.md`。公開リポジトリには中身を置かない）。画面・流れ・文言などを変えるとき、同じテーマのファイルを先に読み、過去の指示と食い違わないようにする。分類は `workflow/`（取り込みから仕上げ）・`ui/`（画面とデザイン）・`dev/`（開発の進め方・リポジトリ運用）・`cloud/`・`accounting/`・`media/`。新しいテーマは近い分類に、番号なしの名前で足す。更新は `.steering/_tools/spec.txt` を直して `python -I .steering/_tools/build.py`（生成ファイルを直接直すと上書きされる）。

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
- 作業中の一時ファイルは、用途で置き場所を分ける。混ぜない
  - **読み物**（取り込みから Issue 作成まで）: `work-reading/<本・号の名前>/`。`pipeline.py --close` で自動で消える。`replaced/`（差し替え前の控え）・`cancelled/`（取りやめた本）・`start.log`・`.changed` は、プログラムが使う
  - **開発**（機能追加・バグ改修・試作・調査・動画づくり）: `work-dev/<作業名>/`。次の「作業の終わりの片づけ」に従う
  - **いまの画面のキャプチャ集**: `app-captures/ui-tour.pdf`（コミットする）
- 成果物（`articles.json`、`highlights/`、`references/`、`reading.json`）とツールの本体（`app/`、`docs/`）以外を、ほかの場所に置かない
- **作業の終わりの片づけ**: 試作・調査・動画づくりなど、`work-dev/` に何かを作った作業は、終わるとき（Issue を閉じる前、「終わり」と言われたとき）に片づける。その作業で作ったフォルダ・ファイルを一覧にして、「消す」と「残す（理由つき）」に分けて見せ、消してよいかを聞く。`rm` は deny ルールで止まるので、人が `! rm -r work-dev/<名前>` で消せるよう、コマンドまで書く（ほかの手段で消さない）。自分が起動したサーバー・プロセスは、聞かずに止める。残してよいのは、次の作業でも使うと分かっているものだけ。人が先に「消してよい」と言ったものは、聞き直さない
- 作業フォルダの片づけを頼まれたら、対象は `work-dev/` だけ。`.gitkeep` を残して、ほかはすべて消す（ブラウザのプロファイルや動画の素材は、要るときに作り直す）。`work-reading/` の `replaced/` と `cancelled/` は、元の PDF が入ることがあるので、中身を見せて、1つずつ確認してから。`app-captures/` は消さない
- `accounting/` の記載例（サンプル）には手を加えない。補足は、サンプルの抜粋などを使った、別のドキュメントに作る

### 出すもの

- 参考文献は、`check_links.py` で `ok` になったものだけを載せる。404・ログインが必要・取得できないページは載せない。ボット対策の回避はしない。実ブラウザ（Claude in Chrome）で開けたものだけ `verified_by: "browser"` を付けてよい（[docs/workflow.md](docs/workflow.md) の「参考文献を集める」）
- サマリー Issue のラベルが `accounting/money` の資料は、仕訳例・実例（数字を置いた計算例）・表の図を積極的に入れる。本文にない例は `> [!NOTE]` で断る（[docs/workflow.md](docs/workflow.md) の「会計・税金・お金の資料は…」）
- 実績の表（`docs/records.md`）は、`pipeline.py` が `output/` の JSON から作り直す。**手で書き足さない**。判断メモ（偏り・例外・判断・注意）は、本・号ごとの `notes.json` に1件ずつ書く（形は `app/records_table.py` の冒頭）

### コミットとプッシュ

- **開発（ターミナルでの作業）**: コミットは、変更がまとまったら、聞かずに行ってよい（`main` への直接も可）。軽微な修正（誤字・文言・1行程度）は、単独でコミットせず、次の変更と一緒にする。PDF はコミットしない（例外: `docs/architecture-gcp.pdf`、`app-captures/ui-tour.pdf`、`accounting/記載例/` の架空の記載例 PDF と `別表四のひも付き図.pdf`、`accounting/消費税/消費税の基本.pdf`）
- **プッシュは、ユーザーに言われるまで行わない**。コミットと同じコマンドに `git push` を付けない
- **こたえるフェーズ（画面で回答したあと、見張りが無人で起動する作業）**: コミットもプッシュもしない

## 開発

コマンド（`app/` で実行）、テスト、コミットのルールは [CONTRIBUTING.md](CONTRIBUTING.md)。変更したら `uv run pytest` と `uv run ruff check .` を通す（Stop フックが止まる前に走らせる）。**落ちたテストを、期待値を書き換えて通さない**。要求が変わったために期待値を変えるときは、人に確かめてから、コードの修正と別のコミットにする（[.claude/skills/mutation-testing/references/test-oracle.md](.claude/skills/mutation-testing/references/test-oracle.md) の2節）。戻せない操作・検査のファイル（`.claude/`・`.githooks/`・`.github/workflows/`）の編集は deny ルールで止めてあり、本番のインフラ操作は承認を求める。回避せず、人に頼む（[docs/claude-code-guardrails.md](docs/claude-code-guardrails.md)）。

- 返答・コメント・コミットメッセージは日本語で書く
- **作業の分担**: 人から明確な指示がない場合でも、サブエージェントを使ってよい。Opus など上位のモデルで動いているときは、進行役に回り、作業は Sonnet のサブエージェント（Agent ツールの `model: "sonnet"`）に任せる。Sonnet 以下で動いているときは、自分で進める
  - **進行役がする**: 人とのやり取り、設計と計画、作業の切り分け、結果の確認（報告をうのみにせず、差分とテストの出力を見る）、食い違いの判断、コミット
  - **任せる**: 調査、実装とテスト、文書の更新、全テストの実行、レビュー。レビューは、書いた担当とは別のエージェントに頼む
  - **任せない**: 1〜2か所の小さな修正や、すぐ答えられる質問（頼むほうが高くつく）
  - **頼むときに渡す**: 目的、対象のファイル、守る決まり（このファイルのうち関係するもの。プッシュしない、期待値を書き換えない、など）、終わりの条件、報告の形。コミットは進行役だけがする
  - 同時に動かすのは、同じファイルを触らない作業だけ。サブエージェントから、さらにサブエージェントは使わない
  - 取り込みと、こたえるフェーズでは使わない
- **実装する前に、`ai-code-review` の観点を読む**（人の指示）。フロントエンドならフロントエンドの項目、API・サーバーの処理なら API の項目（スキルの「読むもの」の表）。下の画面のスキルは、合わせて読む
- 開発（改修）では、Superpowers のスキル（グローバル）を、このリポジトリのスキルと合わせて使う。手順が食い違うときは、こちらを優先する。取り込みと、こたえるフェーズでは使わない。場面ごとの使いどころ:
  - **仕様が決まっていない**（新しい機能、画面の流れ・文言を変える）: `brainstorming` から。先に `.steering/` の同じテーマを読む
  - **手順が複数ある変更**: `writing-plans` で計画を書き、上の「作業の分担」で進める（分担しないときは `executing-plans`）
  - **機能の追加・修正**: `test-driven-development`。画面に触るときは、上の画面のスキルも読む
  - **不具合・テストの失敗・想定外の動き**: `systematic-debugging`。原因を確かめる前に直さない
  - **まとまった変更のあと**: このリポジトリの `ai-code-review`（差分に当てはまる観点だけを読む）と、`requesting-code-review` の観点と、[REVIEW.md](REVIEW.md) の「重大とするもの」で見直す（上の「作業の分担」のときは、別のエージェントに頼む）。人やレビューの指摘を受けたときは `receiving-code-review`（鵜呑みにせず、確かめてから直す）。確かめて正しかった指摘のうち、自分の見直しで見落としたものは、[eval/review/](eval/review/README.md) に題材として1件足す
  - **影響が差分の外に及びうる変更**（複数の画面・プロセス・環境が同じデータや状態を読む、保存の形や外部ライブラリの使い方を変える）: コミットの前に、このリポジトリの `blast-radius`。小さく明らかな変更では使わない
  - **終わる前・コミットの前**: `verification-before-completion`。`uv run pytest` と `uv run ruff check .`（色を変えたら `test_contrast.py`・`test_axe.py` も）の結果を見てから、終わったと言う
  - **スキルを作る・直す**: `writing-skills`。スキルは一般論に保ち、[docs/scripts.md](docs/scripts.md) の表に足す。モデルが変わったときの棚卸しも、同じ節
  - **このリポジトリの決まりで上書きするところ**: 設計書・計画は `work-dev/<作業名>/` に書き、コミットしない（スキルの既定の置き場所は使わない）。`main` で直接作業してよく、`using-git-worktrees` は使わない。`finishing-a-development-branch` の選択肢にある、プッシュ・PR の作成・マージは、言われるまでしない（コミットで止める）
  - **言われたときだけ使う**: `diagnosing-superpowers`（進め方の振り返り）。`subagent-driven-development`・`dispatching-parallel-agents` は、上の「作業の分担」で要るときに使ってよい（食い違うときは、上を優先する）
- **合言葉「ポテトで」（「poteto で」も同じ）**: 開発の依頼にこの言葉があったら、pstack の `poteto-mode` で進める（スラッシュコマンドは要らない）。言われないのに、自分から使わない
  - 始め方: `~/.claude/plugins/installed_plugins.json` の `pstack@cursor-plugins` の `installPath` を見て、その下の `skills/poteto-mode/SKILL.md` を Read で読み、従う（Skill ツールでは呼べない。パスに版の番号が入るので、決め打ちしない）。見つからなければ、入っていないことを伝え、いつもの進め方で続ける
  - 続く範囲: その会話の間。「ポテト終わり」と言われたらやめる
  - その間は、Superpowers のスキルの代わりに pstack の手順を使う。画面のスキルなど、このリポジトリのスキルは、いつもどおり読む
  - このファイルの決まりを、pstack の手順より優先する（人の承認、プッシュ・PR は言われるまでしない、`uv run pytest` と `uv run ruff check .`、日本語など。pstack の「聞かずに進める」で上書きしない）
  - 取り込みと、こたえるフェーズでは使わない
- **Chromium が無い・合わないときは、飛ばさずに入れる**: `app/` で `uv run playwright install chromium`（E2E と `ui_tour.py` に必要）。`output/reference-domains.json` はテストのたびに書き換わるので、コミットに含めず `git checkout` で戻す
- **画面（ブラウザに出す HTML・CSS・JS、応答ヘッダ）を作る・変えるときは、先に次のスキルを読む**（ユーザーに言われなくても）。既存の画面を直すときは、無関係な部分まで書き換えず、最小限にとどめる
  - `fixing-accessibility`（ボタン・入力・ダイアログ・フォーカス・キーボード・コントラスト）
  - `frontend-checklist`（HTML・CSS・JS・セキュリティ・性能。新しいページは `test_frontend_checklist.py` の `PAGES` に足す）
  - `ui-states`（データを取って表示する画面の5状態。「読み込み中…」のまま止まる経路を作らない）
  - `usability-heuristics`（操作・ボタン・文言・メッセージ・流れ）
  - `crap-design-principles`（C.R.A.P. 4原則: コントラスト・反復・整列・近接。**画面に触る開発では、見た目の変更に限らず、ボタン・文言・カード・フォーム・一覧の追加や、状態（空・エラー・読み込み）の表示でも、常にこの原則を念頭に置く**（人の指示）。ほかの画面のスキルを使うときも、合わせて見る。色・余白・字の大きさは `ui/web_pages.py` の `:root` の変数を使い、新しい値を足さない。字の大きさ・余白の変数・主ボタンの数は `test_crap_design.py` が確かめる）
- **色を変えたら、`uv run pytest tests/test_contrast.py tests/test_axe.py` を通す**。新しい色の組は `test_contrast.py` の `PAIRS` に足す
- **画面に、プログラムのフォルダ構造（`output/pdf/<本>/`、`inbox/`、`work-reading/` などのパスやフォルダ名）を出さない**。使う人に必要なのは「どこに置いたか」ではなく「何ができたか・次に何をするか」。Issue のコメントや、ログ・コードのコメントは対象外
- **`ui-tour.pdf` は、ユーザーが明示的に指示するまで作らない**。`ui_tour.py` を勝手に実行しない（手順は [CONTRIBUTING.md](CONTRIBUTING.md)）
- 人に見せる図（構成図・仕組みの図）を作る・直すときは、先に [docs/diagram-guidelines.md](docs/diagram-guidelines.md) を読む
- MP4 の動画を作る・直すときは、先に `mp4-video` スキルを読む
- Google Cloud（Cloud Run・IAP・Terraform・CI・構成図）に触るときは、先に `gcp-setup` スキルを読む。デプロイは CI が行う（自動では動かない。人が Actions の「Run workflow」で始める）。PC から `docker push` や `gcloud run … update` で直接入れ替えない

### レビューの基準

使うのは作者一人。コードのレビュー（自分で見直すときも、別のエージェントに頼むときも）で「必須」にするのは、次の3つだけ。頼むときは、この基準も渡す。

- 今の使い方で実際に起きる不具合（再現する手順や入力を示せるもの）
- データや成果物（PDF・JSON・Issue）が消える・壊れるもの
- 秘密の漏れ、意図しないクラウドの料金

大人数の同時利用、将来の拡張、体感できない速度の改善は指摘しない。上の「守ること」と「開発」の決まり（テスト、ruff、画面のスキル）は、この基準で緩めない。

## そのほか

詰まりやすい点は [docs/workflow.md](docs/workflow.md) の「実際に詰まった点」。Claude が Issue に書くコメントは、1行目を `<!-- claude -->` にする（`read_answers.py` は、印の無いものだけを人の補足として読む）。

`.steering/` は、これまでの人の指示をテーマ別にまとめたもの（索引は `.steering/README.md`。公開リポジトリには中身を置かない）。画面・流れ・文言などを変えるとき、同じテーマのファイルを先に読み、過去の指示と食い違わないようにする。分類は `workflow/`（取り込みから仕上げ）・`ui/`（画面とデザイン）・`dev/`（開発の進め方・リポジトリ運用）・`cloud/`・`accounting/`・`media/`。新しいテーマは近い分類に、番号なしの名前で足す。更新は `.steering/_tools/spec.txt` を直して `python -I .steering/_tools/build.py`（生成ファイルを直接直すと上書きされる）。

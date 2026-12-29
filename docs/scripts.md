# スクリプト一覧

`app/` の直下は、コマンドとして実行するスクリプト（`uv run python plan_issue.py` など）だけを置く。import されるだけの部品は、役割ごとのフォルダに分ける。

- `core/`: 共通の部品（`layout.py`・`book_state.py`・`proc.py`・`issue_io.py`・`repo_guard.py`・`run_state.py`・`live.py`・`usage.py`・`markdown_lite.py`）
- `ui/`: 画面（`web.py`）が使う部品（`web_pages.py`・`chat.py`・`page_fetch.py`・`chat_page.py`・`memo.py`・`memo_page.py`・`voice_answers.py`・`cloudrun.py`）
- `ingest/`: 取り込みの部品（`text_to_pdf.py`・`contents_page.py`）
- `tests/`: テスト

部品は `from core import layout` のように import する（`app/` が import の起点）。新しい部品はこれらのフォルダに、新しいコマンドは直下に置く。

各スクリプトは単体でも動くが、`build_issue.py` が次の順につなぐ。依存は `mark_pdf.py`（PDFを開く・注釈つきコピーを書く共通部品）が土台。

- `plan_issue.py`: PDFの目次（しおり）から記事（書籍は章）を割り出し（目次が無いときは、本文の章・小見出しから推定する）、`articles.json` に一覧と判断（`target`、`split`）を残す
- `figure_index.py`: 記事（章）ごとの図・表・コード例の数と見出しを、本文から数える（見出し → 言及した文 → AI が整える）。`plan_issue.py` が呼び、数を `articles.json` の `figures`、見出しを `figures.json` に残す。埋め込まれた画像の数（64px 未満の飾りは除く。同じ画像は1枚）も、`images` に残す。`ask_issue.py` が質問の Issue の章の一覧に、`digest.py` がサマリー Issue の「対象」に添える。図そのものは切り出さない
- `split_pdf.py`: `articles.json` の範囲でPDFを切り出す
- `apply_highlights.py`: `highlights/<ID>.json` の `text` をPDF本文から探してマーカーを付ける。`GROUPS` / `CATEGORIES`（色とラベル）の唯一の定義もここ
- `check_links.py`: 参考文献JSON（`references/<ID>.json`）のリンクを取得して確認する（404・ログイン必須・ボット扱いを除く）
- `post_references.py`: 確認できたリンクだけを、Issue のコメントとして投稿する。`--refs-dir` で全章をまとめて1つのコメントにし（同じリンクは1つ）、Issue の最後に置く（`pipeline.py` が使う）。`--refs` は1章1コメント（以前の Issue 用。`--sync` で、あれば書き換え・無ければ投稿）。元記事（`source.json` の URL）は載せず、1章に5本まで（前から）。画面の「よむ」も同じ
- `ask_issue.py` / `read_answers.py`: 分け方の承認・対象・読み方を1つの Issue で聞き、チェックを `articles.json` と `reading.json` に写す
- `web.py`（リポジトリ直下の `dev.sh`（Windows のダブルクリックは `dev.bat`）から起動）: ブラウザからの PDF アップロード（`inbox/` に保存）と、状況表示・回答フォーム・Claude とのやりとり・通知のローカル画面。取り込みの開始に `start.py` を使う（既定は 127.0.0.1 のみ。Cloud Run では `DOPAGAKI_BIND` などの環境変数で切り替える）
- `core/live.py`: 状態が変わったことを、開いている画面へすぐ知らせる（ローカルだけ）。`ask_issue.py`・`read_answers.py`・`pipeline.py`・`start.py` は、終わりに `work-reading/.changed` を触る（`ping()`）。`web.py` の見張り（`watch_loop`）が気づいて、Issue 一覧の使い回しを捨て、つながっている画面へ SSE（`/events`）で「changed」を送る。画面は、受け取った瞬間に一覧と「こたえる」の件数を更新する。Cloud Run は、作業が別の Job で動き、サーバーも複数になるので使わず（`/events` は 404）、画面のポーリング（1分、待っている間は10秒）で更新する
- `ingest/text_to_pdf.py`: 貼り付けたテキスト・テキストファイル（`.txt`・`.md`）を、Chromium で PDF にして `inbox/` に置く（印は `inbox/<名前>.url.json` で、`kind: text`。本文も印の中。`web_to_pdf.convert_pending` が回す）。貼り付けは 10,000 字、ファイルは 1MB・200,000 字まで（超えたら切り詰めずに断る）。Markdown の見出しはしおりになる。出どころは `output/text/<名前>/source.json`。仕上がりは「サマリーIssueのみ」だけ
- `video_to_pdf.py`: YouTube の動画の字幕（文字起こし）を、Chromium で PDF にして `inbox/` に置く（印は Web ページと同じ `inbox/<名前>.url.json` で、`kind: video`。`web_to_pdf.convert_pending` が回す）。字幕は yt-dlp で取る（投稿者の字幕 → 自動字幕の原文）。2時間まで・ライブ配信と字幕なしは断る（送るときに `web.py` が確かめる）。自動字幕は聞き間違いを含むので、PDF の先頭に断り書きと、動画のタイトル・説明文（綴りの手がかり）を入れる。出どころは `output/video/<名前>/source.json`。仕上がりは「サマリーIssueのみ」だけ（質問の Issue も、この選択肢だけを出す）
- `web_to_pdf.py`: Web ページの URL を、Chromium で PDF にして `inbox/` に置く（`start.py` の最初の工程。画面は変換待ちの印 `inbox/<名前>.url.json` を置くだけ）。内部ネットワークへの要求は、すべて断る。出どころは `output/url/<名前>/source.json`
- `ui/voice_answers.py`: 回答パネルの「声や文章でまとめて答える」。文字起こし（ブラウザの音声認識。Claude は音声を受け取らない）を、ツール無しの `claude -p` で解釈し、変えるチェックだけを返す（`web.py` の `/api/voice`）。Issue には書かず、画面のチェックに反映するだけ。保存は既存の「下書き保存」「確定」。「作業開始OK」は扱わない
- `ui/chat.py`・`ui/chat_page.py`: 「よむ」の資料について質問して確かめるチャット（#143）。`ui/chat.py` は、資料の要約・重要箇所・確認済みの参考文献を材料に、ツール無しの `claude -p` で答え（質問に URL があれば、`ui/page_fetch.py` が認証なしで中身を読んで添える）、やり取りをサマリー Issue に残すコメントの下書きにする（`web.py` の `/api/chat`・`/api/chat-ask`・`/api/chat-draft`）。投稿（`/api/chat-comment`）は、人が下書きを確かめて押したときだけ。やり取りはサーバーに持たず、画面がブラウザに保存する。ローカル版では画像も添えられ、サーバーはディスクに書かずに `claude -p` へ渡す（#152）。人が選んだ画像は、投稿のときにサマリー Issue のリポジトリへコミットする。`ui/chat_page.py` は、資料の詳細を確認するページ（要約と「質問して確かめる」。`/chat?name=<資料>`）の HTML・CSS・JS で、`ui/web_pages.py` が登録する
- `ui/related.py`・`ui/related_page.py`: 過去の Issue（クローズ済み・作業のやりとりの Issue を含む）から、いま調べていることに近いものを探す（#173）。読むだけで、Issue には何も書かない。`ui/related.py` は、Issue とコメントを `gh api` で全部読み（5分は使い回す）、言葉の一致（日本語は2文字ずつ）で上位30件を候補にして、ツール無しの `claude -p` に意味の近いものを選ばせる。言葉で探すときは、その前にもう1回呼んで言い換えを挙げさせ、文字が重ならない資料も候補に入れる（資料から探すときは、選ぶ1回だけ）。AI の答えは検証し（候補に無い番号・重複は捨てる）、見せる該当箇所は Issue の原文から抜く。AI を呼べなかったときは、言葉の一致の順で、理由なしで出す。`ui/related_page.py` は、言葉で探すページ（`/find`、`/api/find`）と、詳細を確認するページの「過去の資料とつなげる」（開いただけでは探さず、「過去の資料を探す」を押したときに探す。`/api/related`）の HTML・CSS・JS。結果は画面に出すだけで、残したいものは「質問して確かめる」で残す。`ui/sessions.py` は、このパソコンに残っている、このリポジトリの Claude Code の会話（`~/.claude/projects/`）を、同じ検索の対象に加える（第二段階）。読むのは人と Claude の本文だけで、自動処理（`sdk-cli`）の会話は除く。クラウド版では読まない。claude.ai のチャットは対象外。候補を選ぶ Claude は `haiku`
- `ui/explainer.py`・`ui/explainer_render.py`・`ui/explainer_player.html`: 資料を土台に理解を広げる動画（#139。ローカル版だけ。詳細を確認するページの「動画で広げる」）。`explainer.py` は、台本（JSON。表紙・箱・段階・表・比較・まとめ）の確認と、ペースの決まりによる時間の割り当てと、台本づくり（ツール無しの `claude -p`。時間は書かせない）。`explainer_render.py` が、Chromium で描いて ffmpeg で MP4（1920x1080、音声なし）にする。台本・状況・MP4 は資料の作業フォルダの `explainer/` に置く（Git には入れない）。書き出しは裏のスレッドで、同時に1つ。基準は `material-video` スキル（`web.py` の `/api/explainer…`・`/explainer/<資料>/video.mp4`）
- `core/issue_io.py`: 画面から質問の Issue を読み書きする部品（回答フォームの項目、チェックの書き戻し、コメントの書き手の区別）。Issue が正
- Claude が Issue に書くコメントは、1行目を `<!-- claude -->` にする（人のコメントと見分けるため。`read_answers.py` は印の無いものだけを人の補足として読む）
- `start.py`: `inbox/` の PDF を移し、分割案と質問の Issue まで進め、回答待ちの見張り（`watch.py`）を別ウィンドウで起動する（ローカル限定）。案づくりは `core/proc.py` の `parallel_limit` まで並行し、画面の「中断」（作業フォルダの印）があるものだけを止める
- `core/proc.py`: `start.py` と `monitor.py` で共通の決まり（同時に動かす Claude の数、プロセスの止め方、起動した側と一緒に止める設定、中断と案づくり中の印の名前）
- `core/book_state.py`: 資料の状態（回答待ち・作業中・中断など）の判定の順番、画面での呼び名、許す操作、次に移る先の表。画面と見張りの判定は、ここだけを直す。操作の順番をランダムに試すテストは `tests/test_book_state_machine.py`（深く流すときは、環境変数 `DOPAGAKI_STATE_EXAMPLES=600`）
- `watch.py`: 「作業開始OK」を待って反映し、許可を絞った Claude（`claude -p`）を起動して続きを進める（ローカル限定）
- `memo_triage.py`: メモ帳の Issue（ラベル `memo`）のコメントにある URL を下見して返信する。`.github/workflows/memo.yml` が呼ぶ（#203）
- `post_summaries.py`: 英語の本・記事の日本語の要約（`summaries/<ID>.json`）を、章ごとに Issue のコメントとして投稿する（`--sync`）。各コメントの冒頭には、`gist`（結論の1〜2文）が `[!IMPORTANT]` の囲みで出る。要約は読み方の Issue で「短め」「標準」を選んだときだけ。ハイライトは原文のまま、日本語は要約と `reason`
- `translation.py`: 英語の記事の全文の和訳（`translations/<ID>.md`）。質問の Issue で選べるようにするか（原文が英語か）の判定、仕上げのときの抜け・短すぎの点検、「よむ」の詳細に出す中身の読み込み。訳すのは Claude（docs/workflow.md の「全文の和訳を付ける」）。Issue には載せない
- `continuation.py`: 続きの資料（#225）。`parent.json`（続きの元のよみもの）の読み書きと、こたえる用 Issue・サマリー Issue を親のサブ Issue にする（`gh issue edit --parent`。失敗しても止めず、やり直す）、取りやめたときの `--remove-parent`、よむの親子（`family`）
- `visits.py`: 「よむ」の詳細ページを開いた回数（`output/visits.json`）。一覧のバッジの右と、詳細の「アクセス：N回」に出す
- `digest.py`: 読み方の「仕上がり」で「サマリーIssueのみ」「両方」を選んだときの、別のサマリー Issue（題は `<書名>（summary）`。前の形の `サマリー: <書名>` も読む）を作る・探す。作る先は、環境変数 `DOPAGAKI_DIGEST_REPO`（`owner/name`。無ければ、読み方の Issue と同じリポジトリ）。作ったら、読み方の Issue に、サマリー Issue の URL をコメントする（1行目 `<!-- claude -->`、目印 `<!-- digest-link -->`。あれば重ねて書かない）。`--label` で、作ったサマリー Issue にラベルを付ける（リポジトリに無いラベルは付けない）。番号とリポジトリは `output/pdf/<名前>/digest.json`。Web ページ由来なら出どころ（URL）を先頭に書く。「対象」の前に、`keywords.json` のキーワード（2〜3個）を載せる（すでにある Issue は、キーワードの節だけ書き換える）。`post_references.py`・`post_summaries.py` は、`--repo` でサマリー Issue のリポジトリに書く（`pipeline.py` が渡す）
- `core/summary_md.py`: 要約JSONから、Issue と画面で共通の Markdown（冒頭の結論の囲み＋本文）を組み立てる
- `core/markdown_lite.py`: 要約の Markdown を、画面（「よむ」）用の HTML にする小さな変換（段落・箇条書き・引用・GitHub のアラート `> [!TIP]` など・太字・コード・リンク）。HTML は通さず、リンクは http(s) だけ。Issue と同じ見た目にするためのもの
- `reference_domains.py`: `output/` の `references/*.json` を読み、載せたサイトをドメイン（ホスト名。パスは見ない）ごとに集計して `output/reference-domains.json` に書く（確認できた数・載せられなかった数・種類・出てきた本・号の数・最初と最後に確認した日）。本・号ごとの小計（`by_source`）が正で、ドメイン別の合計はそこから出す。自分の本・号の小計だけを作り直し、すでにある他方の小計と合わせる（同じ本・号は新しい版が勝つ。何回やっても二重に数えない）。リモートは GCS のマウントがそのまま共有の場所。ローカルは、環境変数 `DOPAGAKI_SYNC_BUCKET`（または `--bucket`）があれば、同じバケットの `output/reference-domains.json` と、`gcloud storage` で世代の条件付きで合わせる（失敗しても止めない）。合わせるのは、`pipeline.py` の仕上げのときと、ローカルの画面（`web.py`）が開いている間に、最後に合わせてから一定時間（既定 6 時間。環境変数 `DOPAGAKI_SYNC_HOURS` で変える）たったとき（1 時間ごとに確かめる。リモートの集計を拾う）。ローカルの画面は、Cloud Run の設定（`DOPAGAKI_GCP_PROJECT` など）がある PC で `DOPAGAKI_SYNC_BUCKET` が無いと、起動しない（設定し忘れを防ぐため。ローカルだけで使う場合と、クラウドのサービスは、設定なしで起動できる）。`output/` は公開しないので、この集計も公開されない。集める参考文献のドメインは指定しない（Issue #99 の推奨サイトは、探すときの優先候補）
- `eval_run.py`: 要約と重要箇所の質を、固定した評価ケースで確かめる（[eval.md](eval.md)。ケースは `eval/`。コードの採点は `core/grading.py`）。Issue には何も書かない
- `pipeline.py`: `build_issue.py` → `check_links.py` →（`reference_domains.py` の集計）→ `post_summaries.py --sync` → `post_references.py --refs-dir --sync`（全章の参考文献を、重複を除いて、最後に1つのコメントで）を続けて行う
- `records_table.py`: 実績の表（`docs/records.md`）を、`output/` の JSON（`highlights/`・`references/`・`reading.json`・`notes.json`）から作り直す。`pipeline.py` が最後に呼ぶ。`--check` で、今の表と同じかだけ確かめる
- `ui_tour.py`: 画面を Playwright で一通り操作し、各画面のスクリーンショットを `app-captures/ui-tour.pdf` にまとめる（GitHub・Claude にはつながない。画面を変えたら、これで見た目を確かめる）
- `core/usage.py`: Claude が1回動き終わるたびに、使用量（トークン・所要時間・費用の換算額・実行場所）を `output/pdf/<本>/usage.json` に追記し、1行の JSON でも出す（Cloud Logging 用）。ローカルでもクラウドでも同じ。画面のカードに合計が出る
- `core/run_state.py` / `ui/cloudrun.py`: リモート（Cloud Run）用。動いている Claude の状態・起動回数・同時実行の印をファイルで持つ部品と、画面から Job を起動・確認・中断する API 呼び出し。ローカルでは使わない（環境変数 `DOPAGAKI_REMOTE` などで切り替わる）
- `monitor.py --once`: 見張りを1回だけ動かす（Cloud Run の Job）。回答が揃っていなければ待たずに終わる
- `lock_probe.py`: Issue #40 の試験（使い捨て）。GCS マウント上の `O_EXCL` と `TickLock` が、同時に取りに来た2つの Job のうち1つだけを成功させるかを、実際の Cloud Run で数える（手元の PC から gcloud で動かす）
- `diagnose_flaky.py`: 落ちたテストを、コードを変えずに繰り返して、決定的な失敗・非決定的・flaky・未解決に切り分ける（開発用。使い方は [CONTRIBUTING.md](../CONTRIBUTING.md)）
- `architecture_pdf.py`: `docs/architecture-gcp.html` を PDF にする（構成図）
- `Dockerfile` / `infra/`: リモート版のコンテナと、Terraform（Cloud Run・IAP・GCS・Secret など）。手順は `infra/README.md` と `gcp-setup` スキル

- `accounting/`（`app/` とは別。ツール本体とは関係がない）: 法人税の申告まわり（総勘定元帳・残高試算表・財務諸表・別表四・五(一)・五(二)・勘定科目内訳明細書）の、架空の記載例を PDF にするスクリプト（出力は `accounting/記載例/`。Git に入れるのは、その説明の README と、自作の記載例・別表四の関係図の PDF）。スクリプトは `accounting/scripts/`（`model.py` が数字を1か所で決め、`build_set.py` が組み立てる）。使い方と根拠の資料は `accounting/README.md`。公開リポジトリには送らない

`mark_pdf.py` を単体で動かす「Issueのコメントから付ける」使い方は、`build_issue.py` の流れには含まれない。

## スキル一覧

Claude Code のスキル（`.claude/skills/<名前>/SKILL.md`）。どれもファイルとして直接コミットしてあり、`npx skills` では入れていない（そのため、ロックファイルは無い）。スキルを足したら、この表にも足す。出典の詳しい記録は、`SKILL.md` に書かず（使うたびに読み込まれるため）、同じフォルダの `SOURCES.md` に置く。

| スキル | 何のためか・いつ使うか | 出典 | 有無比較した日 |
|---|---|---|---|
| `import-issue` | PDF（雑誌・書籍。Web ページなどから作ったものも）を取り込んで仕上げる入口。手順は workflow.md を指し、AI が気をつけることだけを書く。「作業開始」「新しい号を取り込む」と頼まれたとき | このリポジトリで作成 | — |
| `gcp-setup` | リモート版（Cloud Run・IAP・Terraform・GCS・Secret Manager）を作る・更新する・片づける。Google Cloud に触る前に読む | このリポジトリで作成 | — |
| `fixing-accessibility` | 画面のアクセシビリティ（名前・キーボード・フォーカス・フォーム・コントラスト）。画面を作る・変えるときに読む | 出典不明（外から持ち込んだ英語の汎用スキル）。日本語で参照する基準は [freee アクセシビリティー・ガイドライン](https://a11y-guidelines.freee.co.jp/) | — |
| `frontend-checklist` | アクセシビリティ以外の画面の品質（HTML・CSS・JS・セキュリティ・性能）。画面や応答ヘッダを作る・変えるときに読む | [Front-End-Checklist](https://github.com/thedaviddias/Front-End-Checklist) から選んで日本語にした | — |
| `crap-design-principles` | 見た目の設計（コントラスト・反復・整列・近接）。画面の見た目を作る・変えるときに読む | 同じフォルダの `SOURCES.md` | — |
| `ui-states` | データを取って表示する画面の5つの状態（理想・空・エラー・一部・読み込み）。一覧・カード・パネル・フォームを作る・変えるときに読む。その状態で要らない情報を出さない基準も含む | Scott Hurff「How to fix a bad user interface」（UI Stack） | — |
| `mutation-testing` | テストの期待値が実際にコードを守っているかを、コードをわざと壊して確かめる（どの言語・リポジトリでも使える汎用の手順）。重要な部分に絞った回し方、生き残りの仕分け、テストを足す決まり、結果を見せる図の雛形つき。「テストは十分か」と言われたとき、安全装置や入力の解釈のテストを足すときに読む。このリポジトリの結果は [mutation-baseline.md](mutation-baseline.md) | ミューテーションテスト（mutmut など）。作成は Claude | — |
| `blast-radius` | 変更が差分の外で何を壊しうるかを調べ、安全だと言える根拠を実コードで確かめる（どの言語・リポジトリでも使える汎用の手順）。複数の画面・プロセス・環境が同じデータや状態を読む変更、保存の形や外部ライブラリの使い方を変える変更で、コミットの前に読む | [pstack](https://github.com/backnotprop/pstack)（MIT）を日本語にして短くした。詳しくは同じフォルダの `SOURCES.md` | 2026-12-28 |
| `ai-code-review` | 壊れやすい観点（エラー表示とテスト・非同期と中断・数値の集計・最適化・DB）の一覧。実装の前に触る範囲（フロントエンド・API）の項目を読み、レビューでも使う。差分の外に及びそうなら `blast-radius` につなぐ | 別プロジェクトのレビュー観点。詳しくは同じフォルダの `SOURCES.md` | — |
| `usability-heuristics` | 画面の操作・文言・流れの使いやすさ（ニールセンの10原則: 状態の可視性・現実との一致・操作の自由度・一貫性・エラー防止・認識重視・柔軟性・最小限・エラーの回復・ヘルプ）。操作・ボタン・メッセージ・流れを作る・変える・見直すときに読む | Jakob Nielsen「10 Usability Heuristics for User Interface Design」（NN/g）、Lollypop・UXPIN の日本語解説 | — |
| `mp4-video` | MP4 の動画（デモ・画面操作の紹介、資料どうしのつながりの解説）を作る・直すときの基準と描画スクリプト。スマホでも読める大きさ、拡大を標準にする。資料の関係は、抜粋を並べて枠と線でつなぐ「対応図」（`scripts/board.py`）で見せる。「動画を作って」「デモ動画」と頼まれたとき | このリポジトリで作成 | — |
| `material-video` | 資料を土台に理解を広げる解説動画（横・音声なし・吹き出し）の台本の型・ペースの決まり・確かめ方。詳細を確認するページの動画を作る・直すときに読む。アプリの紹介動画は `mp4-video` | このリポジトリで作成 | — |
| `grill-with-docs` | 計画や設計を、質問攻めで共通理解になるまで詰め、用語集（`GLOSSARY.md`）と重要な決定（`docs/adr/`）を書き残す。`/grill-with-docs` と打ったときだけ動く（自動では使わない）。中身は `grilling` と `domain-modeling` を呼ぶだけ | [mattpocock/skills](https://github.com/mattpocock/skills)（原文の英語のまま） | — |
| `grilling` | `grill-with-docs` が呼ぶ、質問の進め方（設計の木を、回ごとに推奨つきで聞く） | 同上（`skills/productivity/grilling`） | — |
| `domain-modeling` | `grill-with-docs` が呼ぶ、用語集と ADR の書き方（`GLOSSARY-FORMAT.md`・`ADR-FORMAT.md` つき） | 同上（`skills/engineering/domain-modeling`） | — |

### 棚卸し（モデルが変わったとき）

1. `uv run pytest tests/test_skills.py`（この表との食い違い、参照先の消失、長さ、個人用の同名スキル）
2. Claude Code で `/doctor prompt-audit`（古い指示・矛盾）と `/skill-doctor`（使われていないスキル）を打つ（どちらも人が打つ）
3. 自作の汎用スキルと画面のスキルは、有り・無しを比べる（[eval/skills/](../eval/skills/README.md)）。比べた日を上の表に書く
4. 消すときは、先に `skillOverrides` で止めて様子を見る

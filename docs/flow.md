# 全体の流れ

雑誌・書籍の PDF、Web ページ、YouTube の動画、テキストを渡すと、読みたい記事（書籍は章）だけを選んで、重要箇所に3色のマーカーを付けた PDF か、章ごとの要約と確認済みの参考文献をまとめたサマリー Issue（または両方）を作る。できあがったものは、画面の「よむ」で読み、質問・過去の資料とのつながり・続き・まとめで広げる。手順の細部は [workflow.md](workflow.md)、人に見せる図は [architecture-local.html](architecture-local.html)（全体像・使う順番・読んだあとにできること）。

人の作業は「資料を渡す」と「質問にチェックで答える」の2つ。残りはスクリプトと AI（Claude）が進める。

## 1. 作業の流れ（誰が何をするか）

```mermaid
flowchart TD
    subgraph H1["人（画面の「わたす」）"]
        A1["PDF（複数可。解説記事の URL を3つまで添えられる）"]
        A2["Web ページの URL（3つまで。1つにまとめられる。<br/>URL を書いたファイルなら15本まで）"]
        A3["YouTube の動画（字幕。2時間まで。ローカル版だけ）"]
        A4["テキスト（貼り付け・.txt・.md）"]
        A5["続き（親の資料あり）・まとめる（つなぎ先のサマリー Issue あり）<br/>のときは、画面の上に案内が出る"]
    end

    subgraph S0["変換（start.py の最初）"]
        CV["web_to_pdf.py / video_to_pdf.py / ingest/text_to_pdf.py<br/>Chromium で PDF にして inbox/ に置く"]
    end

    subgraph S1["取り込み（start.py が Claude を起動。ローカルは同時に2つまで、ほかは順番待ち）"]
        B["output/&lt;種類&gt;/&lt;名前&gt;/ に移す"]
        C["分割案を作る<br/>plan_issue.py（figure_index.py）→ articles.json"]
        D["対象の本文を読み、読み方の推奨を決める（Claude）"]
        E["質問の Issue を1つ作る<br/>ask_issue.py"]
    end

    subgraph H2["人（画面の「こたえる」か、GitHub。スマホでも可）"]
        F["チェックで答える<br/>・分け方と対象（★は初期チェック済み）・分け方を変えたい<br/>・目的 / 重点 / 仕上がり / 要約の長さ / 使う色（推奨は初期チェック済み）<br/>・補足（音声入力も）・サマリー Issue のタイトル<br/>・確定（=「作業開始OK」）"]
        F2["Claude からの質問に返事する"]
    end

    subgraph S2["回答の反映（watch.py → read_answers.py）"]
        G{"回答が揃った？"}
        H["articles.json（split.approved・target）<br/>と reading.json に写す"]
    end

    subgraph S3["仕上げ（Claude → pipeline.py）"]
        I["重要箇所を選ぶ highlights/&lt;ID&gt;.json<br/>要約 summaries/&lt;ID&gt;.json<br/>参考文献の候補 references/&lt;ID&gt;.json"]
        K["build_issue.py<br/>切り出し + マーカー（仕上がりが PDF・両方のとき）"]
        L["check_links.py<br/>リンクを実際に取得して確認"]
        DG["digest.py<br/>サマリー Issue を作る（仕上がりがサマリー・両方のとき）"]
        M["post_summaries.py / post_references.py<br/>要約と、確認できた参考文献だけをコメント"]
        R["records_table.py<br/>実績の表を作り直す"]
        O["質問の Issue を閉じる"]
    end

    subgraph H3["人（画面の「よむ」）"]
        Y["読む・持ち帰る・Issue を閉じる"]
        Z["さらに理解する（質問・過去の資料・動画）<br/>続きを足す・まとめる"]
    end

    A1 & A4 --> B
    A2 & A3 & A4 --> CV --> B
    A5 -.-> B
    B --> C --> D --> E --> F --> G
    F -. "補足があいまい" .-> F2 --> G
    G -- "まだ" --> G
    G -- "「分け方を変えたい」" --> C
    G -- "揃った" --> H --> I --> K --> L --> DG --> M --> R --> O --> Y --> Z
    Z -. "続き・まとめる" .-> A5
```

- 動画・テキストの仕上がりは「サマリーIssueのみ」だけ（質問もこの選択肢だけを出す）
- 途中で「中断」「再開」「取りやめる」「回答を直す」ができる。状態が変わると、開いている画面がすぐ更新される（`core/live.py`）。答える番・質問・完了は、通知で知らせる

## 2. データの流れ（何が正で、何が作り直せるか）

`output/<種類>/<名前>/`（種類は `pdf`・`url`・`video`・`text`）の中の JSON が正。PDF は JSON から作り直せる生成物。GitHub の Issue は、質問・回答・要約・参考文献・やり取りの置き場所。

```mermaid
flowchart LR
    SRC["元の PDF<br/>（書き換えない）"]
    SOURCE["source.json<br/>出どころ（URL・動画・テキスト）"]
    PARENT["parent.json / link.json<br/>続きの元・まとめるつなぎ先"]
    ART["articles.json<br/>記事の一覧・target・split.approved"]
    READ["reading.json<br/>目的・重点・仕上がり・要約・色"]
    HL["highlights/&lt;ID&gt;.json<br/>重要箇所の引用"]
    SUM["summaries/&lt;ID&gt;.json<br/>日本語の要約"]
    REF["references/&lt;ID&gt;.json<br/>参考リンク + 確認結果"]
    MARK["分割/・マーカー付き/&lt;名前&gt;.pdf"]
    QI["質問の Issue<br/>分け方・読み方の回答"]
    DI["サマリー Issue<br/>要約・参考文献・残した答え"]
    DJ["digest.json / title.json<br/>サマリー Issue の番号・題"]
    LOCAL["output/pins.json・visits.json<br/>ピン止め・開いた回数（アプリの中だけ）"]

    SRC -- "plan_issue.py" --> ART
    ART -- "ask_issue.py" --> QI
    QI -- "read_answers.py" --> ART
    QI -- "read_answers.py" --> READ
    READ -. "選び方の前提" .-> HL
    READ -. "長さ" .-> SUM
    ART & SRC -- "split_pdf.py" --> MARK
    HL -- "apply_highlights.py" --> MARK
    REF -- "check_links.py" --> REF
    SOURCE & PARENT -- "digest.py" --> DI
    DI --> DJ
    SUM -- "post_summaries.py" --> DI
    REF -- "post_references.py" --> DI
    PARENT -. "continuation.py（サブ Issue）" .-> DI
```

## 3. スクリプトのつながり（`app/`）

実線は `import`（コードから呼ぶ）、点線は別のプロセスとして起動する関係。`mark_pdf.py`（PDF を開く・注釈つきコピーを書く共通部品）が土台。

```mermaid
flowchart TD
    BAT["dev.sh / dev.bat"] -.-> WEB["web.py<br/>ブラウザの画面"]
    WEB --> PAGES["ui/web_pages.py<br/>わたす・こたえる・よむ・設定"]
    WEB --> IO["core/issue_io.py<br/>回答フォーム・やりとり"]
    WEB --> VOICE["ui/voice_answers.py<br/>声でまとめて答える"]
    WEB --> CHAT["ui/chat.py・chat_page.py<br/>質問して確かめる（ui/page_fetch.py）"]
    WEB --> REL["ui/related.py・related_page.py<br/>過去の資料とつなげる・言葉で探す（ui/sessions.py）"]
    WEB --> EXP["ui/explainer.py・explainer_render.py<br/>動画で広げる"]
    WEB --> MEMO["ui/memo.py・memo_page.py<br/>メモ"]
    WEB --> PINS["pins.py・visits.py<br/>ピン止め・開いた回数"]
    WEB --> CONT["continuation.py<br/>続き（サブ Issue）"]
    WEB --> START["start.py<br/>取り込みを始める"]
    START --> CONV["web_to_pdf.py・video_to_pdf.py<br/>ingest/text_to_pdf.py"]
    START -. "claude -p" .-> PLANAI["Claude<br/>分割案・本文の把握・質問の Issue"]
    PLANAI -. "実行" .-> PLAN["plan_issue.py<br/>分割案（figure_index.py）"]
    PLANAI -. "実行" .-> ASK["ask_issue.py<br/>質問の Issue"]
    START -. "別ウィンドウ" .-> WATCH["watch.py<br/>回答待ちの見張り"]
    WATCH --> READ["read_answers.py<br/>回答を写す"]
    WATCH -. "claude -p" .-> SELECT["Claude<br/>重要箇所・要約・参考文献の候補"]
    SELECT -. "実行" .-> PIPE["pipeline.py"]

    PIPE --> BUILD["build_issue.py"]
    PIPE --> CHECK["check_links.py"]
    PIPE --> DIG["digest.py<br/>サマリー Issue"]
    PIPE --> POSTS["post_summaries.py"]
    PIPE --> POST["post_references.py"]
    PIPE --> DOM["reference_domains.py"]
    PIPE --> REC["records_table.py"]

    BUILD --> SPLIT["split_pdf.py"]
    BUILD --> APPLY["apply_highlights.py<br/>色とラベルの唯一の定義"]

    PLAN --> MARK["mark_pdf.py<br/>共通部品"]
    SPLIT --> MARK
    APPLY --> MARK
    BUILD --> MARK

    GHA["GitHub Actions（memo.yml）"] -.-> TRIAGE["memo_triage.py<br/>メモの URL を下見して返信"]
```

リモート版（Cloud Run）では、`watch.py` の代わりに `monitor.py --once` が Job として動く（`core/run_state.py`・`ui/cloudrun.py`）。YouTube の取り込み・動画で広げる・画像を添えた質問・Claude Code の会話の検索は、ローカル版だけ。

## 色の意味

| 色 | 意味 | ラベル |
|---|---|---|
| 青 | 用語・根拠 | `definition` 用語（単語だけを引く） |
| 緑 | 方針・実践 | `principle` 原則・主張 / `practice` 実践 |
| 赤 | 注意・限界 | `warning` 注意・限界 |

定義は `app/apply_highlights.py` の `GROUPS` / `CATEGORIES`。読み方で「2色」を選ぶと、使わない色の組は付けない。

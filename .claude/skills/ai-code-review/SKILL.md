---
name: ai-code-review
description: アプリケーションコード（特に AI が書いたもの）が壊れやすい観点の一覧。実装する前に、これから触る範囲（フロントエンド・API）の項目を読み、実装のあとのレビューでも同じ項目で確かめる。観点は、エラー表示と画面の状態・テストと E2E、非同期の処理・中断・後片づけ、金額や数値の集計と丸め、高速化・最適化、DB のセッション・トランザクション・接続プール。画面の JS・API・サーバーの処理を足す・直すとき、「レビューして」「見直して」と言われたとき、例外処理・非同期・中断・再試行・キャッシュ・集計・丸め・DB 接続に触る変更をコミットやマージする前に使う。
---

# ai-code-review

AI が書いたコードは、正常な流れは動き、**失敗・中断・順番の入れ替わり・後片づけ**で壊れやすい。その観点を、**実装の前**と**レビュー**の両方で使う。

**使わない場面**: 文言・コメント・書式だけの変更、文書だけの変更。

## 読むもの

当てはまる行のファイル**だけ**を読む。

| 触るもの | 読むファイル |
|---|---|
| **フロントエンド**（画面の表示・操作・JS、画面のテスト） | [references/error-state.md](references/error-state.md)、[references/async-lifecycle.md](references/async-lifecycle.md) |
| **API・サーバーの処理** | [references/async-lifecycle.md](references/async-lifecycle.md)、[references/error-state.md](references/error-state.md) の「失敗の経路」にあたる項目 |
| DB のセッション、トランザクション、接続プール | [references/database.md](references/database.md) |
| 金額・数値の比較、合算、補完、丸め | [references/numeric-data.md](references/numeric-data.md) |
| 高速化、キャッシュ、呼び出しや読み込みの省略 | [references/optimization.md](references/optimization.md) |

画面の作り方の基準は `frontend-checklist`・`ui-states`、テストの期待値は `mutation-testing` が受け持つ。

## 実装の前

1. 触るものの行のファイルを読む
2. 今回の変更に当てはまる項目を選び、どう満たすかを決めてから書く。失敗・中断の場合は、テストを先に書く

## レビュー

1. 差分に当てはまる行のファイルを読み、項目を1つずつ照らす。当てはまらない項目は飛ばす。項目の数だけ指摘を作らない
2. 怪しい項目は、そこに至る入力や順番を示し、テストや小さなスクリプトで再現する
3. **差分の外に影響が及びそう**なら（同じ状態やデータを読む別の画面・プロセス、保存の形、ライブラリの使い方）、`blast-radius` スキルの手順で調べる
4. 返す: 見た観点、指摘（`file:line`・壊れ方・再現の有無）、問題なしと確かめた点。重さは、リポジトリのレビュー指示（`REVIEW.md` など）があれば、それに従う

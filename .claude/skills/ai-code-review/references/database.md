# DB のセッション・トランザクション・接続プール

固有の名前（変数・関数・画面の部品）は、観点を作った元のプロジェクトの例。対象のコードの、同じ役割のものに読み替える。ライブラリの動きは、使っている版の文書や実装で確かめる。

## 1. セッション所有権・キャンセル伝播・隔離（`interrupted` / `quarantined`）

- セッション単位の所有権分離
- キャンセル時の SAVEPOINT ロールバック抑止と元 `CancelledError` 保持
- 全出口での `quarantined` ガード統一（`session._local_cleanup` 完了待ち）
- 紐付け失敗時のリーク防止（`try` 内実行）
- リクエストセッション経路（`get_session()`）の操作保護

## 2. 公開入口・継承メソッドの契約（初回読取リトライ・書込ガード）

- 内部接続確保でリトライ枠を消費しない（`operation_started=True` にしない）
- 全入口（継承 `run_sync()`・`get_one()` 含む）でのガード統一と `read_only` DML 拒否
- 初回安全読取リトライの範囲（`Select` / `CompoundSelect`、`scalar` / `get` / `stream`、書込後・ロック指定・2 文目以降は不可）
- `invalidate()` 中のキャンセル保護（接続破棄と permit 返却順序）

## 3. 常時 `AUTOCOMMIT` 設計・依存分離・テスト整合

- 動的切替禁止・専用エンジン分離（`read_only` / `audit`）
- `skip_autocommit_rollback=True` の `read_only` 限定適用と接続返却
- トランザクション必須 GET の宣言的指定（`Depends(get_transactional_session)`）
- 明示 `commit()` 廃止時のテスト側 session factory 追随

## 4. 接続プール予算・枯渇防止・重複計算の削減

- 同一プールでのネスト取得禁止（並列 503・デッドロック防止）
- `DEPLOYMENT_CONNECTION_BUDGETS` 変更時の周辺テスト・資料同期
- 高頻度経路（`execute` / `scalar` / `stream`）での重複走査排除
- 早期解放時の論理終了コメント（DB 往復が増えない理由・設定条件の明記）

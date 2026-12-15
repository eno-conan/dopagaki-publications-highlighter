# ミューテーションテストの記録

回し方・読み方は、スキル `mutation-testing`（`.claude/skills/mutation-testing/`）。ここは、**このリポジトリで取った結果**を残す（あとで比べるため）。

設定は `app/pyproject.toml` の `[tool.mutmut]`。実行は `app/` で `uv run --with mutmut mutmut run`（Python 固有の注意は、スキルの `references/python-mutmut.md`）。

## 対象

重要な4本だけ: `split_pdf.py`（PDF の切り出し）・`mark_pdf.py`（マーカー）・`check_links.py`（リンク確認）・`core/repo_guard.py`（公開リポジトリに書かないガード）。

## 2026-12-13（最初の基準）

| 対象 | 検出 | 生き残り | テスト無し | 検出率（テストがあるもの） |
|---|---|---|---|---|
| `split_pdf.py` | 147 | 89 | 120 | 62% |
| `mark_pdf.py` | 418 | 214 | 28 | 66% |
| `check_links.py` | 135 | 61 | 196 | 69% |
| `core/repo_guard.py` | 58 | 28 | 10 | 67% |

生き残りの多くは、`argparse` のヘルプやエラー文の変更。本物の穴として見つけて、テストを足したもの:

- `split_pdf.extract_ranges`: 1ページだけ・最終ページまでの範囲の境界（`test_split_pdf.py`）
- `repo_guard.require_private`: リポジトリを引数で渡す分岐、環境変数の許可で公開状態を調べないこと（`test_repo_guard.py`）
- `check_links.classify`: 判定の境界（300・407/408・503/504・応答なし）と、どの status でも http・final_url・理由を残すこと（`test_check_links.py`）

残した生き残り（守る価値が薄い）: PDF 保存時の最適化の引数（`garbage`・`deflate`）、しおりの持ち方（`get_toc(simple=…)`）、`classify` のエラー文の言い回し1件。

## これから

- `mark_pdf.process_entry`（生き残り31）・`mark_pdf.parse_comment`・`check_links.check_all` など、まだ見ていない生き残りがある。
- `repo_guard` の、「例外が出ないことだけを確かめる」テスト（`test_private_and_unknown_are_allowed` など）は、呼び出しの記録を足して強めた。

# Python と mutmut（3.x）で回す

mutmut 3.10.0 で確かめた（版が違えば、設定名などを確かめる）。開発用の依存に入れず、都度入れる。

```
uv run --with mutmut mutmut run                      # 設定の対象を全部
uv run --with mutmut mutmut results                  # 生き残り（--all true で全件）
uv run --with mutmut mutmut show <名前>              # 1件の差分
uv run --with mutmut mutmut run "モジュール.x_関数*"  # 1つの関数だけ（修正後の確認に）
```

（pip なら `pip install mutmut` のあと、`mutmut run` など）

## 設定（`pyproject.toml` の `[tool.mutmut]`）

```toml
[tool.mutmut]
source_paths = ["parser.py", "core/guard.py"]        # 壊す対象（重要な部分だけ）
pytest_add_cli_args_test_selection = ["tests/test_parser.py", "tests/test_guard.py"]  # それを守るテスト
also_copy = ["core", "tests", "helper.py"]                    # 複製先にも必要なもの
```

- 古い名前の `paths_to_mutate`・`tests_dir` は非推奨（警告が出る）。`source_paths`・`pytest_add_cli_args_test_selection` を使う。
- 設定が無いと、`Could not figure out where the code to mutate is` で止まる。

## 詰まりやすい点

| 症状 | 原因と直し方 |
|---|---|
| `ModuleNotFoundError`（統計の段階から止まる） | 複製先（`mutants/`）には、`source_paths` と `also_copy` に書いたものしか入らない。**平らな構成（モジュールが同じ階層に並ぶ）では、対象が import する自作モジュールを、全部 `also_copy` に入れる**。新しいモジュールを足したら、ここにも足す |
| 選んだテストが、複製先で落ちる | テストが `Path(__file__).parents[N]` でリポジトリの位置を決めていると、複製先で位置がずれる。そのテストは選ばない（または位置の決め方を直す） |
| 結果が古い | 差分のあるファイルだけ作り直される。全部やり直すには、`mutants/` を消す |
| `no tests` が多い | 選んだテストが、その関数を動かしていない。対象を守るテストが足りないか、選び漏れ |
| 生き残りの大半が文言・`help=` | `argparse` のヘルプ、エラー文の変更。本物の穴だけ拾う（SKILL.md の仕分け） |

## 後片づけ

- `mutants/`（複製と結果、数MB）は、`.gitignore` に足す。終わったら `rm -r mutants`。
- テストが作る一時ファイル（出力フォルダなど）が、作業ディレクトリに残っていないか確かめる。

## 目安

- 4つのモジュール（計約840行、約1500件）が約1分（並列）。対象を絞れば、1つの関数は数秒。

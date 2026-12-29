# 出典

- 考え方: ミューテーションテスト（コードに小さな欠陥を入れ、テストが検出するかを見る手法）。「期待結果のソース」としてのテストオラクルの質を確かめる手段として使う。きっかけは、テストオラクルを扱った記事（https://www.kzsuzuki.com/entry/2021/04/12/083000 ）。
- 期待値の決め方（`references/test-oracle.md`）: 論文 *The Oracle Problem in Software Testing: A Survey*（Barr ほか、IEEE TSE 2015）の考え方を、生成AIを使った開発に当てはめた指針。
- ツール: [mutmut](https://github.com/boxed/mutmut)（3.10.0 で確かめた）。ほかの言語のツールは、名前だけを挙げた（使う前に、最新の使い方を確かめる）。
- 手順・仕分け・図の決まりは、実際にリポジトリで回して得た（Claude が作成）。

# blast-radius の出典

出典の記録。スキルを使うときに読む必要はない。

- 原本: [backnotprop/pstack](https://github.com/backnotprop/pstack) の `skills/blast-radius/SKILL.md`（コミット `8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7`）。元は Cursor 公式 [cursor/plugins](https://github.com/cursor/plugins) の pstack
- ライセンス: MIT（全文は下）

## 変えた点

- 英語の原文を、日本語に訳して整理した（考え方・確かさの5段階・手順・返す形は原本のもの）
- 自動でも使えるように、`disable-model-invocation` を外し、使う場面を `description` に書いた
- 複数のモデルに聞く手順（`arena`）と、ほかのスキル（`how`・`why`・`unslop`）への参照を外した
- 「検索が止まる先」を表にし、特定のフレームワークの例を外した
- 原本に無い補い: 使わない場面、保存済みの古いデータ、環境ごとの経路のたどり方、別の環境の失敗を起こすテストとその限界、同じ前提に頼るほかの場所、環境や設定だけの変更の見方、本番のデータで証明しないこと
- 差分の中を見る `ai-code-review` スキルとの使い分けを足した

## ライセンスの全文

```text
MIT License

Copyright (c) 2026 Lauren Tan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

```

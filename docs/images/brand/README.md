# 構成図に使っているアイコン

`docs/architecture-gcp.html`（構成図）で使う、各サービスの公式アイコン。**ファイルは、配布元のものを、そのまま（色・形・大きさを変えずに）置いている。**
HTML には色を書かず、`<image>` で、このフォルダのファイルを読むだけにしている（構成図の「色は design/tokens.json の値だけ」のテストの対象外）。

| フォルダ | 中身 | 配布元 |
|---|---|---|
| `google-cloud/` | Cloud Run・Cloud Storage（2025年の新しいアイコン、`core-products-icons.zip`）、Identity-Aware Proxy・Secret Manager・Artifact Registry・Cloud Logging（旧アイコン、`google-cloud-legacy-icons.zip`） | [Google Cloud のアイコンライブラリ](https://cloud.google.com/icons) |
| `github/` | Invertocat（黒） | [GitHub のブランドの公式ページ](https://brand.github.com/foundations/logo)（`GitHub_Logos.zip`） |

- Google Cloud の Secret Manager・IAP・Artifact Registry・Logging は、新しい版がまだ配布されていないため、旧アイコンを使っている（新しい版が出たら差し替える）
- **Claude（Anthropic）のロゴは使っていない。** Anthropic の[商標ガイドライン](https://www.anthropic.com/legal/trademark-guidelines)は、事前に承認された用途以外でのロゴの使用を認めておらず、公開されている配布ファイルも見つからなかった。許可を得られたら、ここに足す
- GitHub のロゴは、GitHub と連携していることを示す用途で、控えめに使う。色・形・大きさを変えない。GitHub が作った・推奨している、と受け取られる使い方をしない（[ガイドライン](https://brand.github.com/foundations/logo)）

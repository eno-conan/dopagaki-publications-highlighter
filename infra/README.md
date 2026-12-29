# infra（Cloud Run 版のインフラ）

Issue #33 のリモート版（Cloud Run ＋ IAP ＋ Google Drive）のインフラを Terraform で作る。
いまは「プロジェクトを作り、tfstate の置き場を用意する」ところまで。本体（Cloud Run・IAP など）は、このあと `infra/` に足す。

## 方針（決めたこと）

- **1人1デプロイ。** 複数人で1つのサービスを共有する作りにはしない。使いたい人が、自分の GCP プロジェクトにデプロイする。データ・API キー・Issue を書くリポジトリ・Drive が、人ごとに完全に分かれ、他人の著作物を預からない
- **料金は、デプロイした人の請求先にかかる。** GCP も、Claude API（自分の `ANTHROPIC_API_KEY`）も同じ。使わない間は、ほぼ 0 円（Cloud Run はゼロスケール）
- そのため、`infra/` は、プロジェクトID・リージョン・許可するメール・書き込み先のリポジトリ（`GH_REPO`）を**変数**にして、同じコードを別のプロジェクトにも `apply` できるようにする
- リモート版では、`GH_REPO` が無いときは、公開リポジトリのガード（`repo_guard`）を通さずにエラーにする（ローカルの動きは変えない）
- コンテナからは、コミット・プッシュをしない。Claude への指示から、その手順（実績の表の作り直しを含む）を外す
- 見張り（Job）は、待たない。確認して、揃っていなければ何もせず終わる。実行時間の上限は 30 分
- 設計の詳細は [jobs-design.md](jobs-design.md)

## 1. プロジェクトを作る（手元のPCで、1回だけ）

[gcloud CLI](https://cloud.google.com/sdk/docs/install) と [Terraform](https://developer.hashicorp.com/terraform/install)（1.6 以上）を入れておく。
プロジェクトIDは世界で一意。`dopagaki-` に数字などを足して決める（例: `dopagaki-highlighter-2611`）。

```bash
gcloud auth login
```

```bash
gcloud projects create <プロジェクトID> --name="dopagaki"
```

```bash
gcloud billing accounts list
```

```bash
gcloud billing projects link <プロジェクトID> --billing-account=<請求先アカウントID>
```

```bash
gcloud auth application-default login
```

```bash
gcloud auth application-default set-quota-project <プロジェクトID>
```

`gcloud` の既定のプロジェクトも、合わせておく（別の、特に削除済みのプロジェクトのままだと、一部のコマンドが `Project … has been deleted` で失敗する）。

```bash
gcloud config set project <プロジェクトID>
```

## 2. 予算アラートを付ける（推奨）

ゼロスケールでも、設定ミスや Claude API の使いすぎに気づけるように、月の予算を決めて通知させる。

```bash
gcloud billing budgets create --billing-account=<請求先アカウントID> --display-name="dopagaki" --budget-amount=1000JPY --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0 --filter-projects=projects/<プロジェクトID>
```

（金額は GCP の分だけ。Claude API の料金は Anthropic 側の上限設定で抑える）

## 3. tfstate の置き場を作る（bootstrap）

```bash
cd infra/bootstrap
```

```bash
terraform init
```

```bash
terraform apply -var="project_id=<プロジェクトID>"
```

出力の `tfstate_bucket`（`<プロジェクトID>-tfstate`）を、本体の backend に使う。あわせて、本体で使う API（Cloud Run・IAP・Secret Manager・Scheduler・Artifact Registry・Drive など）も有効になる。

- `infra/bootstrap/terraform.tfstate` は手元にだけ残す（`.gitignore` 済み）。秘密は含まないが、無くすと bootstrap を Terraform で管理し直せなくなるので、消さない
- 秘密の値（Claude API キー、GitHub のトークン、Drive のリフレッシュトークン）は Terraform に書かない。tfstate に平文で残るため。本体では Secret の入れ物だけ作り、値は `gcloud secrets versions add` で入れる

## 4. あとで手で作るもの（Terraform では作れない）

- Drive 用の OAuth 同意画面と OAuth クライアント（デスクトップアプリ）。同意画面は「本番」に公開する（「テスト中」のままだと、リフレッシュトークンが7日で切れる）

## 5. 本体を作る（infra/）

Cloud Run のサービス（画面）、Job（作業・取り込み）、IAP、作業フォルダ用のバケット、Secret の入れ物などが作られる。

```bash
cd infra
```

```bash
cp terraform.tfvars.example terraform.tfvars
```

`terraform.tfvars` を直す（`project_id`、`allowed_emails`＝画面にログインしてよいメールアドレス、`gh_repo`＝質問の Issue を書く private リポジトリ）。

```bash
terraform init -backend-config="bucket=<プロジェクトID>-tfstate"
```

```bash
terraform plan
```

- **`gcloud auth application-default login` の課金先（quota project）が、別のプロジェクトのままだと、`init` が「プロジェクトが見つからない」で失敗する。** `gcloud auth application-default set-quota-project <プロジェクトID>` で直すか、他の用途に影響させたくなければ、コマンドの前に環境変数 `GOOGLE_CLOUD_QUOTA_PROJECT=<プロジェクトID>` を付ける
- Cloud Run の `iap_enabled` と、GCS のマウントオプション（`only-dir`）は、`google-beta` プロバイダにだけある。そのため、画面と Job は `google-beta` で作る
- 最初の `apply` は、仮のイメージ（`image` の既定値）で作る。本物のイメージは、CI（GitHub Actions）が build して入れ替える（下の「CI からのデプロイ」。Terraform は、イメージの変更を無視する）
- **Secret の値は、`apply` のあとで入れる**（Terraform には書かない）。入れ物には、仮の版（`REPLACE_ME`）が入っている

```bash
claude setup-token
```

```bash
gcloud secrets versions add claude-oauth-token --data-file=- --project=<プロジェクトID>
```

（`setup-token` で表示されたトークンを、標準入力に貼る。GitHub のトークンは `gh-token` に、同じ方法で入れる。権限は、対象リポジトリの Issues の読み書きだけにする）

### IAP を使うための、手でやる設定

組織に属さないプロジェクトで、自分のアカウントを許可するには、OAuth 同意画面と OAuth クライアントが要る（コンソールでしか作れない）。作ったあと、IAP の設定（コンソールの「Security > Identity-Aware Proxy」）でクライアントを指定する。詳しくは [jobs-design.md](jobs-design.md) と、Google の「Cloud Run で IAP を有効にする」を参照。

### CI からのデプロイ（GitHub Actions）

デプロイは、PC からは行わず、CI（`.github/workflows/deploy.yml`）が行う。`main` に入っても自動では動かない（費用を抑えるため、`push` の起動をコメントアウトしてある）。Actions の「Deploy」→「Run workflow」で始める。テスト → イメージの build・push → サービスと Job の入れ替え。

- Google Cloud へは、鍵を使わずに入る（Workload Identity Federation。`ci.tf`）。入れるのは、このリポジトリの `main` のワークフローだけ。専用のサービスアカウント（`dopagaki-deploy`）にできるのは、イメージの push と、サービス・Job のイメージの入れ替えだけ（インフラの変更や、Secret・バケットの読み書きはできない）
- `apply` のあと、出力 `ci_workload_identity_provider`・`ci_deploy_service_account` を、GitHub のリポジトリ変数に登録する（`GCP_PROJECT_ID`・`GCP_REGION` と合わせて4つ。手順は `.claude/skills/gcp-setup/SKILL.md` の「CI の設定」）
- CI の実行環境は、`ubuntu-26.04`（`ubuntu-latest` は古い版を指すので使わない）。コンテナの Node は 26（LTS）

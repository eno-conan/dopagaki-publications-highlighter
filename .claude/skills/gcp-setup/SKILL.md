---
name: gcp-setup
description: どぱがきのリモート版（Cloud Run・IAP・Terraform・GCS・Secret Manager）を、Google Cloud の新しいプロジェクトに作る・更新する・片づけるときの手順と、実際に詰まった点。「リモート版を作る」「Google Cloud にデプロイする」「infra を触る」「IAP が 502」「Job が失敗する」などで使う。
---

# gcp-setup

どぱがきを、Google Cloud の **自分のプロジェクト**に作る手順。構成は `docs/architecture-gcp.pdf`、Terraform は `infra/`、設計の経緯は `infra/jobs-design.md`。

**1人1デプロイ。** 複数人で1つのサービスを共有しない。使いたい人が、自分のプロジェクトに、同じ手順で作る。料金は、そのプロジェクトの請求先にかかる（Claude は、サブスクリプションの範囲）。

## 0. 守ること

- **秘密は、チャットに貼らない・Terraform に書かない・コミットしない。** 人が `read -rs` で入れる。OAuth クライアントの JSON は、パスだけを渡してもらい、AI が中身を出さずに登録して、一時ファイルを消す
- `infra/terraform.tfvars` は `.gitignore` 済み。`terraform.tfvars.example` に、実際のメールアドレスを書かない（コミットされる）
- **`terraform apply`・デプロイ・削除は、人の許可を得てから行う。** `plan` と `validate` は、いつでもよい
- GitHub の書き込み先は **private** のリポジトリだけ。コンテナには `.git` が無いので、`GH_REPO`（`owner/name`）を必ず渡す（無ければ、ツールが止まる）
- 人にしかできないこと: ブラウザでの Google ログイン、請求先の紐付け、OAuth 同意画面とクライアントの作成、トークンの発行と入力

## 1. 準備

`gcloud`、`terraform`（1.6 以上）、`docker`（Docker Desktop を起動しておく）、`gh`、`uv`。Claude のサブスクリプション。private の GitHub リポジトリ。

## 2. プロジェクト（人）

```bash
gcloud auth login
```

```bash
gcloud projects create <プロジェクトID> --name="dopagaki"
```

```bash
gcloud billing projects link <プロジェクトID> --billing-account=<請求先アカウントID>
```

```bash
gcloud auth application-default login
```

- **gcloud の既定のプロジェクトと、ADC の課金先（quota project）を、このプロジェクトに合わせる。** 別のプロジェクト（特に、削除済みのもの）のままだと、`terraform init` が「プロジェクトが見つからない（404）」で失敗したり、`gcloud` の一部のコマンドが `Project … has been deleted`（`USER_PROJECT_DENIED`）で失敗したりする。先に、いまの設定を確かめる:

```bash
gcloud config get project
```

```bash
gcloud auth application-default print-access-token >/dev/null && python -c "import json,os;print(json.load(open(os.path.join(os.environ['APPDATA'],'gcloud','application_default_credentials.json'))).get('quota_project_id'))"
```

（2つ目は Windows の場所。macOS・Linux は `~/.config/gcloud/application_default_credentials.json`。）このプロジェクトと違うときは、合わせる:

```bash
gcloud config set project <プロジェクトID>
```

```bash
gcloud auth application-default set-quota-project <プロジェクトID>
```

これは、この PC 全体の設定を書き換える。ほかのプロジェクトも使うなら、全体は変えずに、Terraform を動かすシェルだけ `export GOOGLE_CLOUD_QUOTA_PROJECT=<プロジェクトID>` を付けてもよい
- 予算アラートは `infra/README.md` の手順で付ける（通知だけで、自動では止まらない）

## 3. bootstrap（tfstate の置き場と API の有効化）

```bash
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com --project <プロジェクトID>
```

```bash
cd infra/bootstrap && terraform init && terraform apply -var="project_id=<プロジェクトID>"
```

先に `gcloud` で2つの API を有効にするのは、API の有効化そのものに、これが要るため（鶏と卵）。

## 4. 本体（infra/）と、CI からのデプロイ

```bash
cd infra && cp terraform.tfvars.example terraform.tfvars
```

`terraform.tfvars` に、`project_id`、`allowed_emails`（画面に入れるアカウント）、`gh_repo` を書く。

```bash
terraform init -backend-config="bucket=<プロジェクトID>-tfstate"
```

イメージは、PC では作らない（docker も要らない）。最初の `apply` は、仮のイメージで全部作り、本物のイメージは、あとで CI（GitHub Actions）が build して入れ替える。

```bash
terraform apply
```

出力の `service_url` の host（`https://` を除いたもの）を、`extra_allowed_hosts = ["…"]` に足して、もう一度 `apply`（画面の Host の確認に使う）。

### CI の設定（リポジトリ変数を4つ入れる）

CI は、鍵を使わずに（Workload Identity Federation）、このリポジトリの `main` からだけ、Google Cloud に入れる。`apply` の出力を、GitHub のリポジトリ変数に登録する（秘密ではないが、リポジトリには書かない）。

```bash
gh variable set GCP_PROJECT_ID --body "<プロジェクトID>"
```

```bash
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --body "$(terraform output -raw ci_workload_identity_provider)"
```

```bash
gh variable set GCP_DEPLOY_SERVICE_ACCOUNT --body "$(terraform output -raw ci_deploy_service_account)"
```

```bash
gh variable set GCP_REGION --body "asia-northeast1"
```

そのあと `main` に push するか、Actions の「Deploy」を「Run workflow」で動かす。テスト → イメージの build → サービスと Job の入れ替え、まで進む（初回は、数分かかる）。`GCP_PROJECT_ID` が無いリポジトリでは、何もしない。

## 5. IAP の OAuth（人。コンソールでしか作れない）

1. 同意画面: https://console.cloud.google.com/auth/overview → 開始 → **外部**。ブランディングを保存する。**公開（本番）にしなくてもよい**。「対象」の「Add users」で、`allowed_emails` のアカウントをテストユーザーに足す
2. https://console.cloud.google.com/auth/clients → クライアントを作成 → **ウェブ アプリケーション**。JSON をダウンロードする
3. 「承認済みのリダイレクト URI」に `https://iap.googleapis.com/v1/oauth/clientIds/<クライアントID>:handleRedirect` を入れる（すでにあれば、重複のエラーが出るだけ）
4. AI が、JSON から次の YAML を作って（中身は表示しない）登録し、YAML を消す。**未登録のあいだ、画面は 502 を返す**

```yaml
access_settings:
  oauth_settings:
    client_id: <クライアントID>
    client_secret: <シークレット>
```

```bash
gcloud iap settings set <YAML> --project <プロジェクトID>
```

5. ダウンロードした JSON も消す。未ログインで `curl -s -o /dev/null -w "%{http_code}" <service_url>/` が **302**（Google のログインへ）なら成功

## 6. Secret（人）

Terraform は、入れ物と仮の版（`REPLACE_ME`）だけを作る。値は、Git Bash で次を実行して、**1行目を実行 → トークンを貼る → もう一度 Enter**。

```bash
claude setup-token
```

```bash
read -rs T && printf %s "$T" | gcloud secrets versions add claude-oauth-token --data-file=- --project=<プロジェクトID>; unset T
```

GitHub は、fine-grained のトークン（対象リポジトリだけ・Issues を Read and write）を作り、同じ方法で `gh-token` に入れる。サマリー Issue を別のリポジトリに作る（`digest_repo`）ときは、そのリポジトリも対象に加える（足りないと、サマリー Issue の作成・投稿が、権限エラーで失敗する）。AI は、値を見ずに、形だけ確かめる（`sk-ant-` 始まり、`github_pat_` 始まり、前後に空白が無い）。Claude のトークンは1年で切れる（入れ替える）。

## 7. 動作確認

```bash
gcloud run jobs execute dopagaki-tick --region asia-northeast1 --project <プロジェクトID> --wait
```

`起動: なし` で終われば、GitHub・ガード・ロックが通っている。ログは、GCSFuse の出力に埋もれるので、除く。

```bash
gcloud logging read 'resource.type="cloud_run_job" AND resource.labels.job_name="dopagaki-tick" AND NOT textPayload:"mount-id" AND NOT textPayload:"GCSFuse"' --project <プロジェクトID> --limit 20 --order=asc --format="value(timestamp.date('%H:%M:%S'),textPayload)"
```

画面から小さい PDF を取り込み → 質問の Issue に答える → 作業の完了まで通す。問題なければ、これで完了（作業の Job は、回答を確定したとき、画面が即時に起動する。定期の見張りは無い。止まった作業は、画面の「再開」で続ける）。

## 8. 更新（デプロイ）

**デプロイは CI が行う。PC から直接は行わない。** 自動では動かない（費用を抑えるため、`push` の起動をコメントアウトしてある）。Actions の「Deploy」→「Run workflow」を `main` で始めると、`.github/workflows/deploy.yml` が、テスト（ruff・pytest）→ イメージの build と push（タグはコミットの SHA）→ サービスと2つの Job のイメージの入れ替え、まで行う。動いている Job は止まらない（次の実行から新しいイメージ）。入れ替えたあと、開いている画面は再読み込みする。

- 状況は、GitHub の Actions の「Deploy」で見る。失敗したら、ログを見て直し、`main` に入れてから、もう一度「Run workflow」（一時的な失敗なら「Re-run」）
- インフラ（`infra/`）を変えたときだけ、PC で `terraform apply`。Terraform は、イメージの変更を無視する設定なので、CI の入れ替えを元に戻さない
- 前の版に戻すときは、Artifact Registry に残っている前のタグ（最新の3つ）を、`gcloud run services update dopagaki --image <前のイメージ>` で指定する（Job も同じ）。そのあと、`main` で直す

## 9. バケットの中を見る

```bash
gcloud storage ls -r gs://<プロジェクトID>-data/output/
```

7日たったファイルは、自動で消える（`data_retention_days`）。作業フォルダの記録も消えるので、「よむ」は、残っているサマリー Issue の一覧から入口を出す（`web.py` の `archived_books`）。作業中のファイルを、手で消さない。

## 10. 片づける

`<プロジェクトID>-data` は、中身があるあいだ `terraform destroy` で消えない（`force_destroy = false`）。空にしてから消す。Secret のトークンは、発行元（Claude・GitHub）でも失効させる。プロジェクトごと消すなら `gcloud projects delete <プロジェクトID>`。

## 詰まった点

| 症状 | 原因 | 直し方 |
|---|---|---|
| `terraform init` が「プロジェクトが見つからない」。`gcloud` が `Project … has been deleted` | `gcloud` の既定のプロジェクトか、ADC の課金先が、別の（削除済みの）プロジェクト | 手順2の「合わせる」。一時的には `GOOGLE_CLOUD_QUOTA_PROJECT` を付ける |
| `apply` が「Cloud Resource Manager API が無効」 | API の有効化にも、この API が要る | 手順3の `gcloud services enable` |
| `validate` が `iap_enabled`・`mount_options` を知らない | `google-beta` にだけある | サービスと Job は `provider = google-beta`（済み） |
| `plan` に毎回、`launch_stage`・`scaling` の差分 | API が返す値と違う | `ignore_changes`（済み） |
| 画面が 502 | IAP に OAuth クライアントが未登録 | 手順5の4 |
| 画面が `forbidden`（403） | `web.py` が Host を断っている | `extra_allowed_hosts` に実際の URL の host |
| 「合言葉が違います」 | サーバーが入れ替わると、合言葉が変わった（固定化済み。デプロイの直後は一度だけ出る） | 再読み込み |
| Job が「公開状態を調べられません」 | `gh repo view` が、引数なしだと git を探す | `GH_REPO` を引数で渡す（`repo_guard.repo_arg`、済み） |
| 取り込みが `Operation not permitted` | GCS のマウントは、権限・更新日時を変えられない（`shutil.move` が失敗する） | `start.move_file`（済み）。ファイル操作は、属性をコピーしない関数で |
| 大きい PDF が送れない | Cloud Run の HTTP/1 は、1リクエスト 32 MiB まで | 画面が 16MB ずつ分けて送る（済み）。大きい応答はチャンク転送 |
| Job のコマンドを上書きして調べたい | `gcloud run jobs execute` は `--command` を持たない | 同じイメージを、手元で `docker run` する（トークンは環境変数で渡し、表示しない） |
| Deploy が認証で失敗（`unauthorized_client`・`The given credential is rejected`） | Workload Identity の条件に合わない（別のリポジトリ・`main` 以外のブランチ・リポジトリ変数の値の誤り） | `ci_repo`（または `gh_repo`）が、実際のリポジトリ名と同じか確かめる。`main` から動かす。変数 `GCP_WORKLOAD_IDENTITY_PROVIDER` は、`terraform output` の値そのまま |
| Deploy の入れ替えが `Permission denied`（`actAs`） | `dopagaki-deploy` に、`dopagaki-app` として動く権限が無い | `terraform apply` が済んでいるか確かめる（`ci.tf`） |
| サービスの起動が、Secret の版で失敗 | 参照する版が無い | Terraform が仮の版を作る（済み）。値は手順6で入れる |

## 補足

- 見張り（Job）は、回答が揃っていなければ、待たずに終わる。同時に動かす Claude は1本だけ（`.tick.lock`）。途中で止まった作業は、2回まで自動で再起動し、それ以上は、画面の「再開」を待つ
- Claude の使用量は、`output/pdf/<本>/usage.json` と Cloud Logging（`jsonPayload.event="claude_usage"`）に残る。画面の完了したカードにも出る
- **構成を変えたら、構成図を直す**。`docs/architecture-gcp.html`（色は `design/tokens.json` の値だけ。実際のプロジェクト ID・メールアドレス・URL は書かない）を直し、`app/` で `uv run python architecture_pdf.py` を実行して `docs/architecture-gcp.pdf` を作り直し、一緒にコミットする（`publish.py` は、この PDF だけを公開側に送る例外にしてある）。アイコンは Google Cloud と GitHub の公式のもの（`docs/images/brand/`。そのまま置き、色や形を変えない。出典と条件は、そこの README）。Claude のロゴは、Anthropic の許可を得るまで使わない
- **CI（`.github/workflows/deploy.yml`）の書き方**: `runs-on` と Node は、新しい LTS を版まで書く（`ubuntu-latest` は使わない。いまは `ubuntu-26.04`・Node 26）。action は、最新の版を確かめて決める。手動で始めると、テスト → build → 入れ替え、の順に動く

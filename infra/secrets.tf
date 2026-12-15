# 秘密の「入れ物」だけ作る。値は Terraform に書かない（state に平文で残るため）。
#   gcloud secrets versions add claude-oauth-token --data-file=- --project=<プロジェクトID>
# 入れ物には、仮の版を1つ入れておく（Cloud Run は、参照する版が無いと起動できないため）。仮の値は秘密ではない。

locals {
  secrets = {
    "claude-oauth-token" = "claude setup-token で作った、1年有効のトークン（サブスクリプション）"
    "gh-token"           = "GitHub の細かい権限のトークン（対象リポジトリの Issues の読み書きだけ）"
  }
}

resource "google_secret_manager_secret" "this" {
  for_each  = local.secrets
  secret_id = each.key
  labels    = { app = "dopagaki" }

  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "placeholder" {
  for_each    = local.secrets
  secret      = google_secret_manager_secret.this[each.key].id
  secret_data = "REPLACE_ME"

  lifecycle {
    ignore_changes = [secret_data, enabled]
  }
}

data "google_project" "this" {}

locals {
  service_name = "dopagaki"
  # Cloud Run の URL は、サービス名・プロジェクト番号・リージョンで決まる（IAP の Host の確認に使う）
  service_host = "${local.service_name}-${data.google_project.this.number}.${var.region}.run.app"

  # Job の起動コマンド。画面と同じイメージを使い、コマンドだけ変える
  uv_run = ["uv", "run", "--directory", "app", "--no-dev", "python"]
}

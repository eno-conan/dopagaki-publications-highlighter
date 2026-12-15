# GitHub Actions（CI）が、鍵を使わずにデプロイするための設定（Workload Identity Federation）
#
# - このリポジトリの main（のワークフロー）からだけ、専用のサービスアカウントとして動ける
# - そのサービスアカウントにできるのは、イメージの push と、サービス・Job のイメージの入れ替えだけ
#   （インフラの変更や、Secret・バケットの読み書きはできない。それは PC から terraform apply で行う）

locals {
  ci_repo = var.ci_repo != "" ? var.ci_repo : var.gh_repo
}

resource "google_service_account" "deploy" {
  account_id   = "dopagaki-deploy"
  display_name = "どぱがき（CI からのデプロイ）"
}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "dopagaki-github"
  display_name              = "どぱがき（GitHub Actions）"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  display_name                       = "GitHub Actions"

  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
  }

  # 他のリポジトリや、main 以外のブランチ（PR など）からは、トークンを交換できない
  attribute_condition = "assertion.repository == \"${local.ci_repo}\" && assertion.ref == \"refs/heads/main\""

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account_iam_member" "deploy_from_github" {
  service_account_id = google_service_account.deploy.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${local.ci_repo}"
}

# イメージを push する
resource "google_artifact_registry_repository_iam_member" "deploy_pushes" {
  location   = google_artifact_registry_repository.app.location
  repository = google_artifact_registry_repository.app.name
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.deploy.email}"
}

# サービスと Job のイメージを入れ替える（この 3 つだけ）
resource "google_cloud_run_v2_service_iam_member" "deploy_updates_service" {
  name     = google_cloud_run_v2_service.app.name
  location = var.region
  role     = "roles/run.developer"
  member   = "serviceAccount:${google_service_account.deploy.email}"
}

resource "google_cloud_run_v2_job_iam_member" "deploy_updates_jobs" {
  for_each = google_cloud_run_v2_job.jobs
  name     = each.value.name
  location = var.region
  role     = "roles/run.developer"
  member   = "serviceAccount:${google_service_account.deploy.email}"
}

# 入れ替えるとき、サービス・Job が使うサービスアカウント（dopagaki-app）として動かす権限
resource "google_service_account_iam_member" "deploy_acts_as_app" {
  service_account_id = google_service_account.app.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deploy.email}"
}

# gcloud が、API を呼ぶときに必要
resource "google_project_iam_member" "deploy_uses_apis" {
  project = var.project_id
  role    = "roles/serviceusage.serviceUsageConsumer"
  member  = "serviceAccount:${google_service_account.deploy.email}"
}

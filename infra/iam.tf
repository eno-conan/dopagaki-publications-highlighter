# 画面と Job が使うサービスアカウント
resource "google_service_account" "app" {
  account_id   = "dopagaki-app"
  display_name = "どぱがき（画面と Job）"
}

resource "google_storage_bucket_iam_member" "app_data" {
  bucket = google_storage_bucket.data.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.app.email}"
}

resource "google_secret_manager_secret_iam_member" "app" {
  for_each  = google_secret_manager_secret.this
  secret_id = each.value.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.app.email}"
}

# 画面（サービス）が、Job を起動・確認・中断するための、最小の権限
resource "google_project_iam_custom_role" "job_operator" {
  role_id     = "dopagakiJobOperator"
  title       = "どぱがき: Job の起動・確認・中断"
  description = "画面が、取り込み・見張りの Job を起動し、実行の状況を見て、取り込みを中断する"
  permissions = [
    "run.jobs.get",
    "run.jobs.run",
    "run.executions.get",
    "run.executions.list",
    "run.executions.cancel",
  ]
}

resource "google_cloud_run_v2_job_iam_member" "app_operates_jobs" {
  for_each = google_cloud_run_v2_job.jobs
  name     = each.value.name
  location = var.region
  role     = google_project_iam_custom_role.job_operator.id
  member   = "serviceAccount:${google_service_account.app.email}"
}

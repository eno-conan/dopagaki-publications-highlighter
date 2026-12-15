output "service_url" {
  description = "画面の URL（IAP のログインが挟まる）"
  value       = google_cloud_run_v2_service.app.uri
}

output "image_repository" {
  description = "イメージの置き場。CI が push する宛先: <これ>/app:<タグ>"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.app.repository_id}"
}

output "data_bucket" {
  value = google_storage_bucket.data.name
}

# ここから下は、GitHub のリポジトリ変数に登録する値（Settings → Secrets and variables → Actions → Variables）
output "ci_workload_identity_provider" {
  description = "リポジトリ変数 GCP_WORKLOAD_IDENTITY_PROVIDER に入れる値"
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "ci_deploy_service_account" {
  description = "リポジトリ変数 GCP_DEPLOY_SERVICE_ACCOUNT に入れる値"
  value       = google_service_account.deploy.email
}

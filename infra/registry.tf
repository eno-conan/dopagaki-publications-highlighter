resource "google_artifact_registry_repository" "app" {
  repository_id = "dopagaki"
  location      = var.region
  format        = "DOCKER"
  description   = "どぱがきのコンテナイメージ"

  # イメージの置き場は、0.5GB を超えると課金される。古いものは消す
  cleanup_policy_dry_run = false

  cleanup_policies {
    id     = "keep-latest-3"
    action = "KEEP"
    most_recent_versions {
      keep_count = 3
    }
  }

  cleanup_policies {
    id     = "delete-the-rest"
    action = "DELETE"
    condition {
      tag_state = "ANY"
    }
  }
}

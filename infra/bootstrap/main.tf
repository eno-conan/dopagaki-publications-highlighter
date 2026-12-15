# 最初に1回だけ適用する。本体（infra/）の tfstate を置く GCS バケットを作る。
# この構成自身の tfstate はローカル（infra/bootstrap/terraform.tfstate）に残る。秘密は含まないが、コミットはしない。

terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

variable "project_id" {
  description = "GCP のプロジェクトID（gcloud projects create で作ったもの）"
  type        = string
}

variable "region" {
  description = "リージョン"
  type        = string
  default     = "asia-northeast1"
}

# 本体で使う API も、ここでまとめて有効にしておく（有効化には数分かかるため）
resource "google_project_service" "apis" {
  for_each = toset([
    "cloudresourcemanager.googleapis.com", # プロジェクト番号の取得（data.google_project）
    "storage.googleapis.com",
    "run.googleapis.com",
    "iap.googleapis.com",
    "secretmanager.googleapis.com",
    "artifactregistry.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
    "drive.googleapis.com",
  ])
  service            = each.key
  disable_on_destroy = false
}

resource "google_storage_bucket" "tfstate" {
  name                        = "${var.project_id}-tfstate"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  # 古い版は、新しい版が5つ溜まったら消す（壊れた state から戻すための余裕）
  lifecycle_rule {
    condition {
      num_newer_versions = 5
      with_state         = "ARCHIVED"
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.apis]
}

output "tfstate_bucket" {
  value = google_storage_bucket.tfstate.name
}

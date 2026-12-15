locals {
  common_env = merge(
    {
      DOPAGAKI_REMOTE = "1"         # .git が無い環境。GH_REPO が無ければ止まる（repo_guard）。Claude には git の書き込みをさせない
      GH_REPO         = var.gh_repo # gh の書き込み先（質問の Issue）
    },
    # サマリー Issue の作成先。空なら渡さない（質問の Issue と同じリポジトリに作る）
    var.digest_repo != "" ? { DOPAGAKI_DIGEST_REPO = var.digest_repo } : {}
  )

  # 秘密。Secret Manager の最新の版を、環境変数として渡す
  secret_env = {
    CLAUDE_CODE_OAUTH_TOKEN = "claude-oauth-token" # サブスクリプションで claude -p を動かす（ANTHROPIC_API_KEY は渡さない）
    GH_TOKEN                = "gh-token"
  }

  # 作業フォルダ（GCS）。output/ と inbox/ を、同じバケットの別の場所としてマウントする
  mounts = {
    output = "/home/app/repo/output"
    inbox  = "/home/app/repo/inbox"
  }

  # Job は、同じイメージで、コマンドだけ変える
  jobs = {
    tick = {
      name    = "dopagaki-tick"
      args    = ["monitor.py", "--once", "--max-minutes", tostring(var.claude_max_minutes)]
      timeout = (var.claude_max_minutes + 10) * 60 # Claude の上限に、反映・後始末の余裕を足す
    }
    import = {
      name    = "dopagaki-import"
      args    = ["start.py", "--no-watch"]
      timeout = 3600 # 分割案づくりと、質問の Issue づくり（Claude が数分）
    }
  }
}

# ---- 画面（サービス）。見張りは止め、Claude は起動しない。Issue と作業フォルダを読み書きするだけ ----

resource "google_cloud_run_v2_service" "app" {
  provider            = google-beta # iap_enabled と mount_options は、beta にだけある
  name                = local.service_name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  iap_enabled         = true # Google ログインで、許可したアカウントだけに絞る（iap.tf）
  deletion_protection = false
  launch_stage        = "BETA" # iap_enabled に必要

  template {
    service_account       = google_service_account.app.email
    execution_environment = "EXECUTION_ENVIRONMENT_GEN2" # GCS のマウントに必要
    timeout               = "300s"

    scaling {
      max_instance_count = 1 # 最小は 0（既定）= ゼロスケール。 作業フォルダへの同時書き込みを避ける
    }

    containers {
      image = var.image

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle = true # リクエストが無い間は、CPU を絞る（課金も止まる）
      }

      env {
        name  = "DOPAGAKI_BIND"
        value = "0.0.0.0"
      }
      env {
        name  = "DOPAGAKI_MONITOR"
        value = "0" # 見張りと通知のスレッドを止める（見張りは Job が行う）
      }
      env {
        name  = "DOPAGAKI_MAX_UPLOAD_MB"
        value = "100" # 書籍の PDF の上限。Cloud Run は 1 リクエスト 32 MiB までなので、ブラウザが 16MB ずつ分けて送り、サーバーがつなぎ直す
      }
      env {
        name  = "DOPAGAKI_RETENTION_DAYS"
        value = tostring(var.data_retention_days) # 画面に「ダウンロードは○日ごろまで」と出すため（バケットの自動削除と同じ日数）
      }
      # 画面から、Job を起動・確認・中断するための設定（app/ui/cloudrun.py）
      env {
        name  = "DOPAGAKI_GCP_PROJECT"
        value = var.project_id
      }
      env {
        name  = "DOPAGAKI_GCP_REGION"
        value = var.region
      }
      env {
        name  = "DOPAGAKI_JOB_IMPORT"
        value = local.jobs["import"].name
      }
      env {
        name  = "DOPAGAKI_JOB_TICK"
        value = local.jobs["tick"].name
      }
      env {
        name  = "DOPAGAKI_ALLOWED_HOSTS"
        value = join(",", concat([local.service_host], var.extra_allowed_hosts))
      }
      dynamic "env" {
        for_each = local.common_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.secret_env
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.this[env.value].secret_id
              version = "latest"
            }
          }
        }
      }

      dynamic "volume_mounts" {
        for_each = local.mounts
        content {
          name       = volume_mounts.key
          mount_path = volume_mounts.value
        }
      }
    }

    dynamic "volumes" {
      for_each = local.mounts
      content {
        name = volumes.key
        gcs {
          bucket        = google_storage_bucket.data.name
          read_only     = false
          mount_options = ["implicit-dirs", "only-dir=${volumes.key}"]
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_version.placeholder]

  lifecycle {
    # イメージは、ビルドして入れ替える（CI）。Terraform で戻さない
    ignore_changes = [template[0].containers[0].image, client, client_version, launch_stage, scaling]
  }
}

# ---- Job（見張り・取り込み） ----

resource "google_cloud_run_v2_job" "jobs" {
  provider            = google-beta # iap_enabled と mount_options は、beta にだけある
  for_each            = local.jobs
  name                = each.value.name
  location            = var.region
  deletion_protection = false

  template {
    task_count  = 1
    parallelism = 1

    template {
      service_account = google_service_account.app.email
      timeout         = "${each.value.timeout}s"
      max_retries     = 0 # 失敗しても自動では繰り返さない（利用枠を守る。次の定期の起動に任せる）

      containers {
        image   = var.image
        command = local.uv_run
        args    = each.value.args

        resources {
          limits = {
            cpu    = "2"
            memory = "4Gi" # Claude Code と PyMuPDF（大きな PDF）
          }
        }

        dynamic "env" {
          for_each = local.common_env
          content {
            name  = env.key
            value = env.value
          }
        }
        dynamic "env" {
          for_each = local.secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = google_secret_manager_secret.this[env.value].secret_id
                version = "latest"
              }
            }
          }
        }

        dynamic "volume_mounts" {
          for_each = local.mounts
          content {
            name       = volume_mounts.key
            mount_path = volume_mounts.value
          }
        }
      }

      dynamic "volumes" {
        for_each = local.mounts
        content {
          name = volumes.key
          gcs {
            bucket        = google_storage_bucket.data.name
            read_only     = false
            mount_options = ["implicit-dirs", "only-dir=${volumes.key}"]
          }
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_version.placeholder]

  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }
}

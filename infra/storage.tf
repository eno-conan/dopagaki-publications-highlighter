# 作業フォルダ（output/ と inbox/）を置くバケット。Cloud Run がフォルダとしてマウントする
resource "google_storage_bucket" "data" {
  name                        = "${var.project_id}-data"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false # 中身（読んだ本の記録）があるうちは、destroy で消えないようにする

  # 一定日数たったものは、自動で消す（仕上がりは、そのあいだにダウンロードする）。
  # 日数は、各ファイルの最後の書き込みから数える。作業の途中で長く放置した本は、フォルダごと消える
  # （質問の Issue は残るので、画面に出ない Issue は閉じる）。
  lifecycle_rule {
    condition {
      age = var.data_retention_days
    }
    action {
      type = "Delete"
    }
  }
}

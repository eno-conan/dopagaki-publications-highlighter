variable "project_id" {
  description = "GCP のプロジェクトID"
  type        = string
}

variable "region" {
  description = "リージョン"
  type        = string
  default     = "asia-northeast1"
}

variable "allowed_emails" {
  description = "画面（IAP）にログインしてよい Google アカウントのメールアドレス"
  type        = list(string)
}

variable "gh_repo" {
  description = "質問の Issue を書き込む GitHub リポジトリ（owner/name。private であること）"
  type        = string
}

variable "digest_repo" {
  description = "サマリー Issue を作る GitHub リポジトリ（owner/name。private であること）。空なら gh_repo と同じ。gh-token は、このリポジトリの Issues も Read and write できること"
  type        = string
  default     = ""
}

variable "ci_repo" {
  description = "CI（GitHub Actions）からのデプロイを許す GitHub リポジトリ（owner/name）。空なら gh_repo と同じ"
  type        = string
  default     = ""
}

variable "image" {
  description = "コンテナイメージ。最初の apply は、既定の仮のイメージで進め、本物はビルドしてから入れる"
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "claude_max_minutes" {
  description = "1回の見張りで、Claude を動かす最長の時間（分）"
  type        = number
  default     = 30
}

variable "extra_allowed_hosts" {
  description = "画面が受け付ける Host を追加する（Cloud Run の実際の URL の host。apply のあとの service_url から取る）"
  type        = list(string)
  default     = []
}

variable "data_retention_days" {
  description = "作業フォルダ（output/ と inbox/）のファイルを、何日で自動削除するか"
  type        = number
  default     = 7
}

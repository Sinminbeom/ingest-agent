variable "region" {
  description = "AWS region"
  type        = string
  default     = "ap-northeast-2"
}

variable "github_org" {
  description = "GitHub 조직명"
  type        = string
  default     = "Sinminbeom"
}

variable "github_repo" {
  description = "GitHub 레포명"
  type        = string
  default     = "ingest-agent"
}

variable "s3_bucket" {
  description = "아티팩트 업로드 대상 S3 버킷"
  type        = string
  default     = "oncx-dev-common-assets-bucket"
}

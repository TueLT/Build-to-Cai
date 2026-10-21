variable "name" {
  description = "Tên môi trường, tiền tố bucket."
  type        = string
}

variable "data_kms_key_arn" {
  description = "Khóa KMS của bucket files."
  type        = string
}

variable "noncurrent_retention_days" {
  description = "Số ngày giữ bản cũ của blob đã xóa (bằng cửa sổ PITR của RDS)."
  type        = number
}

variable "access_log_retention_days" {
  description = "Số ngày giữ access log của ALB và S3."
  type        = number
  default     = 400
}

variable "force_destroy" {
  description = "Cho phép terraform destroy xóa bucket còn object (chỉ môi trường thử)."
  type        = bool
  default     = false
}

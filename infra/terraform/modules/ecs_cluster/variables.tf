variable "name" {
  description = "Tên cluster (= tên môi trường)."
  type        = string
}

variable "ops_kms_key_arn" {
  description = "Khóa KMS của log ECS Exec và phiên Exec."
  type        = string
}

variable "log_retention_days" {
  description = "Số ngày giữ log ECS Exec."
  type        = number
}

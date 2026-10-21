variable "name_prefix" {
  description = "Tiền tố tên repository (cai/<tên>)."
  type        = string
}

variable "repositories" {
  description = "Tên repository → mô tả (backend, mcp-google, desktop...)."
  type        = map(string)
}

variable "kms_key_arn" {
  description = "Khóa KMS mã hóa image."
  type        = string
}

variable "keep_images" {
  description = "Số image mới nhất giữ lại mỗi repository (để rollback)."
  type        = number
  default     = 100
}

variable "pull_account_ids" {
  description = "Tài khoản AWS khác được pull image (để trống khi mọi môi trường cùng một tài khoản)."
  type        = list(string)
  default     = []
}

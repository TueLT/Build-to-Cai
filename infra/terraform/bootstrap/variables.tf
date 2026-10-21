variable "region" {
  description = "Region chính của cAI (Spec 100 §2: Singapore)."
  type        = string
  default     = "ap-southeast-1"
}

variable "name_prefix" {
  description = "Tiền tố tên tài nguyên dùng chung của tài khoản."
  type        = string
  default     = "cai"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,20}$", var.name_prefix))
    error_message = "name_prefix: chữ thường, số, gạch ngang; 2–21 ký tự."
  }
}

variable "audit_log_retention_days" {
  description = "Số ngày giữ file CloudTrail trên S3."
  type        = number
  default     = 730
}

variable "enable_guardduty" {
  description = "Bật GuardDuty cho tài khoản (phát hiện truy cập bất thường; vài USD mỗi tháng ở quy mô nhỏ)."
  type        = bool
  default     = true
}

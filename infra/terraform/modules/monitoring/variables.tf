variable "name" {
  description = "Tên môi trường, tiền tố cảnh báo."
  type        = string
}

variable "environment" {
  description = "Giá trị dimension Environment trong metric của app (= CAI_ENV_NAME: staging, production)."
  type        = string
}

variable "account_id" {
  description = "Tài khoản AWS."
  type        = string
}

variable "region" {
  description = "Region của dashboard."
  type        = string
}

variable "ops_kms_key_arn" {
  description = "Khóa KMS của SNS topic."
  type        = string
}

variable "alert_emails" {
  description = "Email nhận cảnh báo (owner xác nhận subscription)."
  type        = list(string)
}

variable "app_log_groups" {
  description = "Log group của app có log JSON: tên → log group."
  type        = map(string)
}

variable "alb_arn_suffix" {
  description = "Hậu tố ARN của ALB."
  type        = string
}

variable "api_target_group_arn_suffix" {
  description = "Hậu tố ARN target group API."
  type        = string
}

variable "cluster_name" {
  description = "Cluster ECS."
  type        = string
}

variable "worker_service_name" {
  description = "Service worker."
  type        = string
}

variable "service_names" {
  description = "Mọi service (dashboard)."
  type        = list(string)
}

variable "db_instance_identifier" {
  description = "Instance RDS."
  type        = string
}

variable "ses_enabled" {
  description = "Có SES (cảnh báo bounce rate)."
  type        = bool
}

variable "api_5xx_threshold" {
  description = "Số 5xx trong 5 phút trước khi báo."
  type        = number
  default     = 10
}

variable "api_p95_seconds" {
  description = "Ngưỡng p95 thời gian phản hồi API (giây)."
  type        = number
  default     = 1
}

variable "queue_age_seconds" {
  description = "Ngưỡng tuổi request xếp hàng lâu nhất (giây)."
  type        = number
  default     = 300
}

variable "error_logs_threshold" {
  description = "Số dòng log ERROR trong 5 phút trước khi báo."
  type        = number
  default     = 20
}

variable "model_cost_hourly_usd" {
  description = "Ngưỡng chi phí model mỗi giờ (USD)."
  type        = number
  default     = 5
}

variable "db_free_storage_bytes" {
  description = "Ngưỡng dung lượng trống RDS (byte)."
  type        = number
  default     = 5368709120
}

variable "db_freeable_memory_bytes" {
  description = "Ngưỡng bộ nhớ trống RDS (byte)."
  type        = number
  default     = 268435456
}

variable "db_connections_threshold" {
  description = "Ngưỡng số kết nối PostgreSQL."
  type        = number
  default     = 150
}

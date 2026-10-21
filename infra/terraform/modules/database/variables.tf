variable "name" {
  description = "Tên môi trường, tiền tố tài nguyên."
  type        = string
}

variable "vpc_id" {
  description = "VPC của môi trường."
  type        = string
}

variable "subnet_ids" {
  description = "Subnet private-data cho DB subnet group."
  type        = list(string)
}

variable "client_security_group_ids" {
  description = "Security group được nối tới PostgreSQL (tên → id)."
  type        = map(string)
}

variable "engine_major_version" {
  description = "Major version PostgreSQL (khớp image pgvector local: 17)."
  type        = string
  default     = "17"
}

variable "instance_class" {
  description = "Lớp instance RDS."
  type        = string
}

variable "database_name" {
  description = "Tên database của cAI."
  type        = string
  default     = "cai"
}

variable "master_username" {
  description = "User master của RDS (chỉ dùng cho db-bootstrap)."
  type        = string
  default     = "cai_admin"
}

variable "allocated_storage_gb" {
  description = "Dung lượng gp3 ban đầu (GB)."
  type        = number
}

variable "max_allocated_storage_gb" {
  description = "Trần tự mở rộng dung lượng (GB)."
  type        = number
}

variable "multi_az" {
  description = "Bản standby đồng bộ ở AZ khác (production)."
  type        = bool
}

variable "backup_retention_days" {
  description = "Số ngày giữ backup tự động/PITR (1–35)."
  type        = number

  validation {
    condition     = var.backup_retention_days >= 1 && var.backup_retention_days <= 35
    error_message = "backup_retention_days phải trong 1..35."
  }
}

variable "deletion_protection" {
  description = "Chặn xóa instance."
  type        = bool
}

variable "data_kms_key_arn" {
  description = "Khóa KMS mã hóa storage và Performance Insights."
  type        = string
}

variable "secrets_kms_key_arn" {
  description = "Khóa KMS của secret master và secret role."
  type        = string
}

variable "secret_recovery_window_days" {
  description = "Số ngày giữ secret đã xóa trước khi xóa hẳn (0 = xóa ngay, chỉ cho môi trường thử)."
  type        = number
  default     = 30
}

variable "credentials_version" {
  description = "Tăng để sinh mật khẩu mới cho cai_app, cai_migrator và cai_connector."
  type        = number
  default     = 1
}

variable "ssl_root_cert_path" {
  description = "Đường dẫn bundle CA của RDS trong image backend (Dockerfile.backend)."
  type        = string
  default     = "/etc/ssl/certs/rds-global-bundle.pem"
}

variable "connector_database_name" {
  description = "Database riêng (role cai_connector sở hữu) cho sổ chống ghi trùng của MCP connector."
  type        = string
  default     = "cai_connectors"
}

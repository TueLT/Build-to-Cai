variable "name" {
  description = "Tên môi trường, dùng làm tiền tố (vd cai-staging)."
  type        = string
}

variable "cidr_block" {
  description = "CIDR /16 của VPC."
  type        = string

  validation {
    condition     = can(cidrhost(var.cidr_block, 0)) && endswith(var.cidr_block, "/16")
    error_message = "cidr_block phải là một CIDR /16."
  }
}

variable "az_count" {
  description = "Số AZ (2 cho staging, 3 cho production)."
  type        = number

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 3
    error_message = "az_count phải là 2 hoặc 3."
  }
}

variable "single_nat_gateway" {
  description = "Một NAT gateway chung (rẻ, staging) thay vì một NAT mỗi AZ (production)."
  type        = bool
}

variable "enable_interface_endpoints" {
  description = "Tạo VPC endpoint interface cho ECR, Logs, Secrets Manager, KMS, STS, SSM, X-Ray, CloudWatch, SES."
  type        = bool
}

variable "logs_kms_key_arn" {
  description = "Khóa KMS của log group."
  type        = string
}

variable "log_retention_days" {
  description = "Số ngày giữ flow log."
  type        = number
}

variable "zone_ids" {
  description = "Zone id được dùng (mặc định của ap-southeast-1); az_count lấy các zone đầu theo thứ tự tên."
  type        = list(string)
  default     = ["apse1-az1", "apse1-az2", "apse1-az3"]
}

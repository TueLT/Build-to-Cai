variable "name" {
  description = "Tên ALB (≤ 32 ký tự)."
  type        = string
}

variable "vpc_id" {
  description = "VPC của môi trường."
  type        = string
}

variable "vpc_cidr" {
  description = "CIDR của VPC (egress tới target)."
  type        = string
}

variable "subnet_ids" {
  description = "Subnet private-app của ALB."
  type        = list(string)
}

variable "domain_name" {
  description = "Domain của app (chứng chỉ ACM regional)."
  type        = string
}

variable "subject_alternative_names" {
  description = "Domain phụ của chứng chỉ."
  type        = list(string)
  default     = []
}

variable "route53_zone_id" {
  description = "Hosted zone Route 53 để tự tạo bản ghi xác thực (null = owner tự thêm CNAME ở nhà đăng ký)."
  type        = string
  default     = null
}

variable "wait_for_certificate" {
  description = "Chờ chứng chỉ được xác thực trước khi tạo listener (false ở lần apply đầu khi DNS ngoài AWS)."
  type        = bool
  default     = true
}

variable "deletion_protection" {
  description = "Chặn xóa ALB."
  type        = bool
}

variable "access_logs_bucket" {
  description = "Bucket nhận access log."
  type        = string
}

variable "target_ports" {
  description = "Cổng của các target (egress từ ALB): tên → cổng."
  type        = map(number)
}

variable "target_groups" {
  description = "Target group: tên → {port, health_check_path, path_patterns, priority, deregistration_delay}."
  type = map(object({
    port                 = number
    health_check_path    = string
    path_patterns        = list(string)
    priority             = number
    deregistration_delay = number
  }))
}

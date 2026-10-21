variable "name" {
  description = "Tên môi trường, tiền tố tài nguyên."
  type        = string
}

variable "domain_name" {
  description = "Domain của app (alias của CloudFront)."
  type        = string
}

variable "subject_alternative_names" {
  description = "Domain phụ."
  type        = list(string)
  default     = []
}

variable "route53_zone_id" {
  description = "Hosted zone Route 53 (null = owner tự tạo bản ghi ở nhà đăng ký)."
  type        = string
  default     = null
}

variable "wait_for_certificate" {
  description = "Chờ chứng chỉ được xác thực trước khi gắn vào CloudFront."
  type        = bool
  default     = true
}

variable "alb_arn" {
  description = "ARN ALB nội bộ (VPC origin)."
  type        = string
}

variable "alb_dns_name" {
  description = "DNS của ALB nội bộ."
  type        = string
}

variable "web_bucket_name" {
  description = "Bucket bản build FE."
  type        = string
}

variable "web_bucket_arn" {
  description = "ARN bucket web."
  type        = string
}

variable "web_bucket_regional_domain_name" {
  description = "Domain regional của bucket web."
  type        = string
}

variable "initial_web_release" {
  description = "Release FE ban đầu (git sha) khi tạo KeyValueStore; workflow deploy đổi về sau."
  type        = string
  default     = "0000000"
}

variable "price_class" {
  description = "Price class của CloudFront (PriceClass_200 gồm châu Á)."
  type        = string
  default     = "PriceClass_200"
}

variable "rate_limit_per_5_minutes" {
  description = "Số request tối đa mỗi IP trong 5 phút trên toàn site."
  type        = number
  default     = 3000
}

variable "auth_rate_limit_per_5_minutes" {
  description = "Số request tối đa mỗi IP trong 5 phút vào /api/v1/auth/."
  type        = number
  default     = 100
}

variable "content_security_policy" {
  description = "Content-Security-Policy gửi kèm (null = không gửi; app có thể tự đặt)."
  type        = string
  default     = null
}

variable "log_retention_days" {
  description = "Số ngày giữ log WAF và log truy cập."
  type        = number
}

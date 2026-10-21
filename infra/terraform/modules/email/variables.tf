variable "name" {
  description = "Tên configuration set (= tên môi trường)."
  type        = string
}

variable "region" {
  description = "Region của SES (bản ghi MX của MAIL FROM)."
  type        = string
}

variable "sending_domain" {
  description = "Domain gửi email (vd mail.example.com hoặc example.com)."
  type        = string
}

variable "mail_from_subdomain" {
  description = "Subdomain MAIL FROM (bounce), dưới sending_domain."
  type        = string
  default     = "bounce"
}

variable "feedback_topic_arn" {
  description = "SNS topic nhận bounce/complaint."
  type        = string
}

variable "route53_zone_id" {
  description = "Hosted zone Route 53 để tạo bản ghi DKIM/SPF/DMARC (null = owner tự thêm)."
  type        = string
  default     = null
}

variable "dmarc_record" {
  description = "Giá trị TXT của _dmarc (null = không tạo)."
  type        = string
  default     = "v=DMARC1; p=quarantine; adkim=s; aspf=s"
}

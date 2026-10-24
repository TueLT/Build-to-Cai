variable "region" {
  description = "Region của môi trường (Spec 100 §2)."
  type        = string
  default     = "ap-southeast-1"
}

variable "domain_name" {
  description = "Domain của app trong môi trường này."
  type        = string
}

variable "subject_alternative_names" {
  description = "Domain phụ."
  type        = list(string)
  default     = []
}

variable "route53_zone_id" {
  description = "Hosted zone Route 53 (null = DNS ở nhà đăng ký khác)."
  type        = string
  default     = null
}

variable "wait_for_certificate" {
  description = "Chờ chứng chỉ ACM xác thực (false ở lần apply đầu khi DNS ngoài Route 53)."
  type        = bool
  default     = true
}

variable "github_repository" {
  description = "Repository GitHub (OWNER/REPO)."
  type        = string
  default     = "HoangPhong210703/vsf-cAI-prj"
}

variable "github_oidc_provider_arn" {
  description = "OIDC provider của GitHub (output bootstrap)."
  type        = string
}

variable "initial_release" {
  description = "Git sha của image/release đầu tiên (chỉ khi tạo mới)."
  type        = string
}

variable "app_environment" {
  description = "Biến môi trường không bí mật thêm cho api/worker."
  type        = map(string)
  default     = {}
}

variable "agent_computer" {
  description = "Agent computer (step 5)."
  type = object({
    enabled     = bool
    cpu         = number
    memory      = number
    port        = number
    environment = map(string)
    # Trình duyệt chạy ở đâu: "ecs" (task Fargate cùng image desktop, không cần gì thêm) hoặc "agentcore" (cần custom
    # browser AgentCore chế độ VPC và proxy egress của cAI, Spec 170 §3).
    browser_backend      = optional(string, "ecs")
    agentcore_browser_id = optional(string, "")
    egress_proxy         = optional(string, "")
  })
  default = {
    enabled     = false
    cpu         = 2048
    memory      = 4096
    port        = 7070
    environment = {}
  }
}

variable "email_sending_domain" {
  description = "Domain gửi email qua SES (null = tắt)."
  type        = string
  default     = null
}

variable "email_from_address" {
  description = "Địa chỉ From."
  type        = string
  default     = null
}

variable "alert_emails" {
  description = "Email nhận cảnh báo."
  type        = list(string)
}

variable "db_instance_class" {
  description = "Lớp instance RDS production."
  type        = string
  default     = "db.m7g.large"
}

variable "model_cost_hourly_alarm_usd" {
  description = "Ngưỡng cảnh báo chi phí model mỗi giờ (USD)."
  type        = number
  default     = 10
}

variable "connector_environment" {
  description = "Biến không bí mật thêm cho mọi MCP connector (vd CAI_META_GRAPH_VERSION)."
  type        = map(string)
  default     = {}
}

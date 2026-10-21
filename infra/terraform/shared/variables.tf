variable "region" {
  description = "Region chính."
  type        = string
  default     = "ap-southeast-1"
}

variable "name_prefix" {
  description = "Tiền tố tên tài nguyên."
  type        = string
  default     = "cai"
}

variable "github_repository" {
  description = "Repository GitHub (OWNER/REPO)."
  type        = string
}

variable "github_oidc_provider_arn" {
  description = "OIDC provider của GitHub (output của bootstrap)."
  type        = string
}

variable "repositories" {
  description = "Repository ECR: tên → mô tả."
  type        = map(string)
  default = {
    backend = "API, worker, admin tasks and MCP servers (Dockerfile.backend)"
    web     = "Built web bundle, scratch image the deploy copies to the web bucket (Dockerfile.web-bundle)"
    desktop = "Agent computer desktop sandbox (step 5, Dockerfile.desktop)"
  }
}

variable "pull_account_ids" {
  description = "Tài khoản AWS khác được pull image (khi tách production sang tài khoản riêng)."
  type        = list(string)
  default     = []
}

variable "alert_emails" {
  description = "Email nhận cảnh báo chi phí."
  type        = list(string)
}

variable "monthly_budget_usd" {
  description = "Ngân sách AWS hằng tháng của cả tài khoản (USD) — owner chốt."
  type        = number
}

variable "environment_budgets_usd" {
  description = "Ngân sách từng môi trường theo tag Environment (USD)."
  type        = map(number)
  default     = {}
}

variable "anomaly_threshold_usd" {
  description = "Báo khi chi phí bất thường vượt mức này (USD)."
  type        = number
  default     = 20
}

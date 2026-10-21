variable "name" {
  description = "Tên role."
  type        = string
}

variable "description" {
  description = "Mô tả role."
  type        = string
}

variable "oidc_provider_arn" {
  description = "OIDC provider của GitHub (stack bootstrap)."
  type        = string
}

variable "subjects" {
  description = "Giá trị `sub` được phép, vd repo:OWNER/REPO:environment:production hoặc repo:OWNER/REPO:ref:refs/heads/main."
  type        = list(string)

  validation {
    condition     = length(var.subjects) > 0 && alltrue([for subject in var.subjects : startswith(subject, "repo:") && !strcontains(subject, "*")])
    error_message = "subjects phải bắt đầu bằng repo: và không có ký tự đại diện."
  }
}

variable "policies" {
  description = "Policy inline: tên → JSON."
  type        = map(string)
}

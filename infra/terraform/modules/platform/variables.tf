variable "environment" {
  description = "Tên môi trường: staging hoặc production."
  type        = string

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment phải là staging hoặc production."
  }
}

variable "domain_name" {
  description = "Domain của app trong môi trường này (vd app.example.com, staging.example.com)."
  type        = string
}

variable "subject_alternative_names" {
  description = "Domain phụ trỏ vào cùng distribution."
  type        = list(string)
  default     = []
}

variable "route53_zone_id" {
  description = "Hosted zone Route 53 của domain (null = DNS ở nhà đăng ký khác; owner thêm bản ghi theo output)."
  type        = string
  default     = null
}

variable "wait_for_certificate" {
  description = "Chờ chứng chỉ ACM được xác thực (đặt false ở lần apply đầu khi DNS ngoài Route 53, rồi true)."
  type        = bool
  default     = true
}

variable "github_repository" {
  description = "Repository GitHub được deploy (OWNER/REPO)."
  type        = string
}

variable "github_oidc_provider_arn" {
  description = "OIDC provider của GitHub (output của stack bootstrap)."
  type        = string
}

variable "ecr_name_prefix" {
  description = "Tiền tố repository ECR (stack shared)."
  type        = string
  default     = "cai"
}

variable "initial_release" {
  description = "Git sha ban đầu của image backend và release FE (chỉ dùng khi tạo mới; deploy ghi đè)."
  type        = string

  validation {
    condition     = can(regex("^[0-9a-f]{7,40}$", var.initial_release))
    error_message = "initial_release phải là git sha."
  }
}

variable "cpu_architecture" {
  description = "Kiến trúc CPU của task Fargate (image build cho kiến trúc này)."
  type        = string
  default     = "X86_64"
}

# --- Mạng ---

variable "vpc_cidr" {
  description = "CIDR /16 của VPC."
  type        = string
}

variable "az_count" {
  description = "Số AZ."
  type        = number
}

variable "single_nat_gateway" {
  description = "Một NAT gateway chung."
  type        = bool
}

variable "enable_interface_endpoints" {
  description = "Tạo VPC endpoint interface cho API của AWS."
  type        = bool
}

variable "app_egress" {
  description = "Egress của task backend: tên → {protocol, from_port, to_port, cidr}."
  type = map(object({
    protocol  = string
    from_port = number
    to_port   = number
    cidr      = string
  }))
  default = {
    https = { protocol = "tcp", from_port = 443, to_port = 443, cidr = "0.0.0.0/0" }
    # PostgreSQL trong VPC (RDS) và gọi nội bộ qua Service Connect (MCP server).
    postgres = { protocol = "tcp", from_port = 5432, to_port = 5432, cidr = "10.0.0.0/8" }
    internal = { protocol = "tcp", from_port = 7000, to_port = 9000, cidr = "10.0.0.0/8" }
  }
}

# --- Database ---

variable "db_instance_class" {
  description = "Lớp instance RDS."
  type        = string
}

variable "db_allocated_storage_gb" {
  description = "Dung lượng ban đầu (GB)."
  type        = number
}

variable "db_max_allocated_storage_gb" {
  description = "Trần tự mở rộng (GB)."
  type        = number
}

variable "db_multi_az" {
  description = "Multi-AZ."
  type        = bool
}

variable "backup_retention_days" {
  description = "Cửa sổ PITR của RDS và thời gian giữ blob đã xóa trên S3 (ngày)."
  type        = number
}

variable "db_credentials_version" {
  description = "Tăng để xoay vòng mật khẩu role cai_app/cai_migrator/cai_connector."
  type        = number
  default     = 1
}

variable "deletion_protection" {
  description = "Chặn xóa RDS, ALB và giữ secret 30 ngày khi xóa."
  type        = bool
}

variable "force_destroy_buckets" {
  description = "Cho phép destroy xóa bucket còn object (chỉ staging, để dựng lại từ đầu)."
  type        = bool
  default     = false
}

# --- Ứng dụng ---

variable "api" {
  description = "Cỡ service api. `cpu_target_percent`: autoscale giữ CPU trung bình quanh mức này (mặc định 60)."
  type = object({
    cpu                = number
    memory             = number
    min_count          = number
    max_count          = number
    cpu_target_percent = optional(number, 60)
  })

  validation {
    condition     = var.api.cpu_target_percent >= 20 && var.api.cpu_target_percent <= 90
    error_message = "api.cpu_target_percent phải từ 20 tới 90."
  }
}

variable "worker" {
  description = <<-EOT
    Cỡ service worker. `processes` = số runner trong một task (CAI_WORKER_PROCESSES, Spec 104 §6): mỗi runner chạy một
    request tới điểm dừng đầu tiên, phần lớn thời gian chờ model, nên một task chạy nhiều runner; autoscale theo số việc
    đang chạy và claim được ngay so với task × processes.
  EOT
  type = object({
    cpu       = number
    memory    = number
    min_count = number
    max_count = number
    processes = optional(number, 1)
    capacity_provider_strategy = list(object({
      capacity_provider = string
      weight            = number
      base              = number
    }))
  })

  validation {
    condition     = var.worker.processes >= 1 && var.worker.processes <= 64 && floor(var.worker.processes) == var.worker.processes
    error_message = "worker.processes phải là số nguyên từ 1 tới 64."
  }
}

variable "connectors" {
  description = "MCP connector bật trong môi trường (danh mục ở connectors.tf): tên → số bản sao."
  type        = map(number)
  default = {
    "mcp-google"           = 1
    "mcp-meta"             = 1
    "mcp-tiktok"           = 1
    "mcp-google-marketing" = 1
    "mcp-web"              = 1
  }

  validation {
    condition     = alltrue([for name, count in var.connectors : contains(["mcp-google", "mcp-meta", "mcp-tiktok", "mcp-google-marketing", "mcp-web"], name) && count >= 1])
    error_message = "Tên connector phải có trong danh mục connectors.tf và số bản sao >= 1."
  }
}

variable "connector_environment" {
  description = <<-EOT
    Biến không bí mật thêm cho mọi connector (vd CAI_META_GRAPH_VERSION, CAI_GOOGLE_ADS_API_VERSION,
    CAI_TIKTOK_APP_AUDITED, CAI_YOUTUBE_API_AUDITED).
  EOT
  type        = map(string)
  default     = {}
}

variable "app_environment" {
  description = "Biến môi trường không bí mật thêm/ghi đè cho api và worker (vd CAI_SIGNUP_DAILY_LIMIT)."
  type        = map(string)
  default     = {}
}

variable "api_extra_policies" {
  description = "Policy IAM thêm cho role task api (step 4/5 khi cần): tên → JSON."
  type        = map(string)
  default     = {}
}

variable "worker_extra_policies" {
  description = "Policy IAM thêm cho role task worker (vd Bedrock của step 4): tên → JSON."
  type        = map(string)
  default     = {}
}

variable "agent_computer" {
  description = "Agent computer (step 5, Spec 170): task desktop chạy theo yêu cầu, AgentCore Browser."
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

  validation {
    condition     = contains(["ecs", "agentcore"], var.agent_computer.browser_backend)
    error_message = "agent_computer.browser_backend phải là \"ecs\" hoặc \"agentcore\"."
  }

  validation {
    condition = var.agent_computer.browser_backend != "agentcore" || (
      var.agent_computer.agentcore_browser_id != "" && var.agent_computer.egress_proxy != ""
    )
    error_message = "browser_backend = \"agentcore\" cần agentcore_browser_id và egress_proxy (host:port)."
  }
}

variable "code_sandbox" {
  description = "Sandbox chạy code của agent (Spec 124 §3): custom AgentCore Code Interpreter, VPC không egress."
  type = object({
    enabled                 = bool
    session_timeout_seconds = number
  })
  default = {
    enabled                 = true
    session_timeout_seconds = 3600
  }

  validation {
    condition     = var.code_sandbox.session_timeout_seconds >= 600 && var.code_sandbox.session_timeout_seconds <= 28800
    error_message = "code_sandbox.session_timeout_seconds phải từ 600 tới 28800 (giới hạn của AWS)."
  }
}

variable "enable_execute_command" {
  description = "Bật ECS Exec để gỡ lỗi (có log và KMS)."
  type        = bool
  default     = false
}

# --- Email ---

variable "email_sending_domain" {
  description = "Domain gửi email qua SES (null = tắt SES, email chỉ ghi log)."
  type        = string
  default     = null
}

variable "email_from_address" {
  description = "Địa chỉ From (mặc định cAI <no-reply@domain gửi>)."
  type        = string
  default     = null
}

# --- Biên ---

variable "waf_rate_limit_per_5_minutes" {
  description = "Trần request mỗi IP trong 5 phút."
  type        = number
  default     = 3000
}

variable "waf_auth_rate_limit_per_5_minutes" {
  description = "Trần request đăng nhập mỗi IP trong 5 phút."
  type        = number
  default     = 100
}

variable "content_security_policy" {
  description = "CSP gửi ở CloudFront (null = app tự đặt)."
  type        = string
  default     = null
}

# --- Vận hành ---

variable "alert_emails" {
  description = "Email nhận cảnh báo."
  type        = list(string)
}

variable "model_cost_hourly_alarm_usd" {
  description = "Ngưỡng cảnh báo chi phí model mỗi giờ (USD)."
  type        = number
  default     = 5
}

variable "log_retention_days" {
  description = "Số ngày giữ log ứng dụng."
  type        = number
}

variable "connector_secrets_version" {
  description = <<-EOT
    Tăng để sinh mới khóa state OAuth và token chia sẻ của mọi MCP connector; sau đó redeploy api, worker và connector
    (đăng nhập OAuth đang dở phải làm lại).
  EOT
  type        = number
  default     = 1
}

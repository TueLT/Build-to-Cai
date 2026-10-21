variable "name" {
  description = "Tên ứng dụng trong môi trường (api, worker, mcp-google, migrate...)."
  type        = string
}

variable "environment_name" {
  description = "Tên môi trường (cai-staging, cai-production)."
  type        = string
}

variable "account_id" {
  description = "Tài khoản AWS (điều kiện aws:SourceAccount của role task)."
  type        = string
}

variable "container_name" {
  description = "Tên container chính (workflow deploy thay image của container này)."
  type        = string
  default     = "app"
}

variable "image_repository" {
  description = "URL repository ECR (không kèm tag)."
  type        = string
}

variable "image_tag" {
  description = "Tag image hiện hành (git sha), đọc từ SSM của release."
  type        = string
}

variable "cpu_architecture" {
  description = "X86_64 hoặc ARM64 (image phải build cho kiến trúc này)."
  type        = string
  default     = "X86_64"

  validation {
    condition     = contains(["X86_64", "ARM64"], var.cpu_architecture)
    error_message = "cpu_architecture phải là X86_64 hoặc ARM64."
  }
}

variable "cpu" {
  description = "CPU của task (đơn vị Fargate: 256 = 0.25 vCPU)."
  type        = number
}

variable "memory" {
  description = "Bộ nhớ của task (MiB)."
  type        = number
}

variable "ephemeral_storage_gib" {
  description = "Dung lượng đĩa tạm của task (21–200 GiB)."
  type        = number
  default     = 21
}

variable "command" {
  description = "Lệnh của container (rỗng = CMD của image)."
  type        = list(string)
  default     = []
}

variable "run_as_user" {
  description = "User chạy container (null = USER của image)."
  type        = string
  default     = null
}

variable "environment" {
  description = "Biến môi trường không bí mật."
  type        = map(string)
  default     = {}
}

variable "secrets" {
  description = "Biến môi trường lấy từ Secrets Manager: tên → ARN (có thể kèm `:khóa-json::`)."
  type        = map(string)
  default     = {}
}

variable "secret_kms_key_arns" {
  description = "Khóa KMS của các secret được inject (execution role cần kms:Decrypt)."
  type        = list(string)
  default     = []
}

variable "container_port" {
  description = "Cổng HTTP của container (null = không mở cổng)."
  type        = number
  default     = null
}

variable "port_name" {
  description = "Tên port mapping (Service Connect)."
  type        = string
  default     = "http"
}

variable "health_check_command" {
  description = "Lệnh healthcheck của container (rỗng = không có)."
  type        = list(string)
  default     = []
}

variable "health_check_start_period_seconds" {
  description = "Thời gian khởi động trước khi tính healthcheck."
  type        = number
  default     = 60
}

variable "stop_timeout_seconds" {
  description = "Thời gian chờ sau SIGTERM trước khi SIGKILL (tối đa 120 trên Fargate)."
  type        = number
  default     = 30

  validation {
    condition     = var.stop_timeout_seconds >= 2 && var.stop_timeout_seconds <= 120
    error_message = "stop_timeout_seconds phải trong 2..120."
  }
}

variable "readonly_root_filesystem" {
  description = "Root filesystem chỉ đọc (ghi vào writable_paths)."
  type        = bool
  default     = true
}

variable "writable_paths" {
  description = "Thư mục ghi được (volume tạm của task)."
  type        = list(string)
  default     = ["/tmp"]
}

variable "otel_sidecar" {
  description = "Chạy ADOT collector cạnh app (OTLP → X-Ray/CloudWatch)."
  type        = bool
  default     = false
}

variable "otel_image" {
  description = "Image ADOT collector (ghim version)."
  type        = string
  default     = "public.ecr.aws/aws-observability/aws-otel-collector:v0.50.0"
}

variable "task_policies" {
  description = "Policy IAM thêm cho role task: tên → JSON."
  type        = map(string)
  default     = {}
}

variable "log_retention_days" {
  description = "Số ngày giữ log của app."
  type        = number
}

variable "ops_kms_key_arn" {
  description = "Khóa KMS của log group và ECS Exec."
  type        = string
}

variable "vpc_id" {
  description = "VPC của môi trường."
  type        = string
}

variable "subnet_ids" {
  description = "Subnet của task."
  type        = list(string)
}

variable "ingress_from_security_groups" {
  description = "Security group được gọi vào container_port: tên → id."
  type        = map(string)
  default     = {}
}

variable "egress_cidrs" {
  description = "Luật egress: tên → {protocol, from_port, to_port, cidr}."
  type = map(object({
    protocol  = string
    from_port = number
    to_port   = number
    cidr      = string
  }))
  default = {
    https = { protocol = "tcp", from_port = 443, to_port = 443, cidr = "0.0.0.0/0" }
  }
}

variable "create_service" {
  description = "Tạo ECS service (false = chỉ task definition, chạy bằng RunTask)."
  type        = bool
  default     = true
}

variable "cluster_arn" {
  description = "ARN cluster ECS."
  type        = string
}

variable "cluster_name" {
  description = "Tên cluster ECS (autoscaling)."
  type        = string
}

variable "desired_count" {
  description = "Số task ban đầu."
  type        = number
  default     = 1
}

variable "min_count" {
  description = "Số task tối thiểu khi autoscale."
  type        = number
  default     = 1
}

variable "max_count" {
  description = "Số task tối đa khi autoscale (bằng min_count = không autoscale)."
  type        = number
  default     = 1
}

variable "cpu_target_percent" {
  description = "Mức CPU trung bình mục tiêu của autoscaling."
  type        = number
  default     = 60
}

variable "queue_scaling" {
  description = <<-EOT
    Autoscale theo tải hàng đợi thay cho CPU (worker, Spec 104 §6): mức dùng = (metric `busy_metrics` cộng lại) /
    (số task đang chạy × `capacity_per_task`) × 100, giữ quanh `target_percent`. Metric lấy ở `namespace` với
    `dimensions`; số task đang chạy từ Container Insights. null = autoscale theo CPU.
  EOT
  type = object({
    namespace         = string
    dimensions        = map(string)
    busy_metrics      = list(string)
    capacity_per_task = number
    target_percent    = optional(number, 70)
  })
  default = null

  validation {
    condition     = var.queue_scaling == null || try(var.queue_scaling.capacity_per_task >= 1 && length(var.queue_scaling.busy_metrics) >= 1, false)
    error_message = "queue_scaling cần capacity_per_task >= 1 và ít nhất một metric."
  }
}

variable "deployment_minimum_healthy_percent" {
  description = "Tỉ lệ task khỏe tối thiểu khi deploy (100 = không gián đoạn)."
  type        = number
  default     = 100
}

variable "deployment_maximum_percent" {
  description = "Tỉ lệ task tối đa khi deploy (100 = dừng task cũ trước, cho app chỉ được chạy một bản)."
  type        = number
  default     = 200
}

variable "capacity_provider_strategy" {
  description = "Chiến lược capacity provider (FARGATE / FARGATE_SPOT)."
  type = list(object({
    capacity_provider = string
    weight            = number
    base              = number
  }))
  default = [{ capacity_provider = "FARGATE", weight = 1, base = 1 }]
}

variable "target_group_arn" {
  description = "Target group của ALB (null = không gắn ALB)."
  type        = string
  default     = null
}

variable "health_check_grace_period_seconds" {
  description = "Thời gian bỏ qua healthcheck của ALB sau khi task khởi động."
  type        = number
  default     = 60
}

variable "enable_execute_command" {
  description = "Cho phép ECS Exec vào container (gỡ lỗi, có log + KMS)."
  type        = bool
  default     = false
}

variable "service_connect_namespace_arn" {
  description = "Namespace Service Connect (null = không tham gia)."
  type        = string
  default     = null
}

variable "service_connect_dns_name" {
  description = "Tên DNS nội bộ của service khi làm server Service Connect (null = chỉ client)."
  type        = string
  default     = null
}

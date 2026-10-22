# Production (Spec 100 §5): 3 AZ, NAT mỗi AZ, VPC endpoint cho API của AWS, RDS Multi-AZ với PITR 35 ngày, chặn xóa,
# api tối thiểu 2 task, worker 2 task Fargate thường.

module "platform" {
  source = "../../modules/platform"

  environment               = "production"
  domain_name               = var.domain_name
  subject_alternative_names = var.subject_alternative_names
  route53_zone_id           = var.route53_zone_id
  wait_for_certificate      = var.wait_for_certificate
  github_repository         = var.github_repository
  github_oidc_provider_arn  = var.github_oidc_provider_arn
  initial_release           = var.initial_release

  vpc_cidr                   = "10.30.0.0/16"
  az_count                   = 3
  single_nat_gateway         = false
  enable_interface_endpoints = true

  db_instance_class           = var.db_instance_class
  db_allocated_storage_gb     = 100
  db_max_allocated_storage_gb = 1000
  db_multi_az                 = true
  backup_retention_days       = 35
  deletion_protection         = true
  force_destroy_buckets       = false

  # Check tải A7 (bước 9): khoảng 19 ms CPU mỗi request, tải A7 khoảng 155 request/giây = 3 vCPU; 8 task ở 50 % còn dư.
  api = {
    cpu                = 1024
    memory             = 2048
    min_count          = 2
    max_count          = 8
    cpu_target_percent = 50
  }

  worker = {
    cpu       = 2048
    memory    = 4096
    min_count = 2
    max_count = 4
    processes = 8
    capacity_provider_strategy = [
      { capacity_provider = "FARGATE", weight = 1, base = 2 },
    ]
  }

  connectors = {
    "mcp-google"           = 2
    "mcp-meta"             = 2
    "mcp-tiktok"           = 2
    "mcp-google-marketing" = 2
    "mcp-web"              = 2
  }

  connector_environment       = var.connector_environment
  app_environment             = var.app_environment
  agent_computer              = var.agent_computer
  email_sending_domain        = var.email_sending_domain
  email_from_address          = var.email_from_address
  alert_emails                = var.alert_emails
  model_cost_hourly_alarm_usd = var.model_cost_hourly_alarm_usd
  log_retention_days          = 365
  enable_execute_command      = false
}

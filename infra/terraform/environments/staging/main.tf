# Staging (Spec 100 §5): giống production về kiến trúc, nhỏ hơn và rẻ hơn — 2 AZ, một NAT, RDS một AZ, worker chạy
# Fargate Spot, dựng lại từ đầu được (bucket xóa được, RDS không chặn xóa).

module "platform" {
  source = "../../modules/platform"

  environment               = "staging"
  domain_name               = var.domain_name
  subject_alternative_names = var.subject_alternative_names
  route53_zone_id           = var.route53_zone_id
  wait_for_certificate      = var.wait_for_certificate
  github_repository         = var.github_repository
  github_oidc_provider_arn  = var.github_oidc_provider_arn
  initial_release           = var.initial_release

  vpc_cidr                   = "10.20.0.0/16"
  az_count                   = 2
  single_nat_gateway         = true
  enable_interface_endpoints = false

  db_instance_class           = "db.t4g.medium"
  db_allocated_storage_gb     = 20
  db_max_allocated_storage_gb = 100
  db_multi_az                 = false
  backup_retention_days       = 7
  deletion_protection         = false
  force_destroy_buckets       = true

  api = {
    cpu       = 512
    memory    = 1024
    min_count = 1
    max_count = 2
  }

  worker = {
    cpu       = 1024
    memory    = 2048
    min_count = 1
    max_count = 1
    processes = 4
    capacity_provider_strategy = [
      { capacity_provider = "FARGATE_SPOT", weight = 1, base = 0 },
    ]
  }

  connectors = {
    "mcp-google"           = 1
    "mcp-meta"             = 1
    "mcp-tiktok"           = 1
    "mcp-google-marketing" = 1
    "mcp-web"              = 1
  }

  connector_environment  = var.connector_environment
  app_environment        = var.app_environment
  agent_computer         = var.agent_computer
  email_sending_domain   = var.email_sending_domain
  email_from_address     = var.email_from_address
  alert_emails           = var.alert_emails
  log_retention_days     = 30
  enable_execute_command = true
}

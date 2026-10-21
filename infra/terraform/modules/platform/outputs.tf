output "app_url" {
  description = "URL của app."
  value       = "https://${var.domain_name}"
}

output "cloudfront_domain_name" {
  description = "Domain CloudFront: đích CNAME/ALIAS của domain app khi DNS ngoài Route 53."
  value       = module.edge.distribution_domain_name
}

output "dns_records_to_create" {
  description = "Bản ghi DNS owner tạo ở nhà đăng ký (khi route53_zone_id = null)."
  value = {
    certificate_validation = distinct(concat(module.loadbalancer.certificate_validation_records, module.edge.certificate_validation_records))
    app_alias              = { name = var.domain_name, type = "CNAME", value = module.edge.distribution_domain_name }
    email                  = length(module.email) > 0 ? module.email[0].dns_records : []
  }
}

output "deploy_role_arn" {
  description = "Role GitHub Actions của môi trường (biến repository AWS_DEPLOY_ROLE_ARN_<ENV>)."
  value       = module.deploy_role.arn
}

output "deploy_config" {
  description = "Giá trị workflow deploy cần (ghi vào GitHub environment variables)."
  value = {
    AWS_REGION            = local.region
    ECS_CLUSTER           = module.cluster.cluster_name
    ECS_SERVICES          = join(",", concat(["api", "worker"], keys(local.mcp_servers)))
    ECS_ADMIN_TASK        = module.admin.task_definition_family
    ECS_BOOTSTRAP_TASK    = module.db_bootstrap.task_definition_family
    ECS_TASK_SUBNETS      = join(",", module.network.app_subnet_ids)
    ECS_ADMIN_SG          = module.admin.security_group_id
    ECS_BOOTSTRAP_SG      = module.db_bootstrap.security_group_id
    RELEASE_PARAMETER     = aws_ssm_parameter.release["backend"].name
    WEB_RELEASE_PARAMETER = aws_ssm_parameter.release["web"].name
    WEB_BUCKET            = module.storage.web_bucket
    WEB_RELEASE_KVS_ARN   = module.edge.release_kvs_arn
    CLOUDFRONT_ID         = module.edge.distribution_id
    APP_URL               = "https://${var.domain_name}"
    DB_INSTANCE           = module.database.instance_identifier
    DB_SUBNET_GROUP       = module.database.subnet_group_name
    DB_PARAMETER_GROUP    = module.database.parameter_group_name
    DB_SECURITY_GROUP     = module.database.security_group_id
  }
}

output "app_secret_arn" {
  description = "Secret cấu hình của app (owner điền JSON)."
  value       = aws_secretsmanager_secret.app.arn
}

output "mcp_secret_arns" {
  description = "Secret của từng MCP connector (owner điền JSON: app id/secret của nhà cung cấp)."
  value       = { for key, secret in aws_secretsmanager_secret.mcp : key => secret.arn }
}

output "alerts_topic_arn" {
  description = "SNS topic cảnh báo."
  value       = module.monitoring.alerts_topic_arn
}

output "alarm_names" {
  description = "Tên cảnh báo (drill A6)."
  value       = module.monitoring.alarm_names
}

output "files_bucket" {
  description = "Bucket blob."
  value       = module.storage.files_bucket
}

output "nat_public_ips" {
  description = "IP ra internet (allowlist ở dịch vụ ngoài)."
  value       = module.network.nat_public_ips
}

output "envelope_kms_key_arn" {
  description = "Khóa envelope của app (CAI_KMS_KEY_ID)."
  value       = aws_kms_key.envelope.arn
}

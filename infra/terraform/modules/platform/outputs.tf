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
  description = "Giá trị workflow deploy cần; cũng nằm trong SSM `/<tên>/deploy-config` để workflow tự đọc."
  value       = local.deploy_config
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

output "code_sandbox_interpreter_id" {
  description = "Id của AgentCore Code Interpreter cho sandbox_run (null khi tắt)."
  value       = var.code_sandbox.enabled ? aws_bedrockagentcore_code_interpreter.sandbox[0].code_interpreter_id : null
}

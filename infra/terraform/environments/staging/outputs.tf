output "app_url" {
  description = "URL của app."
  value       = module.platform.app_url
}

output "cloudfront_domain_name" {
  description = "Đích CNAME của domain app khi DNS ngoài Route 53."
  value       = module.platform.cloudfront_domain_name
}

output "dns_records_to_create" {
  description = "Bản ghi DNS owner tạo ở nhà đăng ký."
  value       = module.platform.dns_records_to_create
}

output "deploy_role_arn" {
  description = "Role GitHub Actions của môi trường."
  value       = module.platform.deploy_role_arn
}

output "deploy_config" {
  description = "Biến của GitHub environment cho workflow deploy."
  value       = module.platform.deploy_config
}

output "app_secret_arn" {
  description = "Secret cấu hình app (owner điền)."
  value       = module.platform.app_secret_arn
}

output "mcp_secret_arns" {
  description = "Secret của MCP server (owner điền)."
  value       = module.platform.mcp_secret_arns
}

output "alarm_names" {
  description = "Cảnh báo (drill A6)."
  value       = module.platform.alarm_names
}

output "alerts_topic_arn" {
  description = "SNS topic cảnh báo."
  value       = module.platform.alerts_topic_arn
}

output "nat_public_ips" {
  description = "IP ra internet."
  value       = module.platform.nat_public_ips
}

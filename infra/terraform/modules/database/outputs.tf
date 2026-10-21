output "instance_identifier" {
  description = "Identifier của instance RDS."
  value       = aws_db_instance.this.identifier
}

output "instance_arn" {
  description = "ARN của instance RDS."
  value       = aws_db_instance.this.arn
}

output "address" {
  description = "Hostname của RDS."
  value       = aws_db_instance.this.address
}

output "port" {
  description = "Cổng PostgreSQL."
  value       = aws_db_instance.this.port
}

output "database_name" {
  description = "Tên database."
  value       = var.database_name
}

output "security_group_id" {
  description = "Security group của DB."
  value       = aws_security_group.db.id
}

output "subnet_group_name" {
  description = "DB subnet group (restore drill dùng lại)."
  value       = aws_db_subnet_group.this.name
}

output "parameter_group_name" {
  description = "Parameter group (restore drill dùng lại)."
  value       = aws_db_parameter_group.this.name
}

output "master_secret_arn" {
  description = "Secret master do RDS quản lý (chỉ task db-bootstrap đọc)."
  value       = aws_db_instance.this.master_user_secret[0].secret_arn
}

output "app_secret_arn" {
  description = "Secret của role cai_app (khóa `url` = CAI_DATABASE_URL của API/worker)."
  value       = aws_secretsmanager_secret.role["app"].arn
}

output "migrator_secret_arn" {
  description = "Secret của role cai_migrator (khóa `url` = CAI_DATABASE_URL của task migrate)."
  value       = aws_secretsmanager_secret.role["migrator"].arn
}

output "connector_secret_arn" {
  description = "Secret của role cai_connector (khóa `url` = CAI_CONNECTOR_LEDGER_DSN của MCP connector)."
  value       = aws_secretsmanager_secret.role["connector"].arn
}

output "connector_database_name" {
  description = "Database riêng của các MCP connector."
  value       = var.connector_database_name
}

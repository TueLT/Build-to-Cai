output "data_key_arn" {
  description = "Khóa dữ liệu: RDS, S3 file, snapshot."
  value       = aws_kms_key.data.arn
}

output "secrets_key_arn" {
  description = "Khóa của Secrets Manager."
  value       = aws_kms_key.secrets.arn
}

output "ops_key_arn" {
  description = "Khóa vận hành: CloudWatch Logs, SNS, ECS Exec."
  value       = aws_kms_key.ops.arn
}

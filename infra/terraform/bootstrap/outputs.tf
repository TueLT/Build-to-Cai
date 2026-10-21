output "state_bucket" {
  description = "Bucket state của mọi stack (backend `bucket`)."
  value       = aws_s3_bucket.state.id
}

output "state_kms_key_arn" {
  description = "Khóa KMS của state (backend `kms_key_id`)."
  value       = aws_kms_key.bootstrap.arn
}

output "github_oidc_provider_arn" {
  description = "OIDC provider của GitHub Actions; biến `github_oidc_provider_arn` của stack shared và môi trường."
  value       = aws_iam_openid_connect_provider.github.arn
}

output "cloudtrail_log_group" {
  description = "Log group CloudTrail (truy vết thao tác trên tài khoản)."
  value       = aws_cloudwatch_log_group.trail.name
}

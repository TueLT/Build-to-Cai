output "repository_urls" {
  description = "Tên → URL repository."
  value       = { for key, repo in aws_ecr_repository.this : key => repo.repository_url }
}

output "repository_arns" {
  description = "Tên → ARN repository."
  value       = { for key, repo in aws_ecr_repository.this : key => repo.arn }
}

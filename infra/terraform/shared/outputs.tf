output "repository_urls" {
  description = "Repository ECR."
  value       = module.ecr.repository_urls
}

output "build_role_arn" {
  description = "Role build (biến repository AWS_BUILD_ROLE_ARN)."
  value       = module.build_role.arn
}

output "cost_alerts_topic_arn" {
  description = "SNS topic cảnh báo chi phí."
  value       = aws_sns_topic.cost.arn
}

output "arn" {
  description = "ARN role (biến AWS_*_ROLE_ARN của repository GitHub)."
  value       = aws_iam_role.this.arn
}

output "name" {
  description = "Tên role."
  value       = aws_iam_role.this.name
}

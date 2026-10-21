output "arn" {
  description = "ARN của ALB (VPC origin của CloudFront)."
  value       = aws_lb.this.arn
}

output "arn_suffix" {
  description = "Hậu tố ARN (dimension CloudWatch)."
  value       = aws_lb.this.arn_suffix
}

output "dns_name" {
  description = "DNS nội bộ của ALB."
  value       = aws_lb.this.dns_name
}

output "security_group_id" {
  description = "Security group của ALB."
  value       = aws_security_group.alb.id
}

output "target_group_arns" {
  description = "Tên → ARN target group."
  value       = { for key, group in aws_lb_target_group.this : key => group.arn }
}

output "target_group_arn_suffixes" {
  description = "Tên → hậu tố ARN target group (dimension CloudWatch)."
  value       = { for key, group in aws_lb_target_group.this : key => group.arn_suffix }
}

output "certificate_validation_records" {
  description = "Bản ghi CNAME owner thêm ở DNS nếu không dùng Route 53."
  value = [for option in aws_acm_certificate.this.domain_validation_options : {
    name  = option.resource_record_name
    type  = option.resource_record_type
    value = option.resource_record_value
  }]
}

output "distribution_id" {
  description = "Id distribution CloudFront (invalidation)."
  value       = aws_cloudfront_distribution.this.id
}

output "distribution_arn" {
  description = "ARN distribution."
  value       = aws_cloudfront_distribution.this.arn
}

output "distribution_domain_name" {
  description = "Domain *.cloudfront.net (CNAME/ALIAS của domain app)."
  value       = aws_cloudfront_distribution.this.domain_name
}

output "vpc_origin_id" {
  description = "Id VPC origin của ALB."
  value       = aws_cloudfront_vpc_origin.api.id
}

output "release_kvs_arn" {
  description = "KeyValueStore giữ release FE hiện hành."
  value       = aws_cloudfront_key_value_store.release.arn
}

output "web_acl_arn" {
  description = "Web ACL của WAF."
  value       = aws_wafv2_web_acl.this.arn
}

output "web_acl_name" {
  description = "Tên web ACL (dimension CloudWatch)."
  value       = aws_wafv2_web_acl.this.name
}

output "certificate_validation_records" {
  description = "Bản ghi CNAME xác thực chứng chỉ us-east-1 (khi không dùng Route 53)."
  value = [for option in aws_acm_certificate.this.domain_validation_options : {
    name  = option.resource_record_name
    type  = option.resource_record_type
    value = option.resource_record_value
  }]
}

output "files_bucket" {
  description = "Bucket blob file (CAI_BLOB_S3_BUCKET)."
  value       = aws_s3_bucket.files.id
}

output "files_bucket_arn" {
  description = "ARN bucket blob file."
  value       = aws_s3_bucket.files.arn
}

output "web_bucket" {
  description = "Bucket bản build FE."
  value       = aws_s3_bucket.web.id
}

output "web_bucket_arn" {
  description = "ARN bucket web."
  value       = aws_s3_bucket.web.arn
}

output "web_bucket_regional_domain_name" {
  description = "Domain regional của bucket web (origin CloudFront)."
  value       = aws_s3_bucket.web.bucket_regional_domain_name
}

output "logs_bucket" {
  description = "Bucket access log."
  value       = aws_s3_bucket.logs.id
}

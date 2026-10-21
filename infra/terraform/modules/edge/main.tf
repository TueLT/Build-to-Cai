# CloudFront + WAF trước web và API (Spec 100 §3.5).
# - `/api/*`, `/oauth/*` → ALB nội bộ qua VPC origin (không cache, chuyển mọi header kể cả Host, SSE đi thẳng).
# - Mặc định → bucket web qua OAC. CloudFront Function đọc release hiện hành từ KeyValueStore (`release` → git sha) và
#   viết lại đường dẫn thành `releases/<sha>/...`; route của SPA (không có đuôi file) → `index.html`. Deploy = upload
#   release mới rồi đổi khóa `release`; rollback = đổi khóa về sha cũ (tức thì, không cần invalidation asset).
# - WAF (scope CLOUDFRONT, us-east-1): rule quản lý của AWS + giới hạn tốc độ theo IP, log sang CloudWatch.
# Tài nguyên toàn cầu của CloudFront/WAF/ACM nằm ở us-east-1 (đối số `region`).

data "aws_caller_identity" "current" {}

locals {
  global_region = "us-east-1"
  account_id    = data.aws_caller_identity.current.account_id
  web_origin    = "web"
  api_origin    = "api"
  api_paths     = ["/api/*", "/oauth/*"]
}

# --- Chứng chỉ của CloudFront (us-east-1) ---

resource "aws_acm_certificate" "this" {
  region                    = local.global_region
  domain_name               = var.domain_name
  subject_alternative_names = var.subject_alternative_names
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "validation" {
  for_each = var.route53_zone_id == null ? {} : {
    for option in aws_acm_certificate.this.domain_validation_options : option.domain_name => option
  }
  zone_id         = var.route53_zone_id
  name            = each.value.resource_record_name
  type            = each.value.resource_record_type
  records         = [each.value.resource_record_value]
  ttl             = 300
  allow_overwrite = true
}

resource "aws_acm_certificate_validation" "this" {
  count                   = var.wait_for_certificate ? 1 : 0
  region                  = local.global_region
  certificate_arn         = aws_acm_certificate.this.arn
  validation_record_fqdns = var.route53_zone_id == null ? null : [for record in aws_route53_record.validation : record.fqdn]
}

# --- Khóa KMS cho log ở us-east-1 (log WAF, log truy cập CloudFront) ---

data "aws_iam_policy_document" "edge_logs_key" {
  #checkov:skip=CKV_AWS_111:Key policy: "*" là chính khóa này; quyền quản trị cho root của tài khoản theo mặc định của AWS KMS.
  #checkov:skip=CKV_AWS_356:Key policy: "*" là chính khóa này (resource của key policy luôn là "*").
  #checkov:skip=CKV_AWS_109:Key policy: root của tài khoản giữ quyền quản trị để IAM policy có hiệu lực và khóa không bị khóa chết.
  statement {
    sid       = "AccountAdmin"
    actions   = ["kms:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${local.account_id}:root"]
    }
  }

  statement {
    sid       = "CloudWatchLogs"
    actions   = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["logs.${local.global_region}.amazonaws.com"]
    }
    condition {
      test     = "ArnLike"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = ["arn:aws:logs:${local.global_region}:${local.account_id}:log-group:*"]
    }
  }
}

resource "aws_kms_key" "edge_logs" {
  region                  = local.global_region
  description             = "${var.name}: WAF and CloudFront logs"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.edge_logs_key.json
}

# --- WAF ---

resource "aws_cloudwatch_log_group" "waf" {
  region            = local.global_region
  name              = "aws-waf-logs-${var.name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.edge_logs.arn
}

resource "aws_wafv2_web_acl" "this" {
  region      = local.global_region
  name        = var.name
  description = "cAI edge protection"
  scope       = "CLOUDFRONT"

  default_action {
    allow {}
  }

  # Giới hạn tốc độ theo IP cho toàn site (chống quét, brute force thô).
  rule {
    name     = "rate-limit-per-ip"
    priority = 1

    action {
      block {}
    }

    statement {
      rate_based_statement {
        limit                 = var.rate_limit_per_5_minutes
        aggregate_key_type    = "IP"
        evaluation_window_sec = 300
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-rate-limit"
      sampled_requests_enabled   = true
    }
  }

  # Đăng nhập và đăng ký: trần thấp hơn nhiều (Spec 098 đã giới hạn số org mỗi ngày ở app).
  rule {
    name     = "rate-limit-auth"
    priority = 2

    action {
      block {}
    }

    statement {
      rate_based_statement {
        limit                 = var.auth_rate_limit_per_5_minutes
        aggregate_key_type    = "IP"
        evaluation_window_sec = 300

        scope_down_statement {
          byte_match_statement {
            search_string         = "/api/v1/auth/"
            positional_constraint = "STARTS_WITH"
            field_to_match {
              uri_path {}
            }
            text_transformation {
              priority = 0
              type     = "LOWERCASE"
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-rate-limit-auth"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "aws-ip-reputation"
    priority = 10

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesAmazonIpReputationList"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-ip-reputation"
      sampled_requests_enabled   = true
    }
  }

  # Bộ luật chung. Thân request lớn là hợp lệ (tải file tới 20 MB, Spec 026; tin nhắn dài) nên luật kích thước thân
  # chỉ đếm; luật XSS trên thân chỉ đếm vì người dùng gửi HTML (artifact, Spec 068) một cách hợp lệ.
  rule {
    name     = "aws-common"
    priority = 20

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesCommonRuleSet"

        rule_action_override {
          name = "SizeRestrictions_BODY"
          action_to_use {
            count {}
          }
        }

        rule_action_override {
          name = "CrossSiteScripting_BODY"
          action_to_use {
            count {}
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-common"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "aws-known-bad-inputs"
    priority = 30

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesKnownBadInputsRuleSet"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-known-bad-inputs"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "aws-sqli"
    priority = 40

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesSQLiRuleSet"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-sqli"
      sampled_requests_enabled   = true
    }
  }

  # IP ẩn danh (VPN/hosting): chỉ đếm — người dùng thật ở VN hay dùng VPN.
  rule {
    name     = "aws-anonymous-ip"
    priority = 50

    override_action {
      count {}
    }

    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesAnonymousIpList"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-anonymous-ip"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = var.name
    sampled_requests_enabled   = true
  }
}

resource "aws_wafv2_web_acl_logging_configuration" "this" {
  region                  = local.global_region
  log_destination_configs = [aws_cloudwatch_log_group.waf.arn]
  resource_arn            = aws_wafv2_web_acl.this.arn

  # Không ghi cookie phiên và header xác thực vào log.
  redacted_fields {
    single_header {
      name = "cookie"
    }
  }

  redacted_fields {
    single_header {
      name = "authorization"
    }
  }
}

# --- Origin ---

resource "aws_cloudfront_origin_access_control" "web" {
  name                              = "${var.name}-web"
  description                       = "cAI web bucket"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_vpc_origin" "api" {
  vpc_origin_endpoint_config {
    name                   = "${var.name}-api"
    arn                    = var.alb_arn
    http_port              = 80
    https_port             = 443
    origin_protocol_policy = "https-only"

    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }
}

# --- Release hiện hành + định tuyến SPA ---

resource "aws_cloudfront_key_value_store" "release" {
  name    = "${var.name}-release"
  comment = "Current web release (git sha) served by ${var.name}"
}

resource "aws_cloudfrontkeyvaluestore_key" "release" {
  key_value_store_arn = aws_cloudfront_key_value_store.release.arn
  key                 = "release"
  value               = var.initial_web_release

  lifecycle {
    # Workflow deploy đổi khóa này; Terraform chỉ đặt giá trị ban đầu.
    ignore_changes = [value]
  }
}

resource "aws_cloudfront_function" "web_router" {
  name    = "${var.name}-web-router"
  runtime = "cloudfront-js-2.0"
  comment = "Serve the current release prefix and route SPA paths to index.html"
  publish = true
  code    = file("${path.module}/web-router.js")

  key_value_store_associations = [aws_cloudfront_key_value_store.release.arn]
}

# --- Header bảo mật ---

resource "aws_cloudfront_response_headers_policy" "security" {
  #checkov:skip=CKV_AWS_259:HSTS có max-age 2 năm, includeSubDomains, override; `preload` chỉ có nghĩa với apex domain và là cam kết một chiều, owner tự quyết.
  name = "${var.name}-security-headers"

  security_headers_config {
    strict_transport_security {
      access_control_max_age_sec = 63072000
      include_subdomains         = true
      preload                    = false
      override                   = true
    }

    content_type_options {
      override = true
    }

    frame_options {
      frame_option = "SAMEORIGIN"
      override     = false
    }

    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = false
    }

    dynamic "content_security_policy" {
      for_each = var.content_security_policy == null ? [] : [1]
      content {
        content_security_policy = var.content_security_policy
        override                = false
      }
    }
  }

  # Micro chỉ cho chính app (đọc chính tả, Spec 140); camera, vị trí, thanh toán tắt.
  custom_headers_config {
    items {
      header   = "Permissions-Policy"
      value    = "camera=(), microphone=(self), geolocation=(), payment=()"
      override = false
    }
  }
}

data "aws_cloudfront_cache_policy" "optimized" {
  name = "Managed-CachingOptimized"
}

data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "all_viewer" {
  name = "Managed-AllViewer"
}

# --- Distribution ---

resource "aws_cloudfront_distribution" "this" {
  #checkov:skip=CKV_AWS_305:CloudFront Function web-router viết lại mọi đường dẫn không phải asset (kể cả "/") về releases/<sha>/index.html.
  #checkov:skip=CKV_AWS_86:Log truy cập dùng CloudFront standard logging v2 (aws_cloudwatch_log_delivery bên dưới).
  #checkov:skip=CKV_AWS_310:Origin failover không áp dụng: một origin web (S3) và một origin API (ALB) cho hai đường dẫn khác nhau.
  #checkov:skip=CKV_AWS_374:Không chặn theo quốc gia; dịch vụ mở cho khách hàng ở mọi nơi.
  #checkov:skip=CKV2_AWS_47:AWSManagedRulesKnownBadInputsRuleSet (gồm Log4j) đã bật trong web ACL.
  enabled             = true
  is_ipv6_enabled     = true
  http_version        = "http2and3"
  comment             = var.name
  aliases             = concat([var.domain_name], var.subject_alternative_names)
  price_class         = var.price_class
  web_acl_id          = aws_wafv2_web_acl.this.arn
  default_root_object = ""

  origin {
    origin_id                = local.web_origin
    domain_name              = var.web_bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.web.id
  }

  origin {
    origin_id   = local.api_origin
    domain_name = var.alb_dns_name

    vpc_origin_config {
      vpc_origin_id            = aws_cloudfront_vpc_origin.api.id
      origin_read_timeout      = 60
      origin_keepalive_timeout = 60
    }
  }

  default_cache_behavior {
    target_origin_id           = local.web_origin
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.web_router.arn
    }
  }

  dynamic "ordered_cache_behavior" {
    for_each = local.api_paths
    content {
      path_pattern               = ordered_cache_behavior.value
      target_origin_id           = local.api_origin
      viewer_protocol_policy     = "https-only"
      allowed_methods            = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
      cached_methods             = ["GET", "HEAD"]
      compress                   = false
      cache_policy_id            = data.aws_cloudfront_cache_policy.disabled.id
      origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.all_viewer.id
      response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    acm_certificate_arn      = var.wait_for_certificate ? aws_acm_certificate_validation.this[0].certificate_arn : aws_acm_certificate.this.arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }
}

# Bucket web chỉ cho distribution này đọc (OAC).
data "aws_iam_policy_document" "web_bucket" {
  statement {
    sid       = "CloudFrontRead"
    actions   = ["s3:GetObject"]
    resources = ["${var.web_bucket_arn}/*"]
    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.this.arn]
    }
  }

  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [var.web_bucket_arn, "${var.web_bucket_arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "web" {
  bucket = var.web_bucket_name
  policy = data.aws_iam_policy_document.web_bucket.json
}

# --- Log truy cập CloudFront (standard logging v2 → CloudWatch Logs, us-east-1) ---

resource "aws_cloudwatch_log_group" "access" {
  region            = local.global_region
  name              = "/cai/${var.name}/cloudfront-access"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.edge_logs.arn
}

resource "aws_cloudwatch_log_delivery_source" "access" {
  region       = local.global_region
  name         = "${var.name}-cloudfront"
  log_type     = "ACCESS_LOGS"
  resource_arn = aws_cloudfront_distribution.this.arn
}

resource "aws_cloudwatch_log_delivery_destination" "access" {
  region = local.global_region
  name   = "${var.name}-cloudfront"

  delivery_destination_configuration {
    destination_resource_arn = aws_cloudwatch_log_group.access.arn
  }
}

resource "aws_cloudwatch_log_delivery" "access" {
  region                   = local.global_region
  delivery_source_name     = aws_cloudwatch_log_delivery_source.access.name
  delivery_destination_arn = aws_cloudwatch_log_delivery_destination.access.arn
}

# --- DNS (khi domain ở Route 53) ---

resource "aws_route53_record" "alias" {
  for_each = var.route53_zone_id == null ? toset([]) : toset(concat([var.domain_name], var.subject_alternative_names))
  zone_id  = var.route53_zone_id
  name     = each.key
  type     = "A"

  alias {
    name                   = aws_cloudfront_distribution.this.domain_name
    zone_id                = aws_cloudfront_distribution.this.hosted_zone_id
    evaluate_target_health = false
  }
}

resource "aws_route53_record" "alias_ipv6" {
  for_each = var.route53_zone_id == null ? toset([]) : toset(concat([var.domain_name], var.subject_alternative_names))
  zone_id  = var.route53_zone_id
  name     = each.key
  type     = "AAAA"

  alias {
    name                   = aws_cloudfront_distribution.this.domain_name
    zone_id                = aws_cloudfront_distribution.this.hosted_zone_id
    evaluate_target_health = false
  }
}

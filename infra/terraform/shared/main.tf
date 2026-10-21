# Tài nguyên dùng chung của tài khoản (Spec 100 §4): ECR, role build của GitHub Actions, ngân sách và phát hiện chi
# phí bất thường. Apply sau bootstrap, trước các môi trường.

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
}

data "aws_iam_policy_document" "ecr_key" {
  #checkov:skip=CKV_AWS_111:Key policy: "*" là chính khóa này; quyền quản trị cho root của tài khoản theo mặc định của AWS KMS.
  #checkov:skip=CKV_AWS_356:Key policy: "*" là chính khóa này (resource của key policy luôn là "*").
  #checkov:skip=CKV_AWS_109:Key policy: root của tài khoản giữ quyền quản trị để IAM policy có hiệu lực và khóa không bị khóa chết.
  statement {
    sid       = "AccountAdmin"
    actions   = ["kms:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["arn:${local.partition}:iam::${local.account_id}:root"]
    }
  }
}

resource "aws_kms_key" "ecr" {
  description             = "cAI: ECR images"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.ecr_key.json
}

resource "aws_kms_alias" "ecr" {
  name          = "alias/${var.name_prefix}-ecr"
  target_key_id = aws_kms_key.ecr.key_id
}

module "ecr" {
  source           = "../modules/ecr"
  name_prefix      = var.name_prefix
  repositories     = var.repositories
  kms_key_arn      = aws_kms_key.ecr.arn
  pull_account_ids = var.pull_account_ids
}

# --- Role build: workflow trên nhánh main đẩy image lên ECR ---

data "aws_iam_policy_document" "build" {
  statement {
    sid       = "Login"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid = "Push"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:DescribeImages",
      "ecr:DescribeImageScanFindings",
      "ecr:GetDownloadUrlForLayer",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart",
    ]
    resources = values(module.ecr.repository_arns)
  }

  statement {
    sid       = "EncryptLayers"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [aws_kms_key.ecr.arn]
  }
}

module "build_role" {
  source            = "../modules/github_role"
  name              = "${var.name_prefix}-github-build"
  description       = "GitHub Actions builds and pushes cAI images from main"
  oidc_provider_arn = var.github_oidc_provider_arn
  subjects          = ["repo:${var.github_repository}:ref:refs/heads/main"]
  policies          = { push = data.aws_iam_policy_document.build.json }
}

# --- Chi phí ---

data "aws_iam_policy_document" "cost_key" {
  source_policy_documents = [data.aws_iam_policy_document.ecr_key.json]

  statement {
    sid       = "CostPublishers"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey*"]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["budgets.amazonaws.com", "costalerts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_kms_key" "cost" {
  description             = "cAI: cost alert topic"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.cost_key.json
}

resource "aws_sns_topic" "cost" {
  name              = "${var.name_prefix}-cost-alerts"
  kms_master_key_id = aws_kms_key.cost.arn
}

data "aws_iam_policy_document" "cost_topic" {
  statement {
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.cost.arn]
    principals {
      type        = "Service"
      identifiers = ["budgets.amazonaws.com", "costalerts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "cost" {
  arn    = aws_sns_topic.cost.arn
  policy = data.aws_iam_policy_document.cost_topic.json
}

resource "aws_sns_topic_subscription" "cost_email" {
  for_each  = toset(var.alert_emails)
  topic_arn = aws_sns_topic.cost.arn
  protocol  = "email"
  endpoint  = each.value
}

# Tag `Environment` dùng để tách chi phí staging/production (cần bật cost allocation tag).
resource "aws_ce_cost_allocation_tag" "environment" {
  tag_key = "Environment"
  status  = "Active"
}

resource "aws_budgets_budget" "account" {
  name         = "${var.name_prefix}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = { for threshold in [50, 80, 100] : tostring(threshold) => threshold }
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = var.alert_emails
      subscriber_sns_topic_arns  = [aws_sns_topic.cost.arn]
    }
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = var.alert_emails
    subscriber_sns_topic_arns  = [aws_sns_topic.cost.arn]
  }
}

resource "aws_budgets_budget" "environment" {
  for_each     = var.environment_budgets_usd
  name         = "${var.name_prefix}-${each.key}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(each.value)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:Environment$${each.key}"]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = var.alert_emails
    subscriber_sns_topic_arns  = [aws_sns_topic.cost.arn]
  }
}

resource "aws_ce_anomaly_monitor" "services" {
  name              = "${var.name_prefix}-services"
  monitor_type      = "DIMENSIONAL"
  monitor_dimension = "SERVICE"
}

resource "aws_ce_anomaly_subscription" "services" {
  name             = "${var.name_prefix}-anomalies"
  frequency        = "IMMEDIATE"
  monitor_arn_list = [aws_ce_anomaly_monitor.services.arn]

  subscriber {
    type    = "SNS"
    address = aws_sns_topic.cost.arn
  }

  threshold_expression {
    dimension {
      key           = "ANOMALY_TOTAL_IMPACT_ABSOLUTE"
      match_options = ["GREATER_THAN_OR_EQUAL"]
      values        = [tostring(var.anomaly_threshold_usd)]
    }
  }

  depends_on = [aws_sns_topic_policy.cost]
}

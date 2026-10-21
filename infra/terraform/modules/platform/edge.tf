# CloudFront + WAF, cảnh báo, role deploy của GitHub Actions.

module "edge" {
  source                          = "../edge"
  name                            = local.name
  domain_name                     = var.domain_name
  subject_alternative_names       = var.subject_alternative_names
  route53_zone_id                 = var.route53_zone_id
  wait_for_certificate            = var.wait_for_certificate
  alb_arn                         = module.loadbalancer.arn
  alb_dns_name                    = module.loadbalancer.dns_name
  web_bucket_name                 = module.storage.web_bucket
  web_bucket_arn                  = module.storage.web_bucket_arn
  web_bucket_regional_domain_name = module.storage.web_bucket_regional_domain_name
  initial_web_release             = var.initial_release
  rate_limit_per_5_minutes        = var.waf_rate_limit_per_5_minutes
  auth_rate_limit_per_5_minutes   = var.waf_auth_rate_limit_per_5_minutes
  content_security_policy         = var.content_security_policy
  log_retention_days              = var.log_retention_days
}

# Chỉ CloudFront (security group do CloudFront tạo cho VPC origin) vào được ALB.
data "aws_security_group" "cloudfront_vpc_origin" {
  vpc_id = module.network.vpc_id

  filter {
    name   = "group-name"
    values = ["CloudFront-VPCOrigins-Service-SG"]
  }

  depends_on = [module.edge]
}

resource "aws_vpc_security_group_ingress_rule" "alb_from_cloudfront" {
  security_group_id            = module.loadbalancer.security_group_id
  description                  = "HTTPS from CloudFront VPC origin"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  referenced_security_group_id = data.aws_security_group.cloudfront_vpc_origin.id
}

# --- Cảnh báo ---

module "monitoring" {
  source          = "../monitoring"
  name            = local.name
  environment     = var.environment
  account_id      = local.account_id
  region          = local.region
  ops_kms_key_arn = module.kms.ops_key_arn
  alert_emails    = var.alert_emails
  app_log_groups = {
    api    = module.api.log_group_name
    worker = module.worker.log_group_name
  }
  alb_arn_suffix              = module.loadbalancer.arn_suffix
  api_target_group_arn_suffix = module.loadbalancer.target_group_arn_suffixes["api"]
  cluster_name                = module.cluster.cluster_name
  worker_service_name         = module.worker.service_name
  service_names               = concat(["api", "worker"], keys(local.mcp_servers))
  db_instance_identifier      = module.database.instance_identifier
  ses_enabled                 = local.email_on
  model_cost_hourly_usd       = var.model_cost_hourly_alarm_usd
}

# --- Role deploy của GitHub Actions (environment GitHub cùng tên) ---

locals {
  task_role_arns = concat(
    [module.api.task_role_arn, module.api.execution_role_arn],
    [module.worker.task_role_arn, module.worker.execution_role_arn],
    [module.admin.task_role_arn, module.admin.execution_role_arn],
    [module.db_bootstrap.task_role_arn, module.db_bootstrap.execution_role_arn],
    flatten([for key, server in module.mcp : [server.task_role_arn, server.execution_role_arn]]),
  )
  service_arns = [for service in concat(["api", "worker"], keys(local.mcp_servers)) :
  "arn:${local.partition}:ecs:${local.region}:${local.account_id}:service/${local.name}/${service}"]
  one_off_families = [module.admin.task_definition_family, module.db_bootstrap.task_definition_family]
}

data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "TaskDefinitions"
    actions   = ["ecs:RegisterTaskDefinition", "ecs:DescribeTaskDefinition", "ecs:ListTaskDefinitions"]
    resources = ["*"]
  }

  # Revision mới mang lại tag của revision trước (DescribeTaskDefinition include=TAGS, RegisterTaskDefinition tags).
  statement {
    sid       = "TaskDefinitionTags"
    actions   = ["ecs:ListTagsForResource", "ecs:TagResource"]
    resources = ["arn:${local.partition}:ecs:${local.region}:${local.account_id}:task-definition/${local.name}-*"]
  }

  statement {
    sid       = "Services"
    actions   = ["ecs:UpdateService", "ecs:DescribeServices"]
    resources = local.service_arns
  }

  statement {
    sid       = "OneOffTasks"
    actions   = ["ecs:RunTask"]
    resources = [for family in local.one_off_families : "arn:${local.partition}:ecs:${local.region}:${local.account_id}:task-definition/${family}:*"]
    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [module.cluster.cluster_arn]
    }
  }

  statement {
    sid       = "WatchTasks"
    actions   = ["ecs:DescribeTasks", "ecs:ListTasks", "ecs:StopTask", "ecs:TagResource"]
    resources = ["*"]
    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [module.cluster.cluster_arn]
    }
  }

  statement {
    sid       = "PassTaskRoles"
    actions   = ["iam:PassRole"]
    resources = local.task_role_arns
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com"]
    }
  }

  statement {
    sid       = "ReleasePointer"
    actions   = ["ssm:GetParameter", "ssm:PutParameter", "ssm:GetParameterHistory"]
    resources = [for parameter in aws_ssm_parameter.release : parameter.arn]
  }

  statement {
    sid       = "DeployConfig"
    actions   = ["ssm:GetParameter"]
    resources = [aws_ssm_parameter.deploy_config.arn]
  }

  statement {
    sid       = "ImagesExist"
    actions   = ["ecr:DescribeImages"]
    resources = [for repo in data.aws_ecr_repository.this : repo.arn]
  }

  # Bản build web (image scratch, Spec 104 §2): workflow kéo về rồi đưa lên bucket web.
  statement {
    sid       = "WebBundleLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid       = "WebBundlePull"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = [data.aws_ecr_repository.this["web"].arn]
  }

  statement {
    sid       = "WebUpload"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:ListBucket"]
    resources = [module.storage.web_bucket_arn, "${module.storage.web_bucket_arn}/releases/*"]
  }

  statement {
    sid       = "WebRelease"
    actions   = ["cloudfront-keyvaluestore:DescribeKeyValueStore", "cloudfront-keyvaluestore:GetKey", "cloudfront-keyvaluestore:PutKey"]
    resources = [module.edge.release_kvs_arn]
  }

  statement {
    sid       = "WebInvalidate"
    actions   = ["cloudfront:CreateInvalidation", "cloudfront:GetInvalidation"]
    resources = [module.edge.distribution_arn]
  }

  statement {
    sid     = "TaskLogs"
    actions = ["logs:GetLogEvents", "logs:FilterLogEvents"]
    resources = [
      "arn:${local.partition}:logs:${local.region}:${local.account_id}:log-group:${module.admin.log_group_name}:*",
      "arn:${local.partition}:logs:${local.region}:${local.account_id}:log-group:${module.db_bootstrap.log_group_name}:*",
    ]
  }

  # Restore drill (Spec 104 §4): khôi phục PITR sang instance mới tên `<env>-drill-*`, đo RPO/RTO, rồi xóa.
  statement {
    sid     = "RestoreDrillSource"
    actions = ["rds:RestoreDBInstanceToPointInTime", "rds:DescribeDBInstances", "rds:DescribeDBInstanceAutomatedBackups"]
    resources = [
      module.database.instance_arn,
      "arn:${local.partition}:rds:${local.region}:${local.account_id}:subgrp:${module.database.subnet_group_name}",
      "arn:${local.partition}:rds:${local.region}:${local.account_id}:pg:${module.database.parameter_group_name}",
      "arn:${local.partition}:rds:${local.region}:${local.account_id}:auto-backup:*",
    ]
  }

  statement {
    sid       = "RestoreDrillTarget"
    actions   = ["rds:RestoreDBInstanceToPointInTime", "rds:DescribeDBInstances", "rds:DeleteDBInstance", "rds:AddTagsToResource"]
    resources = ["arn:${local.partition}:rds:${local.region}:${local.account_id}:db:${local.name}-drill-*"]
  }

  statement {
    sid       = "RestoreDrillEncryption"
    actions   = ["kms:CreateGrant", "kms:DescribeKey", "kms:Decrypt", "kms:GenerateDataKey*"]
    resources = [module.kms.data_key_arn]
  }

  statement {
    sid       = "RestoreDrillNetwork"
    actions   = ["ec2:DescribeSecurityGroups", "ec2:DescribeSubnets", "ec2:DescribeVpcs", "ec2:DescribeAvailabilityZones"]
    resources = ["*"]
  }
}

module "deploy_role" {
  source            = "../github_role"
  name              = "${local.name}-github-deploy"
  description       = "GitHub Actions deploys to ${local.name} (environment ${var.environment})"
  oidc_provider_arn = var.github_oidc_provider_arn
  subjects          = ["repo:${var.github_repository}:environment:${var.environment}"]
  policies          = { deploy = data.aws_iam_policy_document.deploy.json }
}

# Một môi trường cAI hoàn chỉnh trên AWS (Spec 100). staging và production gọi module này với cỡ khác nhau; mọi khác
# biệt giữa hai môi trường là biến, không phải code.

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}
data "aws_region" "current" {}

locals {
  name       = "cai-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
  region     = data.aws_region.current.region
  email_on   = var.email_sending_domain != null
}

module "kms" {
  source = "../kms"
  name   = local.name
}

module "network" {
  source                     = "../network"
  name                       = local.name
  cidr_block                 = var.vpc_cidr
  az_count                   = var.az_count
  single_nat_gateway         = var.single_nat_gateway
  enable_interface_endpoints = var.enable_interface_endpoints
  logs_kms_key_arn           = module.kms.ops_key_arn
  log_retention_days         = var.log_retention_days
}

module "storage" {
  source                    = "../storage"
  name                      = local.name
  data_kms_key_arn          = module.kms.data_key_arn
  noncurrent_retention_days = var.backup_retention_days
  force_destroy             = var.force_destroy_buckets
}

module "database" {
  source                      = "../database"
  name                        = local.name
  vpc_id                      = module.network.vpc_id
  subnet_ids                  = module.network.data_subnet_ids
  instance_class              = var.db_instance_class
  allocated_storage_gb        = var.db_allocated_storage_gb
  max_allocated_storage_gb    = var.db_max_allocated_storage_gb
  multi_az                    = var.db_multi_az
  backup_retention_days       = var.backup_retention_days
  deletion_protection         = var.deletion_protection
  data_kms_key_arn            = module.kms.data_key_arn
  secrets_kms_key_arn         = module.kms.secrets_key_arn
  credentials_version         = var.db_credentials_version
  secret_recovery_window_days = var.deletion_protection ? 30 : 0
  client_security_group_ids = merge(
    {
      api          = module.api.security_group_id
      worker       = module.worker.security_group_id
      admin        = module.admin.security_group_id
      db-bootstrap = module.db_bootstrap.security_group_id
    },
    { for key, server in module.mcp : key => server.security_group_id },
  )
}

module "cluster" {
  source             = "../ecs_cluster"
  name               = local.name
  ops_kms_key_arn    = module.kms.ops_key_arn
  log_retention_days = var.log_retention_days
}

# --- Release hiện hành (tag image và release FE), workflow deploy ghi đè ---

resource "aws_ssm_parameter" "release" {
  #checkov:skip=CKV2_AWS_34:Giá trị là git sha công khai, không phải bí mật; dạng String để plan/deploy đọc được.
  for_each       = toset(["backend", "web"])
  name           = "/${local.name}/release/${each.key}"
  description    = "Current ${each.key} release (git sha) of ${local.name}; written by the deploy workflow"
  type           = "String"
  insecure_value = var.initial_release

  lifecycle {
    ignore_changes = [insecure_value]
  }
}

# Cấu hình của workflow deploy (Spec 104 §3): workflow assume role deploy rồi đọc tham số này, nên GitHub environment
# chỉ cần ARN của role; Terraform đổi tài nguyên thì workflow thấy ngay.
locals {
  deploy_config = {
    AWS_REGION            = local.region
    ECS_CLUSTER           = module.cluster.cluster_name
    ECS_SERVICES          = join(",", concat(["api", "worker"], keys(local.mcp_servers)))
    ECS_ADMIN_TASK        = module.admin.task_definition_family
    ECS_BOOTSTRAP_TASK    = module.db_bootstrap.task_definition_family
    ECS_TASK_SUBNETS      = join(",", module.network.app_subnet_ids)
    ECS_ADMIN_SG          = module.admin.security_group_id
    ECS_BOOTSTRAP_SG      = module.db_bootstrap.security_group_id
    RELEASE_PARAMETER     = aws_ssm_parameter.release["backend"].name
    WEB_RELEASE_PARAMETER = aws_ssm_parameter.release["web"].name
    WEB_BUCKET            = module.storage.web_bucket
    WEB_RELEASE_KVS_ARN   = module.edge.release_kvs_arn
    CLOUDFRONT_ID         = module.edge.distribution_id
    APP_URL               = "https://${var.domain_name}"
    BACKEND_IMAGE         = data.aws_ecr_repository.this["backend"].repository_url
    BACKEND_REPOSITORY    = data.aws_ecr_repository.this["backend"].name
    WEB_IMAGE             = data.aws_ecr_repository.this["web"].repository_url
    DB_INSTANCE           = module.database.instance_identifier
    DB_DRILL_PREFIX       = "${local.name}-drill-"
    DB_SUBNET_GROUP       = module.database.subnet_group_name
    DB_PARAMETER_GROUP    = module.database.parameter_group_name
    DB_SECURITY_GROUP     = module.database.security_group_id
  }
}

resource "aws_ssm_parameter" "deploy_config" {
  #checkov:skip=CKV2_AWS_34:Chỉ chứa tên và id tài nguyên (cluster, subnet, bucket), không có bí mật; dạng String để workflow đọc.
  name           = "/${local.name}/deploy-config"
  description    = "Deploy settings of ${local.name} read by the GitHub deploy workflows (JSON)"
  type           = "String"
  insecure_value = jsonencode(local.deploy_config)
}

data "aws_ecr_repository" "this" {
  for_each = toset(concat(["backend", "web"], var.agent_computer.enabled ? ["desktop"] : []))
  name     = "${var.ecr_name_prefix}/${each.key}"
}

# --- Secret cấu hình của ứng dụng (owner điền giá trị; app nạp lúc khởi động, Spec 101 §2) ---

resource "aws_secretsmanager_secret" "app" {
  #checkov:skip=CKV2_AWS_57:Khóa của nhà cung cấp ngoài (model, Google OAuth) xoay vòng theo runbook rotate-secrets.md.
  name                    = "${local.name}/app"
  description             = "cAI ${var.environment}: model keys, OAuth clients, session secret (JSON env map)"
  kms_key_id              = module.kms.secrets_key_arn
  recovery_window_in_days = var.deletion_protection ? 30 : 0
}

resource "aws_secretsmanager_secret" "mcp" {
  #checkov:skip=CKV2_AWS_57:Token chia sẻ và OAuth client của MCP server xoay vòng theo runbook rotate-secrets.md.
  for_each                = local.mcp_servers
  name                    = "${local.name}/mcp/${each.key}"
  description             = "cAI ${var.environment}: secrets of the ${each.key} MCP server (JSON env map)"
  kms_key_id              = module.kms.secrets_key_arn
  recovery_window_in_days = var.deletion_protection ? 30 : 0
}

# --- Khóa envelope của app (Spec 170 của step 5, BYOK của step 4): profile trình duyệt, login đã lưu, key của org ---

data "aws_iam_policy_document" "envelope_key" {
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

resource "aws_kms_key" "envelope" {
  description             = "${local.name}: application envelope encryption (per-org data keys)"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.envelope_key.json
}

resource "aws_kms_alias" "envelope" {
  name          = "alias/${local.name}-app-envelope"
  target_key_id = aws_kms_key.envelope.key_id
}

# --- MCP connector (step 6, Spec 131): giá trị Terraform tự sinh cho từng connector, ghi write-only nên không nằm
# trong state — `state_key` (khóa Fernet ký state OAuth, dùng chung giữa các bản sao) và `shared_token` (bearer giữa
# api/worker và server, cùng giá trị ở cả hai phía). Token người dùng nằm trong Secrets Manager dưới tiền tố riêng
# của từng connector (services.tf). ---

ephemeral "random_password" "connector_state_key" {
  for_each = local.mcp_servers
  length   = 32
  special  = false
}

ephemeral "random_password" "connector_shared_token" {
  for_each = local.mcp_servers
  length   = 48
  special  = false
}

resource "aws_secretsmanager_secret" "connector_generated" {
  #checkov:skip=CKV2_AWS_57:Giá trị do Terraform sinh; xoay vòng bằng connector_secrets_version theo rotate-secrets.md.
  for_each                = local.mcp_servers
  name                    = "${local.name}/mcp/${each.key}/generated"
  description             = "cAI ${var.environment}: generated OAuth state key and shared bearer token of ${each.key}"
  kms_key_id              = module.kms.secrets_key_arn
  recovery_window_in_days = var.deletion_protection ? 30 : 0
}

resource "aws_secretsmanager_secret_version" "connector_generated" {
  for_each  = local.mcp_servers
  secret_id = aws_secretsmanager_secret.connector_generated[each.key].id
  secret_string_wo = jsonencode({
    # 32 ký tự → base64 44 ký tự = khóa Fernet hợp lệ (32 byte).
    state_key    = base64encode(ephemeral.random_password.connector_state_key[each.key].result)
    shared_token = ephemeral.random_password.connector_shared_token[each.key].result
  })
  secret_string_wo_version = var.connector_secrets_version
}

# --- Phản hồi bounce/complaint của SES ---

resource "aws_sns_topic" "email_feedback" {
  count             = local.email_on ? 1 : 0
  name              = "${local.name}-email-feedback"
  kms_master_key_id = module.kms.ops_key_arn
}

data "aws_iam_policy_document" "email_feedback" {
  count = local.email_on ? 1 : 0
  statement {
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.email_feedback[0].arn]
    principals {
      type        = "Service"
      identifiers = ["ses.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "email_feedback" {
  count  = local.email_on ? 1 : 0
  arn    = aws_sns_topic.email_feedback[0].arn
  policy = data.aws_iam_policy_document.email_feedback[0].json
}

module "email" {
  count              = local.email_on ? 1 : 0
  source             = "../email"
  name               = local.name
  region             = local.region
  sending_domain     = var.email_sending_domain
  feedback_topic_arn = aws_sns_topic.email_feedback[0].arn
  route53_zone_id    = var.route53_zone_id
}

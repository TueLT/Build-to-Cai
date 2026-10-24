# Ứng dụng trên ECS (Spec 100 §3.2): api, worker, MCP server, task admin (migrate + CLI quản trị), task db-bootstrap và
# — khi bật — task desktop của agent computer (step 5). Mọi process Python dùng chung image `backend`.

locals {
  backend_image = data.aws_ecr_repository.this["backend"].repository_url
  backend_tag   = aws_ssm_parameter.release["backend"].insecure_value
  base_url      = "https://${var.domain_name}"

  db_app_url      = "${module.database.app_secret_arn}:url::"
  db_migrator_url = "${module.database.migrator_secret_arn}:url::"

  # Biến chung của mọi process backend. `CAI_ENV=production` ở cả staging (không nhận diện tạm, không config editor);
  # `CAI_DEPLOYMENT_NAME` phân biệt staging/production trong log và metric.
  common_environment = {
    CAI_ENV                     = "production"
    CAI_DEPLOYMENT_NAME         = var.environment
    AWS_REGION                  = local.region
    AWS_DEFAULT_REGION          = local.region
    CAI_LOG_FORMAT              = "json"
    CAI_OTEL_ENABLED            = "true"
    OTEL_EXPORTER_OTLP_ENDPOINT = "http://127.0.0.1:4318"
    OTEL_RESOURCE_ATTRIBUTES    = "deployment.environment.name=${var.environment}"
    CAI_BLOB_STORE              = "s3"
    CAI_BLOB_S3_BUCKET          = module.storage.files_bucket
    CAI_DATA_DIR                = "/tmp/cai-data"
    CAI_APP_BASE_URL            = local.base_url
  }

  # Biến của api, worker và task admin. Spec 125 §1: CAI_WORKER_POLL_SECONDS … CAI_OUTBOX_DISPATCH_BATCH bắt buộc (code
  # không có mặc định; thiếu thì process không khởi động). Timeout model là thời gian im lặng tối đa của stream; trần
  # output (tính cả token suy nghĩ) là mặc định và trần của org (Spec 033).
  app_environment = merge(local.common_environment, {
    CAI_SECRETS_SOURCE              = "aws-secretsmanager"
    CAI_SECRETS_IDS                 = aws_secretsmanager_secret.app.arn
    CAI_MCP_DIRECTORY_FILE          = "/app/configs/environments/aws/mcp-directory.yaml"
    CAI_GOOGLE_SIGNIN_REDIRECT_URI  = "${local.base_url}/api/v1/auth/google/callback"
    CAI_EMAIL_BACKEND               = local.email_on ? "ses" : "disabled"
    CAI_EMAIL_FROM                  = local.email_on ? coalesce(var.email_from_address, "cAI <no-reply@${var.email_sending_domain}>") : ""
    CAI_EMAIL_SES_CONFIGURATION_SET = local.email_on ? module.email[0].configuration_set_name : ""
    CAI_DATA_KEY_PROVIDER           = "kms"
    CAI_KMS_KEY_ID                  = aws_kms_key.envelope.arn
    CAI_WORKER_POLL_SECONDS         = "1"
    CAI_MODEL_TIMEOUT_SECONDS       = "120"
    CAI_MODEL_MAX_OUTPUT_TOKENS     = "25000"
    CAI_APPROVAL_TTL_HOURS          = "24"
    CAI_OUTBOX_DISPATCH_BATCH       = "100"
  }, local.computer_environment, local.code_sandbox_environment, var.app_environment)

  # Spec 170 §3, §11: máy tính của agent khi bật. Desktop (và trình duyệt, mặc định) là task Fargate `desktop` chạy theo
  # yêu cầu trong subnet riêng; api/worker gọi RunTask rồi nối tới sessiond qua IP private.
  computer_environment = var.agent_computer.enabled ? merge({
    CAI_COMPUTER_DESKTOP_BACKEND    = "ecs"
    CAI_COMPUTER_BROWSER_BACKEND    = var.agent_computer.browser_backend
    CAI_ECS_REGION                  = local.region
    CAI_ECS_CLUSTER                 = module.cluster.cluster_name
    CAI_ECS_DESKTOP_TASK_DEFINITION = module.desktop[0].task_definition_family
    CAI_ECS_SUBNETS                 = join(",", aws_subnet.desktop[*].id)
    CAI_ECS_SECURITY_GROUPS         = module.desktop[0].security_group_id
    }, var.agent_computer.browser_backend == "agentcore" ? {
    CAI_AGENTCORE_REGION      = local.region
    CAI_AGENTCORE_BROWSER_ID  = var.agent_computer.agentcore_browser_id
    CAI_COMPUTER_EGRESS_PROXY = var.agent_computer.egress_proxy
  } : {}) : {}

  python_health = ["CMD", "python", "-c"]

  # Token chia sẻ của từng connector cho api/worker (biến mà `auth_ref` của mục danh mục trỏ tới).
  connector_client_secrets = {
    for name in keys(local.mcp_servers) :
    "${local.connector_catalog[name].env_prefix}_SHARED_TOKEN" => "${aws_secretsmanager_secret.connector_generated[name].arn}:shared_token::"
  }
}

# --- Policy IAM của task ---

data "aws_iam_policy_document" "files_rw" {
  statement {
    sid       = "BlobObjects"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:GetObjectAttributes"]
    resources = ["${module.storage.files_bucket_arn}/blobs/*"]
  }

  statement {
    sid       = "BlobListing"
    actions   = ["s3:ListBucket"]
    resources = [module.storage.files_bucket_arn]
  }

  statement {
    sid       = "BlobEncryption"
    actions   = ["kms:Encrypt", "kms:Decrypt", "kms:GenerateDataKey", "kms:ReEncrypt*", "kms:DescribeKey"]
    resources = [module.kms.data_key_arn]
  }
}

data "aws_iam_policy_document" "files_restore" {
  source_policy_documents = [data.aws_iam_policy_document.files_rw.json]

  # Script khôi phục blob (blob_tools undelete) xóa delete marker để lấy lại bản trước.
  statement {
    sid       = "BlobVersions"
    actions   = ["s3:ListBucketVersions", "s3:GetObjectVersion", "s3:DeleteObjectVersion"]
    resources = [module.storage.files_bucket_arn, "${module.storage.files_bucket_arn}/blobs/*"]
  }
}

data "aws_iam_policy_document" "app_secret" {
  statement {
    actions   = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"]
    resources = [aws_secretsmanager_secret.app.arn]
  }

  statement {
    actions   = ["kms:Decrypt"]
    resources = [module.kms.secrets_key_arn]
  }
}

data "aws_iam_policy_document" "envelope" {
  # Mọi data key mang ngữ cảnh mã hóa {cai:org, cai:purpose} (backend/governance/crypto.py, step 5).
  statement {
    actions   = ["kms:GenerateDataKey", "kms:Decrypt"]
    resources = [aws_kms_key.envelope.arn]

    condition {
      test     = "ForAllValues:StringEquals"
      variable = "kms:EncryptionContextKeys"
      values   = ["cai:org", "cai:purpose"]
    }

    condition {
      test     = "Null"
      variable = "kms:EncryptionContext:cai:org"
      values   = ["false"]
    }
  }
}

data "aws_iam_policy_document" "ses_send" {
  count = local.email_on ? 1 : 0

  statement {
    actions = ["ses:SendEmail", "ses:SendRawEmail"]
    resources = [
      module.email[0].identity_arn,
      "arn:${local.partition}:ses:${local.region}:${local.account_id}:configuration-set/${module.email[0].configuration_set_name}",
    ]
  }
}

data "aws_iam_policy_document" "agentcore_browser" {
  count = var.agent_computer.enabled ? 1 : 0

  statement {
    sid = "AgentCoreBrowser"
    actions = [
      "bedrock-agentcore:StartBrowserSession",
      "bedrock-agentcore:GetBrowserSession",
      "bedrock-agentcore:ListBrowserSessions",
      "bedrock-agentcore:StopBrowserSession",
      "bedrock-agentcore:UpdateBrowserStream",
      "bedrock-agentcore:ConnectBrowserAutomationStream",
      "bedrock-agentcore:ConnectBrowserLiveViewStream",
      "bedrock-agentcore:SaveBrowserSessionProfile",
      "bedrock-agentcore:GetBrowser",
      "bedrock-agentcore:ListBrowsers",
    ]
    resources = ["arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account_id}:*"]
  }

  statement {
    sid = "AgentCoreBrowserProfiles"
    actions = [
      "bedrock-agentcore:CreateBrowserProfile",
      "bedrock-agentcore:GetBrowserProfile",
      "bedrock-agentcore:ListBrowserProfiles",
      "bedrock-agentcore:UpdateBrowserProfile",
      "bedrock-agentcore:DeleteBrowserProfile",
    ]
    resources = ["arn:${local.partition}:bedrock-agentcore:${local.region}:${local.account_id}:*"]
  }
}

data "aws_iam_policy_document" "desktop_tasks" {
  count = var.agent_computer.enabled ? 1 : 0

  statement {
    sid       = "RunDesktopTasks"
    actions   = ["ecs:RunTask"]
    resources = ["arn:${local.partition}:ecs:${local.region}:${local.account_id}:task-definition/${local.name}-desktop:*"]
    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [module.cluster.cluster_arn]
    }
  }

  statement {
    sid       = "ManageDesktopTasks"
    actions   = ["ecs:StopTask", "ecs:DescribeTasks", "ecs:TagResource"]
    resources = ["arn:${local.partition}:ecs:${local.region}:${local.account_id}:task/${local.name}/*"]
    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [module.cluster.cluster_arn]
    }
  }

  statement {
    sid       = "PassDesktopRoles"
    actions   = ["iam:PassRole"]
    resources = [module.desktop[0].task_role_arn, module.desktop[0].execution_role_arn]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com"]
    }
  }
}

locals {
  app_policies = merge(
    {
      files      = data.aws_iam_policy_document.files_rw.json
      app-secret = data.aws_iam_policy_document.app_secret.json
      envelope   = data.aws_iam_policy_document.envelope.json
    },
    var.agent_computer.enabled ? { agentcore-browser = data.aws_iam_policy_document.agentcore_browser[0].json } : {},
  )

  worker_policies = merge(
    local.app_policies,
    local.email_on ? { ses-send = data.aws_iam_policy_document.ses_send[0].json } : {},
    var.agent_computer.enabled ? { desktop-tasks = data.aws_iam_policy_document.desktop_tasks[0].json } : {},
    var.code_sandbox.enabled ? { code-sandbox = data.aws_iam_policy_document.code_sandbox[0].json } : {},
    var.worker_extra_policies,
  )

  api_policies = merge(local.app_policies, var.api_extra_policies)
}

# --- Load balancer ---

module "loadbalancer" {
  source                    = "../loadbalancer"
  name                      = local.name
  vpc_id                    = module.network.vpc_id
  vpc_cidr                  = module.network.cidr_block
  subnet_ids                = module.network.app_subnet_ids
  domain_name               = var.domain_name
  subject_alternative_names = var.subject_alternative_names
  route53_zone_id           = var.route53_zone_id
  wait_for_certificate      = var.wait_for_certificate
  deletion_protection       = var.deletion_protection
  access_logs_bucket        = module.storage.logs_bucket
  target_ports = merge(
    { api = 8000 },
    { for key, server in local.mcp_servers : key => server.port if length(server.public_path_patterns) > 0 },
  )
  target_groups = merge(
    {
      api = {
        port                 = 8000
        health_check_path    = "/api/health/ready"
        path_patterns        = ["/api/*"]
        priority             = 100
        deregistration_delay = 30
      }
    },
    { for index, key in sort(keys(local.mcp_servers)) : key => {
      port                 = local.mcp_servers[key].port
      health_check_path    = local.mcp_servers[key].health_check_path
      path_patterns        = local.mcp_servers[key].public_path_patterns
      priority             = 200 + index
      deregistration_delay = 10
    } if length(local.mcp_servers[key].public_path_patterns) > 0 },
  )
}

# --- api ---

# Request đi CloudFront (VPC origin) → ALB nội bộ → api, nên X-Forwarded-For là `<IP người dùng>, <IP CloudFront trong VPC>`
# (CloudFront thêm IP người xem, ALB thêm IP của CloudFront). Uvicorn chỉ tin địa chỉ trong VPC nên `request.client` là IP
# người xem, không phải giá trị client tự gửi ở đầu header; app đọc IP theo `CAI_TRUSTED_PROXY_HOPS` (Spec 112).
module "api" {
  source                        = "../ecs_app"
  name                          = "api"
  environment_name              = local.name
  account_id                    = local.account_id
  image_repository              = local.backend_image
  image_tag                     = local.backend_tag
  cpu_architecture              = var.cpu_architecture
  cpu                           = var.api.cpu
  memory                        = var.api.memory
  command                       = ["uvicorn", "--factory", "api.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", var.vpc_cidr, "--timeout-graceful-shutdown", "25", "--no-server-header"]
  container_port                = 8000
  environment                   = merge(local.app_environment, { OTEL_SERVICE_NAME = "cai-api", CAI_TRUSTED_PROXY_HOPS = "2" })
  secrets                       = merge({ CAI_DATABASE_URL = local.db_app_url }, local.connector_client_secrets)
  secret_kms_key_arns           = [module.kms.secrets_key_arn]
  health_check_command          = concat(local.python_health, ["import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"])
  stop_timeout_seconds          = 30
  otel_sidecar                  = true
  task_policies                 = local.api_policies
  log_retention_days            = var.log_retention_days
  ops_kms_key_arn               = module.kms.ops_key_arn
  vpc_id                        = module.network.vpc_id
  subnet_ids                    = module.network.app_subnet_ids
  ingress_from_security_groups  = { alb = module.loadbalancer.security_group_id }
  egress_cidrs                  = var.app_egress
  cluster_arn                   = module.cluster.cluster_arn
  cluster_name                  = module.cluster.cluster_name
  desired_count                 = var.api.min_count
  min_count                     = var.api.min_count
  max_count                     = var.api.max_count
  cpu_target_percent            = var.api.cpu_target_percent
  target_group_arn              = module.loadbalancer.target_group_arns["api"]
  enable_execute_command        = var.enable_execute_command
  service_connect_namespace_arn = module.cluster.service_connect_namespace_arn
}

# --- worker ---

module "worker" {
  source           = "../ecs_app"
  name             = "worker"
  environment_name = local.name
  account_id       = local.account_id
  image_repository = local.backend_image
  image_tag        = local.backend_tag
  cpu_architecture = var.cpu_architecture
  cpu              = var.worker.cpu
  memory           = var.worker.memory
  # Supervisor chạy `processes` runner, chuyển SIGTERM cho runner và khởi động lại runner chết/treo (Spec 104 §6).
  command = ["python", "-m", "harness.coordination.supervisor"]
  environment = merge(local.app_environment, {
    OTEL_SERVICE_NAME          = "cai-worker"
    CAI_WORKER_PROCESSES       = tostring(var.worker.processes)
    CAI_WORKER_HEARTBEAT_FILE  = "/tmp/cai-worker-heartbeat"
    CAI_WORKER_METRICS_ENABLED = "true"
  })
  secrets                           = merge({ CAI_DATABASE_URL = local.db_app_url }, local.connector_client_secrets)
  secret_kms_key_arns               = [module.kms.secrets_key_arn]
  health_check_command              = ["CMD", "python", "-m", "observability.heartbeat", "check"]
  health_check_start_period_seconds = 120
  # Fargate cho tối đa 120 giây sau SIGTERM: worker dừng nhận việc mới, lượt đang chạy xong hoặc được nhả lease.
  stop_timeout_seconds = 120
  otel_sidecar         = true
  task_policies        = local.worker_policies
  log_retention_days   = var.log_retention_days
  ops_kms_key_arn      = module.kms.ops_key_arn
  vpc_id               = module.network.vpc_id
  subnet_ids           = module.network.app_subnet_ids
  egress_cidrs         = var.app_egress
  cluster_arn          = module.cluster.cluster_arn
  cluster_name         = module.cluster.cluster_name
  desired_count        = var.worker.min_count
  min_count            = var.worker.min_count
  max_count            = var.worker.max_count
  queue_scaling = {
    namespace         = "cAI"
    dimensions        = { Environment = var.environment }
    busy_metrics      = ["ActiveRequests", "ClaimableRequests"]
    capacity_per_task = var.worker.processes
  }
  capacity_provider_strategy    = var.worker.capacity_provider_strategy
  enable_execute_command        = var.enable_execute_command
  service_connect_namespace_arn = module.cluster.service_connect_namespace_arn
}

# --- MCP connector (step 6): mcp-google, mcp-meta, mcp-tiktok, mcp-google-marketing ---

data "aws_iam_policy_document" "connector_vault" {
  for_each = local.mcp_servers

  statement {
    sid = "OwnSecrets"
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:DescribeSecret",
    ]
    resources = [
      aws_secretsmanager_secret.mcp[each.key].arn,
      aws_secretsmanager_secret.connector_generated[each.key].arn,
    ]
  }

  # Kho token của connector: chỉ tiền tố của chính nó, nên lộ một connector không đọc được token của connector khác.
  statement {
    sid = "TokenVault"
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:PutSecretValue",
      "secretsmanager:CreateSecret",
      "secretsmanager:DeleteSecret",
      "secretsmanager:DescribeSecret",
      "secretsmanager:TagResource",
    ]
    resources = ["arn:${local.partition}:secretsmanager:${local.region}:${local.account_id}:secret:${local.name}/connectors/${each.key}/*"]
  }

  statement {
    sid       = "TokenVaultList"
    actions   = ["secretsmanager:ListSecrets"]
    resources = ["*"]
  }

  # Secrets Manager mã hóa bằng CMK thay mặt task; khóa chỉ dùng được qua Secrets Manager.
  statement {
    sid       = "VaultKey"
    actions   = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey"]
    resources = [module.kms.secrets_key_arn]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["secretsmanager.${local.region}.amazonaws.com"]
    }
  }
}

module "mcp" {
  for_each         = local.mcp_servers
  source           = "../ecs_app"
  name             = each.key
  environment_name = local.name
  account_id       = local.account_id
  image_repository = local.backend_image
  image_tag        = local.backend_tag
  cpu_architecture = var.cpu_architecture
  cpu              = each.value.cpu
  memory           = each.value.memory
  command          = each.value.command
  container_port   = each.value.port
  environment = merge(local.common_environment, {
    CAI_SECRETS_SOURCE             = "aws-secretsmanager"
    CAI_SECRETS_IDS                = aws_secretsmanager_secret.mcp[each.key].arn
    OTEL_SERVICE_NAME              = "cai-${each.key}"
    CAI_OTEL_ENABLED               = "false"
    CAI_CONNECTOR_VAULT            = "aws"
    CAI_CONNECTOR_VAULT_PREFIX     = "${local.name}/connectors/${each.key}/"
    CAI_CONNECTOR_VAULT_KMS_KEY_ID = module.kms.secrets_key_arn
    }, each.value.environment, {
    for name, value in each.value.url_environment : name => "${local.base_url}${value}"
  })
  secrets = {
    CAI_CONNECTOR_STATE_KEY                                        = "${aws_secretsmanager_secret.connector_generated[each.key].arn}:state_key::"
    "${local.connector_catalog[each.key].env_prefix}_SHARED_TOKEN" = "${aws_secretsmanager_secret.connector_generated[each.key].arn}:shared_token::"
    CAI_CONNECTOR_LEDGER_DSN                                       = "${module.database.connector_secret_arn}:url::"
  }
  secret_kms_key_arns  = [module.kms.secrets_key_arn]
  health_check_command = concat(local.python_health, ["import urllib.request; urllib.request.urlopen('http://127.0.0.1:${each.value.port}${each.value.health_check_path}', timeout=3)"])
  stop_timeout_seconds = 30
  task_policies        = { connector = data.aws_iam_policy_document.connector_vault[each.key].json }
  log_retention_days   = var.log_retention_days
  ops_kms_key_arn      = module.kms.ops_key_arn
  vpc_id               = module.network.vpc_id
  subnet_ids           = module.network.app_subnet_ids
  ingress_from_security_groups = merge(
    { api = module.api.security_group_id, worker = module.worker.security_group_id },
    length(each.value.public_path_patterns) > 0 ? { alb = module.loadbalancer.security_group_id } : {},
  )
  egress_cidrs                  = var.app_egress
  cluster_arn                   = module.cluster.cluster_arn
  cluster_name                  = module.cluster.cluster_name
  desired_count                 = each.value.desired_count
  min_count                     = each.value.desired_count
  max_count                     = each.value.desired_count
  target_group_arn              = length(each.value.public_path_patterns) > 0 ? module.loadbalancer.target_group_arns[each.key] : null
  enable_execute_command        = var.enable_execute_command
  service_connect_namespace_arn = module.cluster.service_connect_namespace_arn
  service_connect_dns_name      = each.key
}

# --- Task admin: migrate và CLI quản trị ---
# Migrate = `npm run db:migrate` của step 3: alembic và bảng checkpoint chạy bằng role cai_migrator
# (CAI_ADMIN_DATABASE_URL), rồi `persistence.app_role ensure` cấp role nhóm cai_app_rw cho role trong CAI_DATABASE_URL.
# CLI quản trị (`scripts.*`, `python -m mailer`) đọc mọi org bằng `create_admin_engine_from_env()`, tức role cai_migrator
# (Spec 110); request và worker đi qua RLS bằng role app.

module "admin" {
  source           = "../ecs_app"
  name             = "admin"
  environment_name = local.name
  account_id       = local.account_id
  image_repository = local.backend_image
  image_tag        = local.backend_tag
  cpu_architecture = var.cpu_architecture
  cpu              = 512
  memory           = 1024
  command = ["sh", "-c", join(" && ", [
    "CAI_DATABASE_URL=\"$CAI_ADMIN_DATABASE_URL\" alembic upgrade head",
    "CAI_DATABASE_URL=\"$CAI_ADMIN_DATABASE_URL\" python -m persistence.checkpoint setup",
    "python -m persistence.app_role ensure",
  ])]
  environment         = merge(local.app_environment, { OTEL_SERVICE_NAME = "cai-admin", CAI_OTEL_ENABLED = "false" })
  secrets             = { CAI_ADMIN_DATABASE_URL = local.db_migrator_url, CAI_DATABASE_URL = local.db_app_url }
  secret_kms_key_arns = [module.kms.secrets_key_arn]
  # ses-send: `python -m mailer send-test` kiểm cấu hình gửi email từ task này (Spec 102 §6).
  task_policies = merge(
    { files = data.aws_iam_policy_document.files_restore.json, app-secret = data.aws_iam_policy_document.app_secret.json },
    local.email_on ? { ses-send = data.aws_iam_policy_document.ses_send[0].json } : {},
  )
  log_retention_days = var.log_retention_days
  ops_kms_key_arn    = module.kms.ops_key_arn
  vpc_id             = module.network.vpc_id
  subnet_ids         = module.network.app_subnet_ids
  egress_cidrs       = var.app_egress
  create_service     = false
  # ECS Exec cho task admin: chuyển dữ liệu từ VPS qua port forwarding (docs/deployment/aws/cutover-from-vps.md).
  enable_execute_command = var.enable_execute_command
  cluster_arn            = module.cluster.cluster_arn
  cluster_name           = module.cluster.cluster_name
}

# --- Task db-bootstrap: tạo role/extension bằng user master của RDS ---

module "db_bootstrap" {
  source           = "../ecs_app"
  name             = "db-bootstrap"
  environment_name = local.name
  account_id       = local.account_id
  image_repository = local.backend_image
  image_tag        = local.backend_tag
  cpu_architecture = var.cpu_architecture
  cpu              = 256
  memory           = 512
  command          = ["python", "-m", "scripts.db_bootstrap"]
  environment = {
    CAI_LOG_FORMAT            = "json"
    CAI_DEPLOYMENT_NAME       = var.environment
    CAI_DB_HOST               = module.database.address
    CAI_DB_PORT               = tostring(module.database.port)
    CAI_DB_NAME               = module.database.database_name
    CAI_DB_CONNECTOR_DATABASE = module.database.connector_database_name
    CAI_DB_SSLROOTCERT        = "/etc/ssl/certs/rds-global-bundle.pem"
  }
  secrets = {
    CAI_DB_MASTER_USERNAME    = "${module.database.master_secret_arn}:username::"
    CAI_DB_MASTER_PASSWORD    = "${module.database.master_secret_arn}:password::"
    CAI_DB_APP_USERNAME       = "${module.database.app_secret_arn}:username::"
    CAI_DB_APP_PASSWORD       = "${module.database.app_secret_arn}:password::"
    CAI_DB_MIGRATOR_USERNAME  = "${module.database.migrator_secret_arn}:username::"
    CAI_DB_MIGRATOR_PASSWORD  = "${module.database.migrator_secret_arn}:password::"
    CAI_DB_CONNECTOR_USERNAME = "${module.database.connector_secret_arn}:username::"
    CAI_DB_CONNECTOR_PASSWORD = "${module.database.connector_secret_arn}:password::"
  }
  secret_kms_key_arns = [module.kms.secrets_key_arn]
  log_retention_days  = var.log_retention_days
  ops_kms_key_arn     = module.kms.ops_key_arn
  vpc_id              = module.network.vpc_id
  subnet_ids          = module.network.app_subnet_ids
  egress_cidrs        = var.app_egress
  create_service      = false
  cluster_arn         = module.cluster.cluster_arn
  cluster_name        = module.cluster.cluster_name
}

# --- Desktop của agent computer (step 5, Spec 170): chỉ task definition; worker gọi RunTask ---

module "desktop" {
  count            = var.agent_computer.enabled ? 1 : 0
  source           = "../ecs_app"
  name             = "desktop"
  environment_name = local.name
  account_id       = local.account_id
  image_repository = data.aws_ecr_repository.this["desktop"].repository_url
  image_tag        = local.backend_tag
  cpu_architecture = var.cpu_architecture
  cpu              = var.agent_computer.cpu
  memory           = var.agent_computer.memory
  container_port   = var.agent_computer.port
  environment = merge({
    CAI_DEPLOYMENT_NAME = var.environment
    CAI_LOG_FORMAT      = "json"
  }, var.agent_computer.environment)
  readonly_root_filesystem = false
  writable_paths           = []
  log_retention_days       = var.log_retention_days
  ops_kms_key_arn          = module.kms.ops_key_arn
  vpc_id                   = module.network.vpc_id
  subnet_ids               = aws_subnet.desktop[*].id
  ingress_from_security_groups = {
    api    = module.api.security_group_id
    worker = module.worker.security_group_id
  }
  egress_cidrs = {
    https = { protocol = "tcp", from_port = 443, to_port = 443, cidr = "0.0.0.0/0" }
    http  = { protocol = "tcp", from_port = 80, to_port = 80, cidr = "0.0.0.0/0" }
  }
  create_service = false
  cluster_arn    = module.cluster.cluster_arn
  cluster_name   = module.cluster.cluster_name
}

# Subnet riêng của desktop: NACL chặn mọi lưu lượng tới dải nội bộ (VPC, RFC 1918, link-local/metadata) trừ phản hồi
# cho api/worker; ra internet qua NAT. Proxy egress trong task là lớp phòng thủ thêm (danh sách domain).
resource "aws_subnet" "desktop" {
  count             = var.agent_computer.enabled ? var.az_count : 0
  vpc_id            = module.network.vpc_id
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, 220 + count.index)
  availability_zone = data.aws_subnet.app[count.index].availability_zone
  tags              = { Name = "${local.name}-desktop-${count.index}", Tier = "desktop" }
}

data "aws_subnet" "app" {
  count = var.agent_computer.enabled ? var.az_count : 0
  id    = module.network.app_subnet_ids[count.index]
}

data "aws_route_table" "app" {
  count     = var.agent_computer.enabled ? var.az_count : 0
  subnet_id = module.network.app_subnet_ids[count.index]
}

resource "aws_route_table_association" "desktop" {
  count          = var.agent_computer.enabled ? var.az_count : 0
  subnet_id      = aws_subnet.desktop[count.index].id
  route_table_id = data.aws_route_table.app[count.index].id
}

resource "aws_network_acl" "desktop" {
  count      = var.agent_computer.enabled ? 1 : 0
  vpc_id     = module.network.vpc_id
  subnet_ids = aws_subnet.desktop[*].id
  tags       = { Name = "${local.name}-desktop" }

  # Vào: cổng daemon từ subnet app (api/worker), và phản hồi (cổng tạm) cho kết nối ra internet.
  ingress {
    rule_no    = 100
    action     = "allow"
    protocol   = "tcp"
    from_port  = var.agent_computer.port
    to_port    = var.agent_computer.port
    cidr_block = var.vpc_cidr
  }

  ingress {
    rule_no    = 200
    action     = "allow"
    protocol   = "tcp"
    from_port  = 1024
    to_port    = 65535
    cidr_block = "0.0.0.0/0"
  }

  # Ra: phản hồi cho api/worker trong VPC; chặn mọi đích nội bộ khác; cho HTTP(S) ra internet.
  egress {
    rule_no    = 100
    action     = "allow"
    protocol   = "tcp"
    from_port  = 1024
    to_port    = 65535
    cidr_block = var.vpc_cidr
  }

  # HTTPS tới VPC endpoint interface (pull image ECR, CloudWatch Logs khi bật endpoint). Các đích HTTPS khác trong VPC
  # (ALB nội bộ) đã chặn bằng security group của chúng.
  egress {
    rule_no    = 105
    action     = "allow"
    protocol   = "tcp"
    from_port  = 443
    to_port    = 443
    cidr_block = var.vpc_cidr
  }

  egress {
    rule_no    = 110
    action     = "deny"
    protocol   = "-1"
    from_port  = 0
    to_port    = 0
    cidr_block = var.vpc_cidr
  }

  egress {
    rule_no    = 120
    action     = "deny"
    protocol   = "-1"
    from_port  = 0
    to_port    = 0
    cidr_block = "10.0.0.0/8"
  }

  egress {
    rule_no    = 130
    action     = "deny"
    protocol   = "-1"
    from_port  = 0
    to_port    = 0
    cidr_block = "172.16.0.0/12"
  }

  egress {
    rule_no    = 140
    action     = "deny"
    protocol   = "-1"
    from_port  = 0
    to_port    = 0
    cidr_block = "192.168.0.0/16"
  }

  egress {
    rule_no    = 150
    action     = "deny"
    protocol   = "-1"
    from_port  = 0
    to_port    = 0
    cidr_block = "169.254.0.0/16"
  }

  egress {
    rule_no    = 200
    action     = "allow"
    protocol   = "tcp"
    from_port  = 443
    to_port    = 443
    cidr_block = "0.0.0.0/0"
  }

  egress {
    rule_no    = 210
    action     = "allow"
    protocol   = "tcp"
    from_port  = 80
    to_port    = 80
    cidr_block = "0.0.0.0/0"
  }
}

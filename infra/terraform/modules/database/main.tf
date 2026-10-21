# RDS PostgreSQL + pgvector (Spec 100 §3.3). Mật khẩu master do RDS quản lý trong Secrets Manager; ba role ứng dụng
# (`cai_app` không BYPASSRLS cho API/worker, `cai_migrator` sở hữu schema cho Alembic, `cai_connector` sở hữu database
# riêng `cai_connectors` làm sổ chống ghi trùng của các MCP connector, Spec 100 §3.11) có secret riêng, mật khẩu sinh
# bằng ephemeral resource và ghi bằng thuộc tính write-only nên không nằm trong state. Task `db-bootstrap` đọc các
# secret đó để tạo/cập nhật role trong DB (backend/scripts/db_bootstrap.py).

data "aws_partition" "current" {}

locals {
  identifier = "${var.name}-postgres"
  roles = {
    app       = { username = "cai_app", dbname = var.database_name }
    migrator  = { username = "cai_migrator", dbname = var.database_name }
    connector = { username = "cai_connector", dbname = var.connector_database_name }
  }
}

resource "aws_db_subnet_group" "this" {
  name       = local.identifier
  subnet_ids = var.subnet_ids
}

resource "aws_security_group" "db" {
  name        = local.identifier
  description = "PostgreSQL from cAI tasks only"
  vpc_id      = var.vpc_id
  tags        = { Name = local.identifier }
}

resource "aws_vpc_security_group_ingress_rule" "db" {
  for_each                     = var.client_security_group_ids
  security_group_id            = aws_security_group.db.id
  description                  = "PostgreSQL from ${each.key}"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = each.value
}

resource "aws_db_parameter_group" "this" {
  name        = "${local.identifier}-pg${var.engine_major_version}"
  family      = "postgres${var.engine_major_version}"
  description = "cAI PostgreSQL ${var.engine_major_version}"

  # Chỉ nhận kết nối TLS.
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  # Câu lệnh chậm hơn 1 giây vào log (CloudWatch Logs).
  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }
  parameter {
    name  = "log_lock_waits"
    value = "1"
  }
  parameter {
    name  = "log_temp_files"
    value = "10240"
  }
  parameter {
    name  = "log_connections"
    value = "1"
  }
  parameter {
    name  = "log_disconnections"
    value = "1"
  }
  parameter {
    name  = "log_statement"
    value = "ddl"
  }

  lifecycle {
    create_before_destroy = true
  }
}

data "aws_iam_policy_document" "monitoring_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["monitoring.rds.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "monitoring" {
  name               = "${local.identifier}-monitoring"
  assume_role_policy = data.aws_iam_policy_document.monitoring_assume.json
}

resource "aws_iam_role_policy_attachment" "monitoring" {
  role       = aws_iam_role.monitoring.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole"
}

resource "aws_db_instance" "this" {
  identifier     = local.identifier
  engine         = "postgres"
  engine_version = var.engine_major_version
  instance_class = var.instance_class

  db_name                             = var.database_name
  username                            = var.master_username
  manage_master_user_password         = true
  master_user_secret_kms_key_id       = var.secrets_kms_key_arn
  iam_database_authentication_enabled = true

  allocated_storage     = var.allocated_storage_gb
  max_allocated_storage = var.max_allocated_storage_gb
  storage_type          = "gp3"
  storage_encrypted     = true
  kms_key_id            = var.data_kms_key_arn

  multi_az               = var.multi_az
  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false
  parameter_group_name   = aws_db_parameter_group.this.name
  ca_cert_identifier     = "rds-ca-rsa2048-g1"

  # Point-in-time recovery: backup tự động + WAL, giữ `backup_retention_days` ngày (production 35, Spec 100 §3.3).
  backup_retention_period   = var.backup_retention_days
  backup_window             = "18:00-19:00"
  maintenance_window        = "sun:19:30-sun:20:30"
  copy_tags_to_snapshot     = true
  delete_automated_backups  = false
  deletion_protection       = var.deletion_protection
  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.identifier}-final"

  auto_minor_version_upgrade  = true
  allow_major_version_upgrade = false
  apply_immediately           = false

  performance_insights_enabled          = true
  performance_insights_kms_key_id       = var.data_kms_key_arn
  performance_insights_retention_period = 7
  monitoring_interval                   = 60
  monitoring_role_arn                   = aws_iam_role.monitoring.arn
  enabled_cloudwatch_logs_exports       = ["postgresql", "upgrade"]

  tags = { Name = local.identifier }

  lifecycle {
    ignore_changes = [engine_version]
  }
}

# --- Secret của role ứng dụng ---

ephemeral "random_password" "role" {
  for_each = local.roles
  length   = 40
  special  = false
}

resource "aws_secretsmanager_secret" "role" {
  #checkov:skip=CKV2_AWS_57:Xoay vòng theo runbook (tăng credentials_version, chạy db-bootstrap, redeploy) vì role do app tự quản.
  for_each                = local.roles
  name                    = "${var.name}/db/${each.key}"
  description             = "cAI ${each.key} database role (${each.value.username})"
  kms_key_id              = var.secrets_kms_key_arn
  recovery_window_in_days = var.secret_recovery_window_days
}

resource "aws_secretsmanager_secret_version" "role" {
  for_each  = local.roles
  secret_id = aws_secretsmanager_secret.role[each.key].id
  secret_string_wo = jsonencode({
    username = each.value.username
    password = ephemeral.random_password.role[each.key].result
    host     = aws_db_instance.this.address
    port     = aws_db_instance.this.port
    dbname   = each.value.dbname
    url = format("postgresql://%s:%s@%s:%d/%s?sslmode=verify-full&sslrootcert=%s",
      each.value.username, ephemeral.random_password.role[each.key].result, aws_db_instance.this.address,
    aws_db_instance.this.port, each.value.dbname, var.ssl_root_cert_path)
  })
  # Tăng số này để sinh mật khẩu mới (xoay vòng): docs/deployment/aws/rotate-secrets.md.
  secret_string_wo_version = var.credentials_version
}

# Một ứng dụng chạy trên ECS Fargate (Spec 100 §3.2): task definition (+ sidecar ADOT tùy chọn), role, log group,
# security group và — khi `create_service` — service có circuit breaker, autoscaling, Service Connect, target group.
# Task không service (migrate, db-bootstrap, desktop) chỉ có task definition; workflow/worker gọi RunTask.
#
# Image: `image_repository` + tag hiện hành của release đọc từ SSM (`release_parameter_name`): workflow deploy ghi tag
# mới vào SSM rồi đăng ký revision mới; Terraform apply sau đó dùng cùng tag nên không bao giờ kéo image về bản cũ.

data "aws_region" "current" {}
data "aws_partition" "current" {}

locals {
  region       = data.aws_region.current.region
  partition    = data.aws_partition.current.partition
  container    = var.container_name
  image        = "${var.image_repository}:${var.image_tag}"
  has_port     = var.container_port != null
  writable     = { for path in var.writable_paths : replace(trim(path, "/"), "/", "-") => path }
  secret_arns  = distinct([for value in values(var.secrets) : regex("^(arn:[^:]+:secretsmanager:[^:]+:[0-9]+:secret:[^:]+)", value)[0]])
  exec_secrets = length(local.secret_arns) > 0

  app_container = {
    name                   = local.container
    image                  = local.image
    essential              = true
    command                = length(var.command) > 0 ? var.command : null
    readonlyRootFilesystem = var.readonly_root_filesystem
    user                   = var.run_as_user
    stopTimeout            = var.stop_timeout_seconds
    environment = [for key in sort(keys(var.environment)) : {
      name  = key
      value = var.environment[key]
    }]
    secrets = [for key in sort(keys(var.secrets)) : {
      name      = key
      valueFrom = var.secrets[key]
    }]
    portMappings = local.has_port ? [{
      name          = var.port_name
      containerPort = var.container_port
      protocol      = "tcp"
      appProtocol   = "http"
    }] : []
    healthCheck = length(var.health_check_command) > 0 ? {
      command     = var.health_check_command
      interval    = 30
      timeout     = 5
      retries     = 3
      startPeriod = var.health_check_start_period_seconds
    } : null
    mountPoints = [for key, path in local.writable : { sourceVolume = "tmp-${key}", containerPath = path, readOnly = false }]
    linuxParameters = {
      initProcessEnabled = true
    }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.this.name
        awslogs-region        = local.region
        awslogs-stream-prefix = local.container
        mode                  = "non-blocking"
        max-buffer-size       = "25m"
      }
    }
    dependsOn = var.otel_sidecar ? [{ containerName = "otel-collector", condition = "START" }] : null
  }

  # ADOT collector: nhận OTLP ở localhost:4317/4318, gửi trace sang X-Ray và metric EMF sang CloudWatch
  # (cấu hình mặc định ecs-default-config.yaml của ADOT).
  otel_container = {
    name                   = "otel-collector"
    image                  = var.otel_image
    essential              = false
    readonlyRootFilesystem = true
    command                = ["--config=/etc/ecs/ecs-default-config.yaml"]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.this.name
        awslogs-region        = local.region
        awslogs-stream-prefix = "otel"
        mode                  = "non-blocking"
      }
    }
  }

  containers = concat([local.app_container], var.otel_sidecar ? [local.otel_container] : [])
}

resource "aws_cloudwatch_log_group" "this" {
  name              = "/cai/${var.environment_name}/${var.name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.ops_kms_key_arn
}

# --- IAM ---

data "aws_iam_policy_document" "tasks_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "execution" {
  name               = "${var.environment_name}-${var.name}-execution"
  assume_role_policy = data.aws_iam_policy_document.tasks_assume.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "execution_secrets" {
  count = local.exec_secrets ? 1 : 0

  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = local.secret_arns
  }

  statement {
    actions   = ["kms:Decrypt"]
    resources = var.secret_kms_key_arns
  }
}

resource "aws_iam_role_policy" "execution_secrets" {
  count  = local.exec_secrets ? 1 : 0
  name   = "read-injected-secrets"
  role   = aws_iam_role.execution.id
  policy = data.aws_iam_policy_document.execution_secrets[0].json
}

resource "aws_iam_role" "task" {
  name               = "${var.environment_name}-${var.name}-task"
  assume_role_policy = data.aws_iam_policy_document.tasks_assume.json
}

data "aws_iam_policy_document" "task_base" {
  # ECS Exec (ssmmessages) — chỉ khi bật.
  dynamic "statement" {
    for_each = var.enable_execute_command ? [1] : []
    content {
      actions = [
        "ssmmessages:CreateControlChannel",
        "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel",
        "ssmmessages:OpenDataChannel",
      ]
      resources = ["*"]
    }
  }

  dynamic "statement" {
    for_each = var.enable_execute_command ? [1] : []
    content {
      actions   = ["kms:Decrypt"]
      resources = [var.ops_kms_key_arn]
    }
  }

  dynamic "statement" {
    for_each = var.enable_execute_command ? [1] : []
    content {
      actions   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams", "logs:DescribeLogGroups"]
      resources = ["*"]
    }
  }

  # ADOT: gửi trace sang X-Ray và metric sang CloudWatch.
  dynamic "statement" {
    for_each = var.otel_sidecar ? [1] : []
    content {
      actions = [
        "xray:PutTraceSegments",
        "xray:PutTelemetryRecords",
        "xray:GetSamplingRules",
        "xray:GetSamplingTargets",
        "xray:GetSamplingStatisticSummaries",
      ]
      resources = ["*"]
    }
  }

  dynamic "statement" {
    for_each = var.otel_sidecar ? [1] : []
    content {
      actions   = ["logs:PutLogEvents", "logs:CreateLogStream", "logs:CreateLogGroup", "logs:DescribeLogStreams"]
      resources = ["arn:${local.partition}:logs:${local.region}:${var.account_id}:log-group:/aws/ecs/application/metrics*"]
    }
  }

  # Policy trống hợp lệ khi không bật gì: một statement không cấp quyền nào thực tế.
  statement {
    sid       = "Identity"
    actions   = ["sts:GetCallerIdentity"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "task_base" {
  name   = "base"
  role   = aws_iam_role.task.id
  policy = data.aws_iam_policy_document.task_base.json
}

resource "aws_iam_role_policy" "task_extra" {
  for_each = var.task_policies
  name     = each.key
  role     = aws_iam_role.task.id
  policy   = each.value
}

# --- Security group ---

resource "aws_security_group" "this" {
  name        = "${var.environment_name}-${var.name}"
  description = "cAI ${var.name} tasks"
  vpc_id      = var.vpc_id
  tags        = { Name = "${var.environment_name}-${var.name}" }
}

resource "aws_vpc_security_group_egress_rule" "this" {
  for_each          = var.egress_cidrs
  security_group_id = aws_security_group.this.id
  description       = "Egress ${each.key}"
  ip_protocol       = each.value.protocol
  from_port         = each.value.protocol == "-1" ? null : each.value.from_port
  to_port           = each.value.protocol == "-1" ? null : each.value.to_port
  cidr_ipv4         = each.value.cidr
}

resource "aws_vpc_security_group_ingress_rule" "this" {
  for_each                     = var.ingress_from_security_groups
  security_group_id            = aws_security_group.this.id
  description                  = "From ${each.key}"
  ip_protocol                  = "tcp"
  from_port                    = var.container_port
  to_port                      = var.container_port
  referenced_security_group_id = each.value
}

# --- Task definition ---

resource "aws_ecs_task_definition" "this" {
  family                   = "${var.environment_name}-${var.name}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.cpu
  memory                   = var.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  container_definitions    = jsonencode(local.containers)

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }

  ephemeral_storage {
    size_in_gib = var.ephemeral_storage_gib
  }

  dynamic "volume" {
    for_each = local.writable
    content {
      name = "tmp-${volume.key}"
    }
  }
}

# --- Service ---

resource "aws_ecs_service" "this" {
  count                              = var.create_service ? 1 : 0
  name                               = var.name
  cluster                            = var.cluster_arn
  task_definition                    = aws_ecs_task_definition.this.arn
  desired_count                      = var.desired_count
  enable_execute_command             = var.enable_execute_command
  enable_ecs_managed_tags            = true
  propagate_tags                     = "SERVICE"
  wait_for_steady_state              = false
  health_check_grace_period_seconds  = var.target_group_arn != null ? var.health_check_grace_period_seconds : null
  deployment_minimum_healthy_percent = var.deployment_minimum_healthy_percent
  deployment_maximum_percent         = var.deployment_maximum_percent

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  dynamic "capacity_provider_strategy" {
    for_each = var.capacity_provider_strategy
    content {
      capacity_provider = capacity_provider_strategy.value.capacity_provider
      weight            = capacity_provider_strategy.value.weight
      base              = capacity_provider_strategy.value.base
    }
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [aws_security_group.this.id]
    assign_public_ip = false
  }

  dynamic "load_balancer" {
    for_each = var.target_group_arn != null ? [1] : []
    content {
      target_group_arn = var.target_group_arn
      container_name   = local.container
      container_port   = var.container_port
    }
  }

  dynamic "service_connect_configuration" {
    for_each = var.service_connect_namespace_arn != null ? [1] : []
    content {
      enabled   = true
      namespace = var.service_connect_namespace_arn

      dynamic "service" {
        for_each = var.service_connect_dns_name != null ? [1] : []
        content {
          port_name      = var.port_name
          discovery_name = var.name
          client_alias {
            port     = var.container_port
            dns_name = var.service_connect_dns_name
          }
        }
      }

      log_configuration {
        log_driver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.this.name
          awslogs-region        = local.region
          awslogs-stream-prefix = "service-connect"
        }
      }
    }
  }

  lifecycle {
    # Autoscaling đổi desired_count; workflow deploy đăng ký revision mới.
    ignore_changes = [desired_count, task_definition]
  }
}

# --- Autoscaling ---

resource "aws_appautoscaling_target" "this" {
  count              = var.create_service && var.max_count > var.min_count ? 1 : 0
  service_namespace  = "ecs"
  resource_id        = "service/${var.cluster_name}/${aws_ecs_service.this[0].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.min_count
  max_capacity       = var.max_count
}

resource "aws_appautoscaling_policy" "cpu" {
  count              = var.queue_scaling == null ? length(aws_appautoscaling_target.this) : 0
  name               = "${var.environment_name}-${var.name}-cpu"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = "ecs"
  resource_id        = aws_appautoscaling_target.this[0].resource_id
  scalable_dimension = aws_appautoscaling_target.this[0].scalable_dimension

  target_tracking_scaling_policy_configuration {
    target_value       = var.cpu_target_percent
    scale_in_cooldown  = 300
    scale_out_cooldown = 60

    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
  }
}

# Worker: chờ model chiếm phần lớn thời gian nên CPU không phản ánh tải; scale theo số việc đang chạy và claim được
# ngay so với sức chứa (task × runner mỗi task).
resource "aws_appautoscaling_policy" "queue" {
  count              = var.queue_scaling == null ? 0 : length(aws_appautoscaling_target.this)
  name               = "${var.environment_name}-${var.name}-queue"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = "ecs"
  resource_id        = aws_appautoscaling_target.this[0].resource_id
  scalable_dimension = aws_appautoscaling_target.this[0].scalable_dimension

  target_tracking_scaling_policy_configuration {
    target_value       = var.queue_scaling.target_percent
    scale_in_cooldown  = 600
    scale_out_cooldown = 60

    customized_metric_specification {
      dynamic "metrics" {
        for_each = var.queue_scaling.busy_metrics
        content {
          id          = "busy${metrics.key}"
          return_data = false
          metric_stat {
            stat = "Maximum"
            metric {
              namespace   = var.queue_scaling.namespace
              metric_name = metrics.value
              dynamic "dimensions" {
                for_each = var.queue_scaling.dimensions
                content {
                  name  = dimensions.key
                  value = dimensions.value
                }
              }
            }
          }
        }
      }

      metrics {
        id          = "tasks"
        return_data = false
        metric_stat {
          stat = "Average"
          metric {
            namespace   = "ECS/ContainerInsights"
            metric_name = "RunningTaskCount"
            dimensions {
              name  = "ClusterName"
              value = var.cluster_name
            }
            dimensions {
              name  = "ServiceName"
              value = aws_ecs_service.this[0].name
            }
          }
        }
      }

      metrics {
        id          = "utilization"
        label       = "Phần trăm sức chứa runner đang dùng"
        expression  = "100 * (${join(" + ", [for index, _ in var.queue_scaling.busy_metrics : "busy${index}"])}) / (tasks * ${var.queue_scaling.capacity_per_task})"
        return_data = true
      }
    }
  }
}

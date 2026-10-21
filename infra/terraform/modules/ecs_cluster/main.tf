# Cluster ECS của một môi trường (Spec 100 §3.2): Fargate + Fargate Spot, Container Insights, ECS Exec có log và mã
# hóa, namespace Service Connect cho gọi nội bộ (api/worker → MCP server).

resource "aws_cloudwatch_log_group" "exec" {
  #checkov:skip=CKV_AWS_338:Thời gian giữ log là biến của môi trường: production 365 ngày, staging 30 ngày để tiết kiệm.
  name              = "/cai/${var.name}/ecs-exec"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.ops_kms_key_arn
}

resource "aws_service_discovery_http_namespace" "this" {
  name        = "${var.name}.internal"
  description = "Service Connect namespace for ${var.name}"
}

resource "aws_ecs_cluster" "this" {
  name = var.name

  setting {
    name  = "containerInsights"
    value = "enhanced"
  }

  configuration {
    execute_command_configuration {
      kms_key_id = var.ops_kms_key_arn
      logging    = "OVERRIDE"

      log_configuration {
        cloud_watch_encryption_enabled = true
        cloud_watch_log_group_name     = aws_cloudwatch_log_group.exec.name
      }
    }
  }

  service_connect_defaults {
    namespace = aws_service_discovery_http_namespace.this.arn
  }
}

resource "aws_ecs_cluster_capacity_providers" "this" {
  cluster_name       = aws_ecs_cluster.this.name
  capacity_providers = ["FARGATE", "FARGATE_SPOT"]

  default_capacity_provider_strategy {
    capacity_provider = "FARGATE"
    weight            = 1
    base              = 1
  }
}

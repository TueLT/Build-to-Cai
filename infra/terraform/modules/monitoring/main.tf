# Cảnh báo và dashboard của một môi trường (Spec 100 §3.9, check A6). Cảnh báo đi vào SNS topic mã hóa KMS, topic gửi
# email cho owner (owner xác nhận subscription một lần). Metric của app đến từ hai nguồn:
# - Metric filter trên log JSON (dòng `"level": "ERROR"` của api/worker).
# - EMF do worker ghi ra log mỗi phút (namespace `cAI`, dimension `Environment`): QueuedRequests,
#   OldestQueuedRequestAgeSeconds, ActiveRequests, ClaimableRequests (autoscaling worker, Spec 104 §7), EmailOutboxPending,
#   EmailOutboxDead; ModelCostUSD do lớp model (step 4) ghi.

locals {
  namespace     = "cAI"
  dimension     = { Environment = var.environment }
  alarm_actions = [aws_sns_topic.alerts.arn]
}

resource "aws_sns_topic" "alerts" {
  name              = "${var.name}-alerts"
  kms_master_key_id = var.ops_kms_key_arn
}

data "aws_iam_policy_document" "alerts" {
  statement {
    sid       = "AllowAlarmPublishers"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com", "budgets.amazonaws.com", "costalerts.amazonaws.com", "ses.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "alerts" {
  arn    = aws_sns_topic.alerts.arn
  policy = data.aws_iam_policy_document.alerts.json
}

resource "aws_sns_topic_subscription" "email" {
  for_each  = toset(var.alert_emails)
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = each.value
}

# --- Metric từ log ---

resource "aws_cloudwatch_log_metric_filter" "errors" {
  for_each       = var.app_log_groups
  name           = "${var.name}-${each.key}-errors"
  log_group_name = each.value
  pattern        = "{ $.level = \"ERROR\" }"

  metric_transformation {
    name      = "ErrorLogs"
    namespace = local.namespace
    value     = "1"
    unit      = "Count"
    dimensions = {
      Environment = "$.environment"
    }
  }
}

# --- Cảnh báo ---

resource "aws_cloudwatch_metric_alarm" "api_5xx" {
  alarm_name          = "${var.name}-api-5xx"
  alarm_description   = "API trả 5xx. Runbook: docs/deployment/aws/alarms.md#api-5xx"
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HTTPCode_Target_5XX_Count"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.api_target_group_arn_suffix }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = var.api_5xx_threshold
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "api_latency" {
  alarm_name          = "${var.name}-api-latency-p95"
  alarm_description   = "p95 thời gian phản hồi của API vượt ngưỡng. Runbook: docs/deployment/aws/alarms.md#api-latency"
  namespace           = "AWS/ApplicationELB"
  metric_name         = "TargetResponseTime"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.api_target_group_arn_suffix }
  extended_statistic  = "p95"
  period              = 300
  evaluation_periods  = 3
  datapoints_to_alarm = 2
  threshold           = var.api_p95_seconds
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "api_unhealthy" {
  alarm_name          = "${var.name}-api-no-healthy-targets"
  alarm_description   = "Không còn task API khỏe sau ALB. Runbook: docs/deployment/aws/alarms.md#api-unhealthy"
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HealthyHostCount"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.api_target_group_arn_suffix }
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "worker_running" {
  alarm_name          = "${var.name}-worker-not-running"
  alarm_description   = "Không có task worker nào chạy: request không được xử lý. Runbook: docs/deployment/aws/alarms.md#worker"
  namespace           = "ECS/ContainerInsights"
  metric_name         = "RunningTaskCount"
  dimensions          = { ClusterName = var.cluster_name, ServiceName = var.worker_service_name }
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 5
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "queue_age" {
  alarm_name          = "${var.name}-queue-oldest-age"
  alarm_description   = "Request xếp hàng quá lâu (worker chậm hoặc kẹt). Runbook: docs/deployment/aws/alarms.md#queue"
  namespace           = local.namespace
  metric_name         = "OldestQueuedRequestAgeSeconds"
  dimensions          = local.dimension
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  threshold           = var.queue_age_seconds
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "errors" {
  alarm_name          = "${var.name}-error-logs"
  alarm_description   = "Nhiều dòng log ERROR ở api/worker. Runbook: docs/deployment/aws/alarms.md#errors"
  namespace           = local.namespace
  metric_name         = "ErrorLogs"
  dimensions          = local.dimension
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = var.error_logs_threshold
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "email_dead" {
  alarm_name          = "${var.name}-email-dead-letters"
  alarm_description   = "Email gửi thất bại hết số lần thử. Runbook: docs/deployment/aws/alarms.md#email"
  namespace           = local.namespace
  metric_name         = "EmailOutboxDead"
  dimensions          = local.dimension
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "model_cost" {
  alarm_name          = "${var.name}-model-cost-hourly"
  alarm_description   = "Chi phí model trong một giờ vượt ngưỡng. Runbook: docs/deployment/aws/alarms.md#cost"
  namespace           = local.namespace
  metric_name         = "ModelCostUSD"
  dimensions          = local.dimension
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = var.model_cost_hourly_usd
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "db_cpu" {
  alarm_name          = "${var.name}-db-cpu"
  alarm_description   = "CPU của RDS cao kéo dài. Runbook: docs/deployment/aws/alarms.md#database"
  namespace           = "AWS/RDS"
  metric_name         = "CPUUtilization"
  dimensions          = { DBInstanceIdentifier = var.db_instance_identifier }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "db_storage" {
  alarm_name          = "${var.name}-db-free-storage"
  alarm_description   = "Dung lượng trống của RDS thấp. Runbook: docs/deployment/aws/alarms.md#database"
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  dimensions          = { DBInstanceIdentifier = var.db_instance_identifier }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 1
  threshold           = var.db_free_storage_bytes
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "db_memory" {
  alarm_name          = "${var.name}-db-freeable-memory"
  alarm_description   = "Bộ nhớ trống của RDS thấp. Runbook: docs/deployment/aws/alarms.md#database"
  namespace           = "AWS/RDS"
  metric_name         = "FreeableMemory"
  dimensions          = { DBInstanceIdentifier = var.db_instance_identifier }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 3
  threshold           = var.db_freeable_memory_bytes
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "db_connections" {
  alarm_name          = "${var.name}-db-connections"
  alarm_description   = "Số kết nối PostgreSQL gần trần. Runbook: docs/deployment/aws/alarms.md#database"
  namespace           = "AWS/RDS"
  metric_name         = "DatabaseConnections"
  dimensions          = { DBInstanceIdentifier = var.db_instance_identifier }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 2
  threshold           = var.db_connections_threshold
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "ses_bounce" {
  count               = var.ses_enabled ? 1 : 0
  alarm_name          = "${var.name}-ses-bounce-rate"
  alarm_description   = "Tỉ lệ bounce của SES cao (SES có thể khóa gửi ở 10%). Runbook: docs/deployment/aws/alarms.md#email"
  namespace           = "AWS/SES"
  metric_name         = "Reputation.BounceRate"
  statistic           = "Maximum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 0.04
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

# --- Dashboard ---

resource "aws_cloudwatch_dashboard" "this" {
  dashboard_name = var.name
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric", x = 0, y = 0, width = 12, height = 6
        properties = {
          title  = "API: requests and 5xx"
          region = var.region
          stat   = "Sum"
          period = 60
          metrics = [
            ["AWS/ApplicationELB", "RequestCount", "LoadBalancer", var.alb_arn_suffix, "TargetGroup", var.api_target_group_arn_suffix],
            [".", "HTTPCode_Target_5XX_Count", ".", ".", ".", "."],
            [".", "HTTPCode_Target_4XX_Count", ".", ".", ".", "."],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 0, width = 12, height = 6
        properties = {
          title  = "API: response time p50/p95/p99"
          region = var.region
          period = 60
          metrics = [
            ["AWS/ApplicationELB", "TargetResponseTime", "LoadBalancer", var.alb_arn_suffix, "TargetGroup", var.api_target_group_arn_suffix, { stat = "p50" }],
            ["...", { stat = "p95" }],
            ["...", { stat = "p99" }],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 6, width = 12, height = 6
        properties = {
          title  = "Queue and email"
          region = var.region
          period = 60
          stat   = "Maximum"
          metrics = [
            [local.namespace, "QueuedRequests", "Environment", var.environment],
            [".", "OldestQueuedRequestAgeSeconds", ".", "."],
            [".", "ActiveRequests", ".", "."],
            [".", "ClaimableRequests", ".", "."],
            [".", "EmailOutboxPending", ".", "."],
            [".", "EmailOutboxDead", ".", "."],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 6, width = 12, height = 6
        properties = {
          title  = "Errors and model cost"
          region = var.region
          period = 300
          stat   = "Sum"
          metrics = [
            [local.namespace, "ErrorLogs", "Environment", var.environment],
            [".", "ModelCostUSD", ".", "."],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 12, width = 12, height = 6
        properties = {
          title  = "ECS CPU and memory"
          region = var.region
          period = 60
          stat   = "Average"
          metrics = flatten([for service in var.service_names : [
            ["ECS/ContainerInsights", "CpuUtilized", "ClusterName", var.cluster_name, "ServiceName", service],
            [".", "MemoryUtilized", ".", ".", ".", "."],
          ]])
        }
      },
      {
        type = "metric", x = 12, y = 12, width = 12, height = 6
        properties = {
          title  = "Database"
          region = var.region
          period = 60
          stat   = "Average"
          metrics = [
            ["AWS/RDS", "CPUUtilization", "DBInstanceIdentifier", var.db_instance_identifier],
            [".", "DatabaseConnections", ".", "."],
            [".", "ReadLatency", ".", "."],
            [".", "WriteLatency", ".", "."],
          ]
        }
      },
    ]
  })
}

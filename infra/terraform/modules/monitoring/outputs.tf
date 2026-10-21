output "alerts_topic_arn" {
  description = "SNS topic cảnh báo."
  value       = aws_sns_topic.alerts.arn
}

output "dashboard_name" {
  description = "Dashboard CloudWatch."
  value       = aws_cloudwatch_dashboard.this.dashboard_name
}

output "alarm_names" {
  description = "Tên các cảnh báo (drill A6 bật thử một cái)."
  value = [
    aws_cloudwatch_metric_alarm.api_5xx.alarm_name,
    aws_cloudwatch_metric_alarm.api_latency.alarm_name,
    aws_cloudwatch_metric_alarm.api_unhealthy.alarm_name,
    aws_cloudwatch_metric_alarm.worker_running.alarm_name,
    aws_cloudwatch_metric_alarm.queue_age.alarm_name,
    aws_cloudwatch_metric_alarm.errors.alarm_name,
    aws_cloudwatch_metric_alarm.email_dead.alarm_name,
    aws_cloudwatch_metric_alarm.model_cost.alarm_name,
    aws_cloudwatch_metric_alarm.db_cpu.alarm_name,
    aws_cloudwatch_metric_alarm.db_storage.alarm_name,
    aws_cloudwatch_metric_alarm.db_memory.alarm_name,
    aws_cloudwatch_metric_alarm.db_connections.alarm_name,
  ]
}

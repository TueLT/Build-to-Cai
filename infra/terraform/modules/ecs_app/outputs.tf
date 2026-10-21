output "task_definition_family" {
  description = "Family của task definition (workflow deploy đăng ký revision mới vào đây)."
  value       = aws_ecs_task_definition.this.family
}

output "task_definition_arn" {
  description = "ARN revision do Terraform đăng ký."
  value       = aws_ecs_task_definition.this.arn
}

output "service_name" {
  description = "Tên ECS service (null khi chỉ là task)."
  value       = var.create_service ? aws_ecs_service.this[0].name : null
}

output "security_group_id" {
  description = "Security group của task."
  value       = aws_security_group.this.id
}

output "task_role_arn" {
  description = "Role của task."
  value       = aws_iam_role.task.arn
}

output "task_role_name" {
  description = "Tên role của task."
  value       = aws_iam_role.task.name
}

output "execution_role_arn" {
  description = "Execution role (pull image, đọc secret được inject)."
  value       = aws_iam_role.execution.arn
}

output "log_group_name" {
  description = "Log group của app."
  value       = aws_cloudwatch_log_group.this.name
}

output "container_name" {
  description = "Tên container chính."
  value       = var.container_name
}

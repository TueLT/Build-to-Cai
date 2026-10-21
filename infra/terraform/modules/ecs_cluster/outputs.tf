output "cluster_arn" {
  description = "ARN cluster."
  value       = aws_ecs_cluster.this.arn
}

output "cluster_name" {
  description = "Tên cluster."
  value       = aws_ecs_cluster.this.name
}

output "service_connect_namespace_arn" {
  description = "Namespace Service Connect."
  value       = aws_service_discovery_http_namespace.this.arn
}

output "vpc_id" {
  description = "Id của VPC."
  value       = aws_vpc.this.id
}

output "cidr_block" {
  description = "CIDR của VPC."
  value       = aws_vpc.this.cidr_block
}

output "app_subnet_ids" {
  description = "Subnet private-app (ECS task, ALB nội bộ)."
  value       = aws_subnet.app[*].id
}

output "data_subnet_ids" {
  description = "Subnet private-data (RDS)."
  value       = aws_subnet.data[*].id
}

output "public_subnet_ids" {
  description = "Subnet public (chỉ NAT gateway)."
  value       = aws_subnet.public[*].id
}

output "nat_public_ips" {
  description = "IP ra internet của các NAT gateway (để allowlist ở dịch vụ ngoài nếu cần)."
  value       = aws_eip.nat[*].public_ip
}

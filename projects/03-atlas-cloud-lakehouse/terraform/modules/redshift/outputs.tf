output "namespace_name" {
  value = aws_redshiftserverless_namespace.this.namespace_name
}

output "workgroup_name" {
  value = aws_redshiftserverless_workgroup.this.workgroup_name
}

output "workgroup_arn" {
  value = aws_redshiftserverless_workgroup.this.arn
}

output "endpoint" {
  description = "Dirección DNS privada del workgroup."
  value       = try(aws_redshiftserverless_workgroup.this.endpoint[0].address, null)
}

output "port" {
  description = "Puerto SQL (5439)."
  value       = aws_redshiftserverless_workgroup.this.port
}

output "database_name" {
  value = aws_redshiftserverless_namespace.this.db_name
}

output "admin_username" {
  value = aws_redshiftserverless_namespace.this.admin_username
}

output "admin_password_secret_arn" {
  description = "ARN del secreto gestionado; el valor no se expone."
  value       = aws_redshiftserverless_namespace.this.admin_password_secret_arn
}

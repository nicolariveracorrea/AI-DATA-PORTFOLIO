output "database_names" {
  value = { for layer, database in aws_glue_catalog_database.this : layer => database.name }
}

output "job_names" {
  value = { for layer, job in aws_glue_job.this : layer => job.name }
}

output "crawler_names" {
  value = { for layer, crawler in aws_glue_crawler.this : layer => crawler.name }
}

output "workflow_name" {
  value = var.enable_workflow ? aws_glue_workflow.this[0].name : null
}

output "security_configuration_name" {
  value = aws_glue_security_configuration.this.name
}

output "scripts_prefix_uri" {
  value = "s3://${var.raw_bucket_id}/_glue/scripts/"
}

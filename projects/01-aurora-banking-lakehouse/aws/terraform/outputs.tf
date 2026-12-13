output "lakehouse_bucket" {
  description = "S3 bucket holding raw, bronze, silver and gold data."
  value       = aws_s3_bucket.lakehouse.id
}

output "lakehouse_bucket_arn" {
  description = "ARN of the lakehouse bucket."
  value       = aws_s3_bucket.lakehouse.arn
}

output "glue_database" {
  description = "Glue catalog database name."
  value       = aws_glue_catalog_database.aurora.name
}

output "glue_job_name" {
  description = "Glue PySpark job name."
  value       = aws_glue_job.aurora.name
}

output "glue_crawler_names" {
  description = "Glue crawlers that catalog the gold tables."
  value       = { for table, crawler in aws_glue_crawler.gold : table => crawler.name }
}

output "warehouse_uri" {
  description = "S3 URI passed to the Glue job."
  value       = "s3://${aws_s3_bucket.lakehouse.id}/warehouse"
}

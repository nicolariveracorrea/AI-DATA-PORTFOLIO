output "glue_job_role_arn" {
  value = aws_iam_role.glue_job.arn
}

output "glue_job_role_name" {
  value = aws_iam_role.glue_job.name
}

output "glue_crawler_role_arn" {
  value = aws_iam_role.glue_crawler.arn
}

output "glue_crawler_role_name" {
  value = aws_iam_role.glue_crawler.name
}

output "redshift_role_arn" {
  value = aws_iam_role.redshift.arn
}

output "redshift_role_name" {
  value = aws_iam_role.redshift.name
}

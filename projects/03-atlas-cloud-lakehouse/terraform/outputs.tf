output "aws_account_id" {
  description = "Cuenta AWS resuelta en plan/apply."
  value       = local.account_id
}

output "s3_raw_bucket" {
  value = module.s3.raw_bucket_id
}

output "s3_raw_bucket_arn" {
  value = module.s3.raw_bucket_arn
}

output "s3_curated_bucket" {
  value = module.s3.curated_bucket_id
}

output "s3_curated_bucket_arn" {
  value = module.s3.curated_bucket_arn
}

output "s3_logs_bucket" {
  value = module.s3.logs_bucket_id
}

output "s3_kms_key_arn" {
  value = module.s3.kms_key_arn
}

output "s3_kms_key_alias" {
  value = module.s3.kms_key_alias
}

output "glue_database_names" {
  description = "Bases Glue raw/silver/gold creadas por Terraform."
  value       = module.glue.database_names
}

output "glue_job_names" {
  value = module.glue.job_names
}

output "glue_crawler_names" {
  value = module.glue.crawler_names
}

output "glue_workflow_name" {
  value = module.glue.workflow_name
}

output "glue_security_configuration" {
  value = module.glue.security_configuration_name
}

output "glue_job_role_arn" {
  value = module.iam.glue_job_role_arn
}

output "glue_crawler_role_arn" {
  value = module.iam.glue_crawler_role_arn
}

output "redshift_iam_role_arn" {
  description = "Pasar como -v iam_role=... a los scripts SQL."
  value       = module.iam.redshift_role_arn
}

output "redshift_endpoint" {
  description = "Endpoint del workgroup; usar con psql -h y -p 5439."
  value       = module.redshift.endpoint
}

output "redshift_port" {
  value = module.redshift.port
}

output "redshift_database_name" {
  value = module.redshift.database_name
}

output "redshift_admin_username" {
  value = module.redshift.admin_username
}

output "redshift_admin_secret_arn" {
  description = "ARN del secreto de contraseña administrada por AWS; nunca contiene la contraseña en el output."
  value       = module.redshift.admin_password_secret_arn
}

output "redshift_workgroup_name" {
  value = module.redshift.workgroup_name
}

output "redshift_copy_s3_uri" {
  description = "URI de silver para COPY en Redshift."
  value       = "s3://${module.s3.curated_bucket_id}/${local.silver_prefix}"
}

output "redshift_quarantine_s3_uri" {
  description = "URI de cuarentena silver para carga operativa."
  value       = "s3://${module.s3.curated_bucket_id}/${local.quarantine_silver_prefix}"
}

output "redshift_spectrum_glue_database" {
  description = "Base Glue que consume el external schema de Spectrum."
  value       = local.glue_database_names.gold
}

output "network_vpc_id" {
  value = module.network.vpc_id
}

output "network_private_subnet_ids" {
  value = module.network.private_subnet_ids
}

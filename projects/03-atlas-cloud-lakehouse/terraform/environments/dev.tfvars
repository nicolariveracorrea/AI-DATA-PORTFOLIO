project_name = "atlas"
environment  = "dev"
aws_region   = "us-east-1"

vpc_cidr = "10.40.0.0/16"

create_kms_key       = true
raw_retention_days   = 365
curated_ia_days      = 90
curated_glacier_days = 180
force_destroy        = false

glue_version             = "4.0"
glue_worker_type         = "G.1X"
glue_number_of_workers   = 2
glue_job_timeout_minutes = 30
crawler_schedule         = ""
enable_workflow          = true

redshift_admin_username    = "atlas_admin"
redshift_database_name     = "atlas"
redshift_base_capacity     = 8
redshift_max_capacity      = 32
enable_redshift_audit_logs = true

tags = {
  Owner      = "data-platform"
  CostCenter = "portfolio-demo"
  Purpose    = "demo"
}

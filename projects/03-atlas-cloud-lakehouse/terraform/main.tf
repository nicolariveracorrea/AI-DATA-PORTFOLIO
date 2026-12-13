module "s3" {
  source = "./modules/s3"

  project_name         = var.project_name
  environment          = var.environment
  account_id           = local.account_id
  aws_region           = var.aws_region
  create_kms_key       = var.create_kms_key
  kms_key_arn          = var.kms_key_arn
  raw_retention_days   = var.raw_retention_days
  curated_ia_days      = var.curated_ia_days
  curated_glacier_days = var.curated_glacier_days
  force_destroy        = var.force_destroy

  tags = local.common_tags
}

module "network" {
  source = "./modules/network"

  project_name   = var.project_name
  environment    = var.environment
  aws_region     = var.aws_region
  vpc_cidr       = var.vpc_cidr
  s3_bucket_arns = [module.s3.raw_bucket_arn, module.s3.curated_bucket_arn, module.s3.logs_bucket_arn]

  tags = local.common_tags
}

module "iam" {
  source = "./modules/iam"

  project_name        = var.project_name
  environment         = var.environment
  account_id          = local.account_id
  partition           = local.partition
  aws_region          = var.aws_region
  raw_bucket_arn      = module.s3.raw_bucket_arn
  curated_bucket_arn  = module.s3.curated_bucket_arn
  kms_key_arn         = module.s3.kms_key_arn
  glue_database_names = local.glue_database_names

  tags = local.common_tags
}

module "glue" {
  source = "./modules/glue"

  project_name          = var.project_name
  environment           = var.environment
  name_prefix           = local.name_prefix
  raw_bucket_id         = module.s3.raw_bucket_id
  raw_bucket_arn        = module.s3.raw_bucket_arn
  curated_bucket_id     = module.s3.curated_bucket_id
  curated_bucket_arn    = module.s3.curated_bucket_arn
  kms_key_arn           = module.s3.kms_key_arn
  glue_job_role_arn     = module.iam.glue_job_role_arn
  glue_crawler_role_arn = module.iam.glue_crawler_role_arn
  database_names        = local.glue_database_names

  scripts_dir              = local.glue_scripts_dir
  raw_prefix               = local.raw_prefix
  bronze_prefix            = local.bronze_prefix
  silver_prefix            = local.silver_prefix
  gold_prefix              = local.gold_prefix
  quarantine_bronze_prefix = local.quarantine_bronze_prefix
  quarantine_silver_prefix = local.quarantine_silver_prefix

  glue_version        = var.glue_version
  worker_type         = var.glue_worker_type
  number_of_workers   = var.glue_number_of_workers
  job_timeout_minutes = var.glue_job_timeout_minutes
  crawler_schedule    = var.crawler_schedule
  enable_workflow     = var.enable_workflow

  tags = local.common_tags
}

module "redshift" {
  source = "./modules/redshift"

  name_prefix        = local.name_prefix
  namespace_name     = local.redshift_namespace_name
  workgroup_name     = local.redshift_workgroup_name
  database_name      = var.redshift_database_name
  admin_username     = var.redshift_admin_username
  subnet_ids         = module.network.private_subnet_ids
  security_group_ids = [module.network.redshift_security_group_id]
  iam_role_arn       = module.iam.redshift_role_arn
  base_capacity      = var.redshift_base_capacity
  max_capacity       = var.redshift_max_capacity
  enable_audit_logs  = var.enable_redshift_audit_logs
  kms_key_arn        = var.redshift_kms_key_arn

  tags = local.common_tags
}

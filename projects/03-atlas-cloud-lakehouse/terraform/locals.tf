locals {
  name_prefix      = "${var.project_name}-${var.environment}"
  glue_name_prefix = "${replace(var.project_name, "-", "_")}_${var.environment}"
  account_id       = data.aws_caller_identity.current.account_id
  partition        = data.aws_partition.current.partition

  common_tags = merge(
    {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "terraform"
      Repository  = "ai-data-portfolio/03-atlas-cloud-lakehouse"
    },
    var.tags,
  )

  glue_database_names = {
    raw    = "${local.glue_name_prefix}_raw"
    silver = "${local.glue_name_prefix}_silver"
    gold   = "${local.glue_name_prefix}_gold"
  }

  raw_prefix               = "orders/"
  bronze_prefix            = "bronze/orders/"
  silver_prefix            = "silver/orders/"
  gold_prefix              = "gold/daily_sales/"
  quarantine_bronze_prefix = "quarantine/bronze_orders/"
  quarantine_silver_prefix = "quarantine/silver_orders/"
  glue_scripts_dir         = "${path.module}/../glue_jobs"

  redshift_namespace_name = "${local.name_prefix}-namespace"
  redshift_workgroup_name = "${local.name_prefix}-workgroup"
}

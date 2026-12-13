locals {
  job_names = {
    bronze = "${var.name_prefix}-bronze"
    silver = "${var.name_prefix}-silver"
    gold   = "${var.name_prefix}-gold"
  }

  crawler_names = {
    raw    = "${var.name_prefix}-raw-crawler"
    silver = "${var.name_prefix}-silver-crawler"
    gold   = "${var.name_prefix}-gold-crawler"
  }

  database_locations = {
    raw    = "s3://${var.raw_bucket_id}/${var.raw_prefix}"
    silver = "s3://${var.curated_bucket_id}/${var.silver_prefix}"
    gold   = "s3://${var.curated_bucket_id}/${var.gold_prefix}"
  }

  crawler_specs = {
    raw = {
      database = var.database_names["raw"]
      path     = "s3://${var.raw_bucket_id}/${var.raw_prefix}"
    }
    silver = {
      database = var.database_names["silver"]
      path     = "s3://${var.curated_bucket_id}/${var.silver_prefix}"
    }
    gold = {
      database = var.database_names["gold"]
      path     = "s3://${var.curated_bucket_id}/${var.gold_prefix}"
    }
  }

  extra_py_files = join(",", [
    "s3://${var.raw_bucket_id}/_glue/scripts/atlas_core.py",
    "s3://${var.raw_bucket_id}/_glue/scripts/spark_pipeline.py",
  ])

  # --JOB_NAME lo inyecta AWS Glue y no debe declararse (es un argumento
  # interno). Los wrappers lo resuelven con getResolvedOptions.
  # --enable-metrics es presence-based: vacío, no "true".
  common_args = {
    "--enable-metrics"                   = ""
    "--enable-continuous-cloudwatch-log" = "true"
    "--enable-auto-scaling"              = "true"
    "--job-bookmark-option"              = "job-bookmark-disable"
    "--job-language"                     = "python"
    "--TempDir"                          = "s3://${var.raw_bucket_id}/_glue/tmp/"
    "--extra-py-files"                   = local.extra_py_files
    "--WRITE_MODE"                       = "overwrite"
  }

  job_specs = {
    bronze = {
      script = "bronze_job.py"
      args = {
        "--RAW_BUCKET"        = var.raw_bucket_id
        "--CURATED_BUCKET"    = var.curated_bucket_id
        "--RAW_PREFIX"        = var.raw_prefix
        "--BRONZE_PREFIX"     = var.bronze_prefix
        "--QUARANTINE_PREFIX" = var.quarantine_bronze_prefix
      }
    }
    silver = {
      script = "silver_job.py"
      args = {
        "--CURATED_BUCKET"    = var.curated_bucket_id
        "--BRONZE_PREFIX"     = var.bronze_prefix
        "--SILVER_PREFIX"     = var.silver_prefix
        "--QUARANTINE_PREFIX" = var.quarantine_silver_prefix
      }
    }
    gold = {
      script = "gold_job.py"
      args = {
        "--CURATED_BUCKET" = var.curated_bucket_id
        "--SILVER_PREFIX"  = var.silver_prefix
        "--GOLD_PREFIX"    = var.gold_prefix
      }
    }
  }
}

resource "aws_glue_catalog_database" "this" {
  for_each = var.database_names

  name         = each.value
  description  = "ATLAS ${var.environment} capa ${each.key}"
  location_uri = local.database_locations[each.key]

  tags = merge(var.tags, { Name = each.value, Layer = each.key })
}

resource "aws_glue_security_configuration" "this" {
  name = "${var.name_prefix}-glue-security"

  encryption_configuration {
    s3_encryption {
      s3_encryption_mode = var.kms_key_arn == null ? "SSE-S3" : "SSE-KMS"
      kms_key_arn        = var.kms_key_arn
    }

    cloudwatch_encryption {
      cloudwatch_encryption_mode = "DISABLED"
    }

    job_bookmarks_encryption {
      job_bookmarks_encryption_mode = "DISABLED"
    }
  }
}

resource "aws_s3_object" "scripts" {
  for_each = fileset(var.scripts_dir, "*.py")

  bucket       = var.raw_bucket_id
  key          = "_glue/scripts/${each.value}"
  source       = "${var.scripts_dir}/${each.value}"
  etag         = filemd5("${var.scripts_dir}/${each.value}")
  content_type = "text/x-python"

  tags = merge(var.tags, { Purpose = "glue-script" })
}

resource "aws_cloudwatch_log_group" "jobs" {
  for_each = local.job_names

  name              = "/aws-glue/jobs/${each.value}"
  retention_in_days = 14

  tags = merge(var.tags, { Name = each.value })
}

resource "aws_glue_crawler" "this" {
  for_each = local.crawler_specs

  name                   = local.crawler_names[each.key]
  description            = "Cataloga ${each.value.path}"
  role                   = var.glue_crawler_role_arn
  database_name          = each.value.database
  security_configuration = aws_glue_security_configuration.this.name
  schedule               = var.crawler_schedule != "" ? var.crawler_schedule : null

  s3_target {
    path = each.value.path
  }

  schema_change_policy {
    update_behavior = "UPDATE_IN_DATABASE"
    delete_behavior = "LOG"
  }

  recrawl_policy {
    recrawl_behavior = "CRAWL_EVERYTHING"
  }

  configuration = jsonencode({
    Version = 1.0
    CrawlerOutput = {
      Partitions = {
        AddOrUpdateBehavior = "InheritFromTable"
      }
      Tables = {
        AddOrUpdateBehavior = "MergeNewColumns"
      }
    }
  })

  tags = merge(var.tags, { Layer = each.key })
}

resource "aws_glue_job" "this" {
  for_each = local.job_specs

  name                   = local.job_names[each.key]
  description            = "ATLAS ${each.key}: transformación batch sobre S3 curado"
  role_arn               = var.glue_job_role_arn
  glue_version           = var.glue_version
  worker_type            = var.worker_type
  number_of_workers      = var.number_of_workers
  timeout                = var.job_timeout_minutes
  max_retries            = 0
  security_configuration = aws_glue_security_configuration.this.name

  command {
    name            = "glueetl"
    script_location = "s3://${var.raw_bucket_id}/_glue/scripts/${each.value.script}"
    python_version  = "3"
  }

  default_arguments = merge(
    local.common_args,
    each.value.args,
    {
      "--continuous-log-logGroup" = aws_cloudwatch_log_group.jobs[each.key].name
    },
  )

  execution_property {
    max_concurrent_runs = 1
  }

  tags = merge(var.tags, { Layer = each.key })

  depends_on = [
    aws_s3_object.scripts,
    aws_glue_security_configuration.this,
  ]
}

resource "aws_glue_workflow" "this" {
  count = var.enable_workflow ? 1 : 0

  name        = "${var.name_prefix}-workflow"
  description = "Orquestación on-demand bronze -> silver -> gold de ATLAS"

  tags = var.tags
}

resource "aws_glue_trigger" "bronze_on_demand" {
  count = var.enable_workflow ? 1 : 0

  name          = "${var.name_prefix}-bronze-on-demand"
  type          = "ON_DEMAND"
  workflow_name = aws_glue_workflow.this[0].name

  actions {
    job_name = aws_glue_job.this["bronze"].name
  }
}

resource "aws_glue_trigger" "silver_after_bronze" {
  count = var.enable_workflow ? 1 : 0

  name          = "${var.name_prefix}-silver-after-bronze"
  type          = "CONDITIONAL"
  workflow_name = aws_glue_workflow.this[0].name

  predicate {
    conditions {
      job_name = aws_glue_job.this["bronze"].name
      state    = "SUCCEEDED"
    }
  }

  actions {
    job_name = aws_glue_job.this["silver"].name
  }
}

resource "aws_glue_trigger" "gold_after_silver" {
  count = var.enable_workflow ? 1 : 0

  name          = "${var.name_prefix}-gold-after-silver"
  type          = "CONDITIONAL"
  workflow_name = aws_glue_workflow.this[0].name

  predicate {
    conditions {
      job_name = aws_glue_job.this["silver"].name
      state    = "SUCCEEDED"
    }
  }

  actions {
    job_name = aws_glue_job.this["gold"].name
  }
}

locals {
  common_tags = merge(
    {
      Project     = "AURORA"
      Environment = var.environment
      ManagedBy   = "terraform"
      DataClass   = "synthetic"
    },
    var.tags
  )

  bucket_name = var.bucket_name != "" ? var.bucket_name : join("-", [
    var.project_name,
    var.environment,
    data.aws_caller_identity.current.account_id,
    data.aws_region.current.name,
  ])
  database_name = "${var.project_name}_${var.environment}"
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

resource "aws_s3_bucket" "lakehouse" {
  bucket        = local.bucket_name
  force_destroy = var.force_destroy

  tags = {
    Name = local.bucket_name
  }
}

resource "aws_s3_bucket_versioning" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }

    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_ownership_controls" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  rule {
    object_ownership = "ObjectWriter"
  }
}

resource "aws_s3_bucket_public_access_block" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id

  rule {
    id     = "lakehouse-tiering"
    status = "Enabled"

    filter {
      prefix = "warehouse/"
    }

    transition {
      days          = var.transition_ia_days
      storage_class = "STANDARD_IA"
    }

    transition {
      days          = var.transition_glacier_days
      storage_class = "GLACIER"
    }

    noncurrent_version_expiration {
      noncurrent_days = var.noncurrent_version_expiration_days
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  rule {
    id     = "expire-delete-markers"
    status = "Enabled"

    filter {}

    expiration {
      expired_object_delete_marker = true
    }
  }
}

data "aws_iam_policy_document" "tls_only" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.lakehouse.arn,
      "${aws_s3_bucket.lakehouse.arn}/*",
    ]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "lakehouse" {
  bucket = aws_s3_bucket.lakehouse.id
  policy = data.aws_iam_policy_document.tls_only.json
}

resource "aws_glue_catalog_database" "aurora" {
  name        = local.database_name
  description = "AURORA synthetic banking lakehouse catalog"
}

data "aws_iam_policy_document" "glue_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["glue.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "glue" {
  name               = "${var.project_name}-${var.environment}-glue-role"
  assume_role_policy = data.aws_iam_policy_document.glue_assume_role.json
}

data "aws_iam_policy_document" "glue" {
  statement {
    sid = "LakehouseBucket"

    actions = [
      "s3:AbortMultipartUpload",
      "s3:DeleteObject",
      "s3:GetBucketLocation",
      "s3:GetObject",
      "s3:ListBucket",
      "s3:PutObject",
    ]

    resources = [
      aws_s3_bucket.lakehouse.arn,
      "${aws_s3_bucket.lakehouse.arn}/*",
    ]
  }

  statement {
    sid = "GlueCatalog"

    actions = [
      "glue:BatchCreatePartition",
      "glue:BatchDeletePartition",
      "glue:CreatePartition",
      "glue:CreateTable",
      "glue:DeleteTable",
      "glue:GetDatabase",
      "glue:GetPartition",
      "glue:GetPartitions",
      "glue:GetTable",
      "glue:GetTableVersion",
      "glue:GetTableVersions",
      "glue:GetTables",
      "glue:UpdatePartition",
      "glue:UpdateTable",
    ]

    resources = [
      "arn:aws:glue:${var.aws_region}:${data.aws_caller_identity.current.account_id}:catalog",
      "arn:aws:glue:${var.aws_region}:${data.aws_caller_identity.current.account_id}:database/${aws_glue_catalog_database.aurora.name}",
      "arn:aws:glue:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${aws_glue_catalog_database.aurora.name}/*",
    ]
  }

  statement {
    sid = "GlueLogs"

    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]

    resources = [
      "arn:aws:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:/aws-glue/*",
    ]
  }
}

resource "aws_iam_role_policy" "glue" {
  name   = "${var.project_name}-${var.environment}-glue-policy"
  role   = aws_iam_role.glue.id
  policy = data.aws_iam_policy_document.glue.json
}

resource "aws_s3_object" "glue_script" {
  bucket       = aws_s3_bucket.lakehouse.id
  key          = "scripts/aurora_glue_job.py"
  source       = "${path.module}/../glue/aurora_glue_job.py"
  etag         = filemd5("${path.module}/../glue/aurora_glue_job.py")
  content_type = "text/x-python"
}

resource "aws_s3_object" "glue_bundle" {
  bucket       = aws_s3_bucket.lakehouse.id
  key          = "artifacts/aurora-glue.zip"
  source       = "${path.module}/../../dist/aurora-glue.zip"
  etag         = filemd5("${path.module}/../../dist/aurora-glue.zip")
  content_type = "application/zip"
}

resource "aws_glue_job" "aurora" {
  name         = "${var.project_name}-${var.environment}-silver-gold"
  role_arn     = aws_iam_role.glue.arn
  glue_version = var.glue_version
  worker_type  = var.glue_worker_type

  number_of_workers = var.glue_number_of_workers
  timeout           = var.glue_job_timeout_minutes
  max_retries       = 0

  command {
    name            = "glueetl"
    script_location = "s3://${aws_s3_bucket.lakehouse.id}/scripts/aurora_glue_job.py"
    python_version  = "3"
  }

  default_arguments = {
    "--job-language"                     = "python"
    "--job-bookmark-option"              = "job-bookmark-disable"
    "--enable-continuous-cloudwatch-log" = "true"
    "--enable-metrics"                   = "true"
    "--enable-glue-datacatalog"          = "true"
    "--extra-py-files"                   = "s3://${aws_s3_bucket.lakehouse.id}/artifacts/aurora-glue.zip"
    "--warehouse"                        = "s3://${aws_s3_bucket.lakehouse.id}/warehouse"
    "--as_of"                            = var.as_of_date
    "--TempDir"                          = "s3://${aws_s3_bucket.lakehouse.id}/tmp/"
  }

  execution_property {
    max_concurrent_runs = 1
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-silver-gold"
  }

  depends_on = [
    aws_s3_object.glue_script,
    aws_s3_object.glue_bundle,
    aws_iam_role_policy.glue,
  ]
}

resource "aws_glue_crawler" "gold" {
  for_each = toset(["daily_branch_kpis", "customer_balance_daily", "merchant_risk"])

  name          = "${var.project_name}-${var.environment}-gold-${replace(each.key, "_", "-")}"
  database_name = aws_glue_catalog_database.aurora.name
  role          = aws_iam_role.glue.arn
  table_prefix  = "gold_"

  s3_target {
    path = "s3://${aws_s3_bucket.lakehouse.id}/warehouse/gold/${each.key}/"
  }

  schema_change_policy {
    delete_behavior = "LOG"
    update_behavior = "UPDATE_IN_DATABASE"
  }

  configuration = jsonencode({
    Version = 1.0
    CrawlerOutput = {
      Partitions = {
        AddOrUpdateBehavior = "InheritFromTable"
      }
    }
  })

  tags = {
    Name = "${var.project_name}-${var.environment}-gold-${each.key}"
  }

  depends_on = [aws_iam_role_policy.glue]
}

locals {
  name_prefix = "${var.project_name}-${var.environment}"

  glue_catalog_arn = "arn:${var.partition}:glue:${var.aws_region}:${var.account_id}:catalog"
  glue_database_arns = {
    for layer, name in var.glue_database_names :
    layer => "arn:${var.partition}:glue:${var.aws_region}:${var.account_id}:database/${name}"
  }
  glue_table_arns = {
    for layer, name in var.glue_database_names :
    layer => "arn:${var.partition}:glue:${var.aws_region}:${var.account_id}:table/${name}/*"
  }

  log_group_arn  = "arn:${var.partition}:logs:${var.aws_region}:${var.account_id}:log-group:/aws-glue/*"
  log_stream_arn = "${local.log_group_arn}:*"
}

data "aws_iam_policy_document" "glue_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["glue.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "redshift_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    # Redshift Serverless exige ambos service principals en la trust policy.
    principals {
      type = "Service"
      identifiers = [
        "redshift.amazonaws.com",
        "redshift-serverless.amazonaws.com",
      ]
    }
  }
}

data "aws_iam_policy_document" "glue_job" {
  statement {
    sid    = "ListAtlasBuckets"
    effect = "Allow"
    actions = [
      "s3:ListBucket",
      "s3:ListBucketMultipartUploads",
      "s3:GetBucketLocation",
    ]
    resources = [var.raw_bucket_arn, var.curated_bucket_arn]
  }

  statement {
    sid    = "ReadRawOrdersAndGlueArtifacts"
    effect = "Allow"
    actions = [
      "s3:GetObject",
    ]
    resources = [
      "${var.raw_bucket_arn}/orders/*",
      "${var.raw_bucket_arn}/_glue/scripts/*",
      "${var.raw_bucket_arn}/_glue/lib/*",
    ]
  }

  statement {
    sid    = "UseGlueTempPrefix"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:AbortMultipartUpload",
      "s3:ListMultipartUploadParts",
    ]
    resources = ["${var.raw_bucket_arn}/_glue/tmp/*"]
  }

  statement {
    sid    = "ReadWriteCuratedLayers"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:AbortMultipartUpload",
      "s3:ListMultipartUploadParts",
    ]
    resources = [
      "${var.curated_bucket_arn}/bronze/*",
      "${var.curated_bucket_arn}/silver/*",
      "${var.curated_bucket_arn}/gold/*",
      "${var.curated_bucket_arn}/quarantine/*",
    ]
  }

  dynamic "statement" {
    for_each = var.kms_key_arn == null ? [] : [var.kms_key_arn]

    content {
      sid    = "UseS3KmsKey"
      effect = "Allow"
      actions = [
        "kms:Decrypt",
        "kms:GenerateDataKey",
        "kms:DescribeKey",
      ]
      resources = [statement.value]

      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values   = ["s3.${var.aws_region}.amazonaws.com"]
      }
    }
  }

  statement {
    sid    = "WriteGlueLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
    ]
    resources = [local.log_group_arn, local.log_stream_arn]
  }
}

data "aws_iam_policy_document" "glue_crawler" {
  statement {
    sid    = "ListAtlasBuckets"
    effect = "Allow"
    actions = [
      "s3:ListBucket",
      "s3:GetBucketLocation",
    ]
    resources = [var.raw_bucket_arn, var.curated_bucket_arn]
  }

  statement {
    sid    = "ReadCrawlerTargets"
    effect = "Allow"
    actions = [
      "s3:GetObject",
    ]
    resources = [
      "${var.raw_bucket_arn}/orders/*",
      "${var.curated_bucket_arn}/silver/*",
      "${var.curated_bucket_arn}/gold/*",
    ]
  }

  statement {
    sid    = "ManageCatalogTables"
    effect = "Allow"
    actions = [
      "glue:GetDatabase",
      "glue:GetDatabases",
      "glue:GetTable",
      "glue:GetTables",
      "glue:GetPartition",
      "glue:GetPartitions",
      "glue:CreateTable",
      "glue:UpdateTable",
      "glue:CreatePartition",
      "glue:BatchCreatePartition",
      "glue:UpdatePartition",
      "glue:BatchUpdatePartition",
    ]
    resources = concat(
      [local.glue_catalog_arn],
      values(local.glue_database_arns),
      values(local.glue_table_arns),
    )
  }

  dynamic "statement" {
    for_each = var.kms_key_arn == null ? [] : [var.kms_key_arn]

    content {
      sid       = "DecryptS3Objects"
      effect    = "Allow"
      actions   = ["kms:Decrypt", "kms:DescribeKey"]
      resources = [statement.value]

      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values   = ["s3.${var.aws_region}.amazonaws.com"]
      }
    }
  }

  statement {
    sid    = "WriteCrawlerLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = [local.log_group_arn, local.log_stream_arn]
  }
}

data "aws_iam_policy_document" "redshift" {
  statement {
    sid    = "ReadCuratedBucket"
    effect = "Allow"
    actions = [
      "s3:ListBucket",
      "s3:GetBucketLocation",
    ]
    resources = [var.curated_bucket_arn]
  }

  statement {
    sid    = "ReadCuratedObjects"
    effect = "Allow"
    actions = [
      "s3:GetObject",
    ]
    resources = [
      "${var.curated_bucket_arn}/silver/*",
      "${var.curated_bucket_arn}/gold/*",
      "${var.curated_bucket_arn}/quarantine/*",
    ]
  }

  # COPY desde Parquet usa Spectrum internamente; Spectrum y COPY necesitan
  # leer el catálogo de las capas silver (COPY) y gold (external schema).
  statement {
    sid    = "ReadSilverAndGoldCatalog"
    effect = "Allow"
    actions = [
      "glue:GetDatabase",
      "glue:GetTable",
      "glue:GetTables",
      "glue:GetPartition",
      "glue:GetPartitions",
      "glue:BatchGetPartition",
    ]
    resources = [
      local.glue_catalog_arn,
      local.glue_database_arns["silver"],
      local.glue_database_arns["gold"],
      local.glue_table_arns["silver"],
      local.glue_table_arns["gold"],
    ]
  }

  dynamic "statement" {
    for_each = var.kms_key_arn == null ? [] : [var.kms_key_arn]

    content {
      sid       = "DecryptS3Objects"
      effect    = "Allow"
      actions   = ["kms:Decrypt", "kms:DescribeKey"]
      resources = [statement.value]

      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values   = ["s3.${var.aws_region}.amazonaws.com"]
      }
    }
  }
}

resource "aws_iam_role" "glue_job" {
  name               = "${local.name_prefix}-glue-job"
  description        = "Rol de ejecucion de los jobs Glue bronze/silver/gold de ATLAS"
  assume_role_policy = data.aws_iam_policy_document.glue_assume.json

  tags = merge(var.tags, { Name = "${local.name_prefix}-glue-job" })
}

resource "aws_iam_role" "glue_crawler" {
  name               = "${local.name_prefix}-glue-crawler"
  description        = "Rol read-only S3 y escritura de catalogo para crawlers ATLAS"
  assume_role_policy = data.aws_iam_policy_document.glue_assume.json

  tags = merge(var.tags, { Name = "${local.name_prefix}-glue-crawler" })
}

resource "aws_iam_role" "redshift" {
  name               = "${local.name_prefix}-redshift"
  description        = "Rol IAM para COPY y Spectrum de Redshift Serverless"
  assume_role_policy = data.aws_iam_policy_document.redshift_assume.json

  tags = merge(var.tags, { Name = "${local.name_prefix}-redshift" })
}

resource "aws_iam_policy" "glue_job" {
  name        = "${local.name_prefix}-glue-job"
  description = "Least privilege S3/KMS/Logs para jobs Glue ATLAS"
  policy      = data.aws_iam_policy_document.glue_job.json

  tags = var.tags
}

resource "aws_iam_policy" "glue_crawler" {
  name        = "${local.name_prefix}-glue-crawler"
  description = "Least privilege S3/Glue/KMS/Logs para crawlers ATLAS"
  policy      = data.aws_iam_policy_document.glue_crawler.json

  tags = var.tags
}

resource "aws_iam_policy" "redshift" {
  name        = "${local.name_prefix}-redshift"
  description = "Least privilege S3/Glue/KMS para Redshift COPY y Spectrum"
  policy      = data.aws_iam_policy_document.redshift.json

  tags = var.tags
}

resource "aws_iam_role_policy_attachment" "glue_job" {
  role       = aws_iam_role.glue_job.name
  policy_arn = aws_iam_policy.glue_job.arn
}

resource "aws_iam_role_policy_attachment" "glue_crawler" {
  role       = aws_iam_role.glue_crawler.name
  policy_arn = aws_iam_policy.glue_crawler.arn
}

resource "aws_iam_role_policy_attachment" "redshift" {
  role       = aws_iam_role.redshift.name
  policy_arn = aws_iam_policy.redshift.arn
}

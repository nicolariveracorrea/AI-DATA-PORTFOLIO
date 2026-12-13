"""Contratos estáticos de Terraform. No sustituyen `terraform validate` ni un plan."""

from __future__ import annotations

import re
from pathlib import Path


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _tf_tree(terraform_dir: Path) -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in terraform_dir.rglob("*.tf"))


def test_modules_and_backend_exist(project_root):
    terraform = project_root / "terraform"
    for module in ("s3", "network", "iam", "glue", "redshift"):
        assert (terraform / "modules" / module / "main.tf").is_file()
    backend = _read(terraform / "backend.tf")
    assert 'backend "local"' in backend
    assert "S3 + DynamoDB" in backend
    assert (terraform / "environments" / "dev.tfvars").is_file()


def test_s3_is_private_versioned_encrypted_and_lifecycled(project_root):
    s3 = _read(project_root / "terraform" / "modules" / "s3" / "main.tf")

    assert s3.count('status = "Enabled"') >= 3  # versioning de raw/curated/logs
    assert 'resource "aws_s3_bucket_server_side_encryption_configuration" "logs"' in s3
    assert 'sse_algorithm = "AES256"' in s3
    for flag in (
        "block_public_acls",
        "block_public_policy",
        "ignore_public_acls",
        "restrict_public_buckets",
    ):
        assert re.search(rf"{flag}\s*=\s*true", s3)
    assert 'object_ownership = "BucketOwnerEnforced"' in s3
    assert 'sse_algorithm     = local.sse_mode' in s3
    assert '"aws:kms"' in s3 and '"AES256"' in s3
    assert "bucket_key_enabled = local.use_kms" in s3
    assert 'storage_class = "STANDARD_IA"' in s3
    assert 'storage_class = "GLACIER_IR"' in s3
    assert "noncurrent_version_expiration" in s3
    assert "abort_incomplete_multipart_upload" in s3
    assert "DenyInsecureTransport" in s3
    assert "aws_s3_bucket_logging" in s3


def test_redshift_serverless_is_private_and_encrypted(project_root):
    redshift = _read(project_root / "terraform" / "modules" / "redshift" / "main.tf")
    network = _read(project_root / "terraform" / "modules" / "network" / "main.tf")

    assert "aws_redshiftserverless_workgroup" in redshift
    assert re.search(r"publicly_accessible\s*=\s*false", redshift)
    assert re.search(r"enhanced_vpc_routing\s*=\s*true", redshift)
    assert 'parameter_key   = "require_ssl"' in redshift
    assert 'parameter_value = "true"' in redshift
    assert "manage_admin_password = true" in redshift
    assert "admin_user_password" not in redshift
    assert 'log_exports' in redshift
    assert "count = 3" in network
    assert 'vpc_endpoint_type = "Gateway"' in network
    assert "map_public_ip_on_launch = false" in network
    assert 'cidr_ipv4         = var.vpc_cidr' in network
    assert 'cidr_ipv4         = "0.0.0.0/0"' in network


def test_iam_has_three_scoped_roles(project_root):
    iam = _read(project_root / "terraform" / "modules" / "iam" / "main.tf")

    assert iam.count("aws_iam_role") >= 3
    assert "glue.amazonaws.com" in iam
    assert "redshift.amazonaws.com" in iam
    assert "redshift-serverless.amazonaws.com" in iam
    assert "kms:ViaService" in iam
    assert "s3.${var.aws_region}.amazonaws.com" in iam
    assert "iam:PassRole" not in iam
    assert '"Action": "*"' not in iam
    assert "kms:Decrypt" in iam
    assert "glue:GetPartitions" in iam
    # Permisos de escritura acotados a prefijos del lakehouse.
    assert "/bronze/*" in iam and "/silver/*" in iam and "/gold/*" in iam
    assert 'resources = ["*"]' not in iam
    assert iam.count("aws_iam_role_policy_attachment") == 3


def test_glue_jobs_crawlers_and_workflow(project_root):
    glue = _read(project_root / "terraform" / "modules" / "glue" / "main.tf")
    wrappers = "\n".join(
        _read(project_root / "glue_jobs" / f"{layer}_job.py")
        for layer in ("bronze", "silver", "gold")
    )

    assert "aws_glue_catalog_database" in glue
    assert "aws_glue_crawler" in glue
    assert "s3_target {" in glue
    assert "for_each = local.crawler_specs" in glue
    assert "aws_glue_job" in glue
    for script in ("bronze_job.py", "silver_job.py", "gold_job.py"):
        assert script in glue
        assert (project_root / "glue_jobs" / script).is_file()
    assert "--RAW_BUCKET" in glue
    assert "--CURATED_BUCKET" in glue
    assert "--SILVER_PREFIX" in glue
    assert "--GOLD_PREFIX" in glue
    assert "extra-py-files" in glue
    assert "aws_glue_security_configuration" in glue
    assert 's3_encryption_mode = var.kms_key_arn == null ? "SSE-S3" : "SSE-KMS"' in glue
    assert 'type          = "ON_DEMAND"' in glue
    assert 'type          = "CONDITIONAL"' in glue
    assert "aws_glue_workflow" in glue
    assert "JOB_NAME" in wrappers
    assert "getResolvedOptions" in wrappers


def test_no_hardcoded_credentials_or_literal_iam_roles(project_root):
    terraform = _tf_tree(project_root / "terraform")
    sql = "\n".join(
        path.read_text(encoding="utf-8") for path in (project_root / "redshift").rglob("*.sql")
    )

    assert not re.search(r"AKIA[0-9A-Z]{16}", terraform + sql)
    assert "aws_secret_access_key" not in terraform.lower()
    assert "admin_user_password =" not in terraform
    assert not re.search(r"arn:aws:iam::[0-9]{12}:role/", sql)
    assert "IAM_ROLE :'iam_role'" in sql

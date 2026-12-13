# AWS / Glue / Terraform

This folder contains deployable Infrastructure as Code and the Glue-compatible
Spark job. **Nothing here was applied or executed against AWS.** No credentials
were available in the execution environment.

## What the Terraform module creates

| Resource | Purpose |
|----------|---------|
| `aws_s3_bucket` + versioning + SSE-S3 | Durable, encrypted lakehouse bucket |
| Public access block + TLS-only bucket policy | Prevent accidental public reads |
| Lifecycle rules | STANDARD_IA at 90 days, GLACIER at 365, abort incomplete uploads, expire noncurrent versions |
| `aws_glue_catalog_database` | Catalog for crawled gold tables |
| IAM role + scoped inline policy | Glue S3 access, catalog access and CloudWatch Logs |
| `aws_s3_object` for script + bundle | Uploads `aws/glue/aurora_glue_job.py` and `dist/aurora-glue.zip` |
| `aws_glue_job` | PySpark job with `--extra-py-files` pointing at the bundle |
| Three `aws_glue_crawler` resources | Catalog `gold_daily_branch_kpis`, `gold_customer_balance_daily`, `gold_merchant_risk` |

The job reuses `aurora.transforms`, so local Spark and Glue share the same
deduplication, validation, quarantine and gold formulas. There is exactly one
implementation of the business rules.

## Deploy (not executed)

```bash
cd projects/01-aurora-banking-lakehouse
make glue-bundle
cd aws/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan  -out=aurora.tfplan
terraform apply aurora.tfplan
```

Before applying, upload the synthetic raw CSV files to
`s3://<bucket>/raw/` and run an ingestion step that writes the bronze Parquet
layout, or adapt the Glue job to read the CSV files directly. The local
pipeline currently produces bronze with Spark; the Terraform module does not
invent an ingestion service.

## What was actually verified locally

* `python -m compileall` parses `aws/glue/aurora_glue_job.py`.
* Ruff lints the script and the Terraform-independent Python package.
* Terraform 1.9.8 with AWS provider 5.100.0 passed `terraform fmt -check`
  and `terraform validate`. `plan`/`apply` were never run because there are no
  AWS credentials.

## Cost notes

The defaults use a single small bucket, two `G.1X` Glue workers and a 30-minute
timeout. Glue and S3 are pay-per-use; the lifecycle rules move cold synthetic
data to cheaper storage classes. For a demo account, run `terraform destroy`
after validation and keep `force_destroy = false` unless you explicitly want
the bucket deleted.

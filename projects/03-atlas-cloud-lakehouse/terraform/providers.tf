provider "aws" {
  region = var.aws_region

  default_tags {
    tags = local.common_tags
  }
}

# La identidad se resuelve en plan/apply. `terraform validate` no la consulta.
data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

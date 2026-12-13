variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "aws_region" {
  type = string
}

variable "vpc_cidr" {
  type = string
}

variable "s3_bucket_arns" {
  description = "Buckets permitidos por la policy del VPC endpoint de S3."
  type        = list(string)

  validation {
    condition     = length(var.s3_bucket_arns) > 0
    error_message = "Se requiere al menos un bucket para el endpoint S3."
  }
}

variable "tags" {
  type    = map(string)
  default = {}
}

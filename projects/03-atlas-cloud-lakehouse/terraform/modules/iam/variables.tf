variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "account_id" {
  type = string
}

variable "partition" {
  type    = string
  default = "aws"
}

variable "aws_region" {
  type = string
}

variable "raw_bucket_arn" {
  type = string
}

variable "curated_bucket_arn" {
  type = string
}

variable "kms_key_arn" {
  type    = string
  default = null
}

variable "glue_database_names" {
  description = "Mapa layer => nombre de base de datos Glue."
  type        = map(string)
}

variable "tags" {
  type    = map(string)
  default = {}
}

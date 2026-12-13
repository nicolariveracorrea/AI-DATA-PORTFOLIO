variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "name_prefix" {
  type = string
}

variable "raw_bucket_id" {
  type = string
}

variable "raw_bucket_arn" {
  type = string
}

variable "curated_bucket_id" {
  type = string
}

variable "curated_bucket_arn" {
  type = string
}

variable "kms_key_arn" {
  type    = string
  default = null
}

variable "glue_job_role_arn" {
  type = string
}

variable "glue_crawler_role_arn" {
  type = string
}

variable "database_names" {
  type = map(string)
}

variable "scripts_dir" {
  type = string
}

variable "raw_prefix" {
  type = string
}

variable "bronze_prefix" {
  type = string
}

variable "silver_prefix" {
  type = string
}

variable "gold_prefix" {
  type = string
}

variable "quarantine_bronze_prefix" {
  type = string
}

variable "quarantine_silver_prefix" {
  type = string
}

variable "glue_version" {
  type = string
}

variable "worker_type" {
  type = string
}

variable "number_of_workers" {
  type = number
}

variable "job_timeout_minutes" {
  type = number
}

variable "crawler_schedule" {
  type    = string
  default = ""
}

variable "enable_workflow" {
  type    = bool
  default = true
}

variable "tags" {
  type    = map(string)
  default = {}
}

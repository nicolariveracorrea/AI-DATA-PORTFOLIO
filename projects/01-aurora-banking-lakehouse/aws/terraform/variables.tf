variable "aws_region" {
  description = "AWS region for the lakehouse resources."
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Short project prefix used in resource names."
  type        = string
  default     = "aurora"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,20}$", var.project_name))
    error_message = "project_name must be 3-21 lowercase letters, digits or hyphens."
  }
}

variable "environment" {
  description = "Deployment environment."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging or prod."
  }
}

variable "bucket_name" {
  description = "Globally unique S3 bucket name. Empty means aurora-<env>-<account>-<region>."
  type        = string
  default     = ""
}

variable "force_destroy" {
  description = "Allow Terraform to delete a non-empty bucket. Keep false in shared accounts."
  type        = bool
  default     = false
}

variable "glue_version" {
  description = "Glue version. 4.0 is Spark 3.3; 5.0 is Spark 3.5 where available."
  type        = string
  default     = "4.0"
}

variable "glue_worker_type" {
  description = "Glue worker type."
  type        = string
  default     = "G.1X"
}

variable "glue_number_of_workers" {
  description = "Number of Glue workers."
  type        = number
  default     = 2
}

variable "glue_job_timeout_minutes" {
  description = "Glue job timeout in minutes."
  type        = number
  default     = 30
}

variable "as_of_date" {
  description = "Upper bound for accepted event dates passed to the Glue job."
  type        = string
  default     = "2026-12-01"
}

variable "transition_ia_days" {
  description = "Days before current objects move to STANDARD_IA."
  type        = number
  default     = 90
}

variable "transition_glacier_days" {
  description = "Days before current objects move to GLACIER."
  type        = number
  default     = 365
}

variable "noncurrent_version_expiration_days" {
  description = "Days before noncurrent object versions expire."
  type        = number
  default     = 90
}

variable "tags" {
  description = "Additional tags merged into every resource."
  type        = map(string)
  default     = {}
}

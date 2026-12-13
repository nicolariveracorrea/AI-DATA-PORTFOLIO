variable "name_prefix" {
  type = string
}

variable "namespace_name" {
  type = string
}

variable "workgroup_name" {
  type = string
}

variable "database_name" {
  type = string
}

variable "admin_username" {
  type = string
}

variable "subnet_ids" {
  type = list(string)

  validation {
    condition     = length(var.subnet_ids) >= 3
    error_message = "Redshift Serverless requiere subredes en al menos tres AZ."
  }
}

variable "security_group_ids" {
  type = list(string)
}

variable "iam_role_arn" {
  type = string
}

variable "base_capacity" {
  type = number

  validation {
    condition     = var.base_capacity >= 8 && var.base_capacity <= 512 && var.base_capacity % 8 == 0
    error_message = "base_capacity debe ser múltiplo de 8 entre 8 y 512."
  }
}

variable "max_capacity" {
  type = number

  validation {
    condition     = var.max_capacity >= 8 && var.max_capacity <= 512 && var.max_capacity % 8 == 0
    error_message = "max_capacity debe ser múltiplo de 8 entre 8 y 512."
  }
}

variable "enable_audit_logs" {
  type    = bool
  default = true
}

variable "kms_key_arn" {
  description = "CMK opcional para cifrado en reposo de Redshift; null usa la clave gestionada por AWS."
  type        = string
  default     = null
}

variable "tags" {
  type    = map(string)
  default = {}
}

variable "project_name" {
  description = "Nombre corto del proyecto; se usa en nombres de recursos."
  type        = string
  default     = "atlas"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,15}$", var.project_name))
    error_message = "project_name debe empezar por minúscula y tener 3-16 caracteres [a-z0-9-]."
  }
}

variable "environment" {
  description = "Entorno lógico del despliegue."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment debe ser dev, staging o prod."
  }
}

variable "aws_region" {
  description = "Región AWS. Debe tener al menos tres AZ para Redshift Serverless."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]$", var.aws_region))
    error_message = "aws_region debe tener el formato de una región AWS, por ejemplo us-east-1."
  }
}

variable "vpc_cidr" {
  description = "CIDR de la VPC privada que aloja Redshift Serverless."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0))
    error_message = "vpc_cidr debe ser un CIDR IPv4 válido."
  }
}

variable "create_kms_key" {
  description = "Crea una CMK KMS para S3. Si es false y kms_key_arn es null, se usa SSE-S3."
  type        = bool
  default     = true
}

variable "kms_key_arn" {
  description = "CMK externa para S3 si create_kms_key=false. null implica SSE-S3."
  type        = string
  default     = null
}

variable "raw_retention_days" {
  description = "Días antes de expirar objetos raw/orders/. Debe superar las transiciones (30/90)."
  type        = number
  default     = 365

  validation {
    condition     = var.raw_retention_days >= 120 && var.raw_retention_days <= 3650
    error_message = "raw_retention_days debe estar entre 120 y 3650 días."
  }
}

variable "curated_ia_days" {
  description = "Días hasta mover curated a STANDARD_IA."
  type        = number
  default     = 90

  validation {
    condition     = var.curated_ia_days >= 30
    error_message = "curated_ia_days debe ser >= 30."
  }
}

variable "curated_glacier_days" {
  description = "Días hasta mover curated a Glacier Instant Retrieval."
  type        = number
  default     = 180

  validation {
    condition     = var.curated_glacier_days > 30
    error_message = "curated_glacier_days debe ser > 30."
  }
}

variable "force_destroy" {
  description = "Permite borrar buckets no vacíos al destruir. false por seguridad."
  type        = bool
  default     = false
}

variable "glue_version" {
  description = "Versión de AWS Glue para los jobs."
  type        = string
  default     = "4.0"

  validation {
    condition     = var.glue_version == "4.0"
    error_message = "glue_version debe ser 4.0: los scripts usan Python 3.10 (Glue 4.0)."
  }
}

variable "glue_worker_type" {
  description = "Tipo de worker de Glue. G.1X es el más económico."
  type        = string
  default     = "G.1X"

  validation {
    condition     = contains(["G.1X", "G.2X", "G.4X", "G.8X"], var.glue_worker_type)
    error_message = "glue_worker_type debe ser G.1X, G.2X, G.4X o G.8X."
  }
}

variable "glue_number_of_workers" {
  description = "Workers por job. Dos workers bastan para el dataset demo."
  type        = number
  default     = 2

  validation {
    condition     = var.glue_number_of_workers >= 2 && var.glue_number_of_workers <= 20
    error_message = "glue_number_of_workers debe estar entre 2 y 20."
  }
}

variable "glue_job_timeout_minutes" {
  description = "Timeout de cada job Glue en minutos."
  type        = number
  default     = 30

  validation {
    condition     = var.glue_job_timeout_minutes >= 5 && var.glue_job_timeout_minutes <= 120
    error_message = "glue_job_timeout_minutes debe estar entre 5 y 120."
  }
}

variable "crawler_schedule" {
  description = "Cron de Glue crawler (p. ej. cron(0 3 * * ? *)). Vacío = solo bajo demanda."
  type        = string
  default     = ""
}

variable "enable_workflow" {
  description = "Crea un workflow Glue con triggers bronze -> silver -> gold."
  type        = bool
  default     = true
}

variable "redshift_admin_username" {
  description = "Usuario administrador de Redshift. La contraseña la gestiona AWS Secrets Manager."
  type        = string
  default     = "atlas_admin"

  validation {
    condition     = can(regex("^[a-z][a-z0-9_]{2,62}$", var.redshift_admin_username))
    error_message = "redshift_admin_username debe ser minúsculas, empezar por letra y usar [a-z0-9_]."
  }
}

variable "redshift_database_name" {
  description = "Base de datos inicial de Redshift."
  type        = string
  default     = "atlas"

  validation {
    condition     = can(regex("^[a-z][a-z0-9_]{2,62}$", var.redshift_database_name))
    error_message = "redshift_database_name debe ser minúsculas y usar [a-z0-9_]."
  }
}

variable "redshift_base_capacity" {
  description = "RPU base de Redshift Serverless (mínimo 8)."
  type        = number
  default     = 8

  validation {
    condition     = var.redshift_base_capacity >= 8 && var.redshift_base_capacity <= 512 && var.redshift_base_capacity % 8 == 0
    error_message = "redshift_base_capacity debe ser múltiplo de 8 entre 8 y 512."
  }
}

variable "redshift_max_capacity" {
  description = "RPU máximo de Redshift Serverless para limitar el costo."
  type        = number
  default     = 32

  validation {
    condition     = var.redshift_max_capacity >= 8 && var.redshift_max_capacity <= 512 && var.redshift_max_capacity % 8 == 0
    error_message = "redshift_max_capacity debe ser múltiplo de 8 entre 8 y 512."
  }
}

variable "redshift_kms_key_arn" {
  description = "CMK opcional para cifrado en reposo de Redshift Serverless; null usa la clave gestionada por AWS."
  type        = string
  default     = null
}

variable "enable_redshift_audit_logs" {
  description = "Exporta connectionlog y useractivitylog a CloudWatch Logs."
  type        = bool
  default     = true
}

variable "tags" {
  description = "Tags adicionales para todos los recursos."
  type        = map(string)
  default     = {}
}

check "redshift_capacity_order" {
  assert {
    condition     = var.redshift_max_capacity >= var.redshift_base_capacity
    error_message = "redshift_max_capacity debe ser >= redshift_base_capacity."
  }
}

check "curated_tiering_order" {
  assert {
    condition     = var.curated_glacier_days > var.curated_ia_days
    error_message = "curated_glacier_days debe ser mayor que curated_ia_days."
  }
}

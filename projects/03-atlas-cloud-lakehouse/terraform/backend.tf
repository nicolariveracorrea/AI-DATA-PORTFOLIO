# Backend local para una demo reproducible sin dependencias adicionales.
#
# El state queda en terraform/terraform.tfstate y está ignorado por git.
# Para un entorno compartido, migrar a S3 + DynamoDB (state locking):
#
# terraform {
#   backend "s3" {
#     bucket         = "mi-org-tfstate"
#     key            = "atlas/dev/terraform.tfstate"
#     region         = "us-east-1"
#     encrypt        = true
#     dynamodb_table = "mi-org-tfstate-lock"
#   }
# }
#
# No se incluye un backend remoto funcional porque este portafolio no tiene
# cuenta AWS ni bucket de state. El backend local no debe usarse en equipo.
terraform {
  backend "local" {
    path = "terraform.tfstate"
  }
}

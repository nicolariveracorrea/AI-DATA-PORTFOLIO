resource "aws_redshiftserverless_namespace" "this" {
  namespace_name        = var.namespace_name
  db_name               = var.database_name
  admin_username        = var.admin_username
  manage_admin_password = true
  iam_roles             = [var.iam_role_arn]
  default_iam_role_arn  = var.iam_role_arn
  kms_key_id            = var.kms_key_arn
  log_exports           = var.enable_audit_logs ? ["connectionlog", "useractivitylog"] : []

  tags = merge(var.tags, { Name = var.namespace_name })
}

resource "aws_redshiftserverless_workgroup" "this" {
  namespace_name       = aws_redshiftserverless_namespace.this.namespace_name
  workgroup_name       = var.workgroup_name
  base_capacity        = var.base_capacity
  max_capacity         = var.max_capacity
  publicly_accessible  = false
  enhanced_vpc_routing = true
  subnet_ids           = var.subnet_ids
  security_group_ids   = var.security_group_ids

  config_parameter {
    parameter_key   = "require_ssl"
    parameter_value = "true"
  }

  tags = merge(var.tags, { Name = var.workgroup_name })
}

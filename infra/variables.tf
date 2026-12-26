variable "subscription_id" { type = string }

variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "dev or prod."
  }
}

variable "location" {
  type        = string
  description = "Must be one your student subscription's 'Allowed resource deployment regions' policy lists."
}

variable "vm_size" {
  type        = string
  default     = "Standard_B2ats_v2"
  description = "Only sizes in Azure's 12-month free allowance."
  validation {
    condition     = contains(["Standard_B2ats_v2", "Standard_B2pts_v2", "Standard_B1s"], var.vm_size)
    error_message = "Only free-allowance sizes are allowed: Standard_B2ats_v2, Standard_B2pts_v2 or Standard_B1s."
  }
}

variable "admin_cidrs" {
  type        = list(string)
  description = "Networks that may open the management portal, e.g. [\"203.0.113.7/32\"]."
  validation {
    condition     = length(var.admin_cidrs) > 0 && alltrue([for c in var.admin_cidrs : can(cidrhost(c, 0)) && tonumber(split("/", c)[1]) >= 16])
    error_message = "Give at least one network of /16 or smaller; never the whole internet."
  }
}

variable "alert_email" { type = string }

variable "monthly_limit" {
  type        = number
  default     = 8
  description = "Alert threshold in the subscription's currency. Azure budgets warn; the student spending limit is what stops."
}

variable "secrets_version" {
  type        = number
  default     = 1
  description = "Raise by one to generate and store new passwords and keys. Read docs/OPERATIONS.md first: a new data or backup key makes old data unreadable."
}

variable "github_repository" {
  type        = string
  default     = ""
  description = "owner/name allowed to deploy without any stored secret. Empty: no deployment identity."
}

variable "cassandra_lab" {
  type        = bool
  default     = false
  description = "The isolated IntegrityCore laboratory. Uses paid credit while it exists; keep false unless an experiment is running."
}

variable "managed_database" {
  type        = bool
  default     = false
  description = "Also create Azure's managed PostgreSQL. False since 26 December 2026: Illinois had no capacity for the free size."
}

variable "uptime_monitor" {
  type        = bool
  default     = false
  description = "The outside check in uptime.tf, within Azure's always-free amounts."
}

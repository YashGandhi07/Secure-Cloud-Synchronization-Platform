terraform {
  required_version = ">= 1.11" # write-only arguments: secrets never enter the state file
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.40" }
    random  = { source = "hashicorp/random", version = "~> 3.7" }
    tls     = { source = "hashicorp/tls", version = "~> 4.1" }
  }
}

provider "azurerm" {
  features {
    key_vault { purge_soft_delete_on_destroy = false }
    resource_group { prevent_deletion_if_contains_resources = true }
  }
  subscription_id                 = var.subscription_id
  storage_use_azuread             = true
  resource_provider_registrations = "none"
  resource_providers_to_register  = ["Microsoft.Compute", "Microsoft.Network", "Microsoft.Storage", "Microsoft.KeyVault", "Microsoft.DBforPostgreSQL", "Microsoft.ManagedIdentity", "Microsoft.Consumption", "Microsoft.CostManagement"]
}

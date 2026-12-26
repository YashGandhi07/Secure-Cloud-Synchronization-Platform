# Offline: a mocked Azure, so these run in CI without credentials and create nothing.
mock_provider "azurerm" {
  override_during = plan
  mock_data "azurerm_client_config" {
    defaults = { tenant_id = "11111111-1111-1111-1111-111111111111", object_id = "22222222-2222-2222-2222-222222222222" }
  }
  mock_ephemeral "azurerm_key_vault_secret" {
    defaults = { value = "{\"DB_PASSWORD\":\"mock\"}" }
  }
  mock_resource "azurerm_key_vault" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/kv", vault_uri = "https://kv.vault.azure.net/" }
  }
  mock_resource "azurerm_resource_group" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg" }
  }
  mock_resource "azurerm_storage_account" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/st", primary_blob_endpoint = "https://st.blob.core.windows.net/" }
  }
  mock_resource "azurerm_storage_container" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/st/blobServices/default/containers/c" }
  }
  mock_resource "azurerm_subnet" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/s" }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/networkSecurityGroups/n" }
  }
  mock_resource "azurerm_virtual_network" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v" }
  }
  mock_resource "azurerm_public_ip" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/publicIPAddresses/p", fqdn = "x.canadacentral.cloudapp.azure.com" }
  }
  mock_resource "azurerm_network_interface" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/networkInterfaces/n" }
  }
  mock_resource "azurerm_private_dns_zone" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/privateDnsZones/z" }
  }
  mock_resource "azurerm_user_assigned_identity" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.ManagedIdentity/userAssignedIdentities/i", principal_id = "33333333-3333-3333-3333-333333333333", client_id = "44444444-4444-4444-4444-444444444444" }
  }
  mock_resource "azurerm_linux_virtual_machine" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Compute/virtualMachines/vm" }
  }
}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000000"
  environment     = "prod"
  location        = "canadacentral"
  admin_cidrs     = ["203.0.113.7/32"]
  alert_email     = "owner@example.org"
}

run "defaults_are_private_and_free_sized" {
  command = plan
  assert {
    condition = alltrue(flatten([for g in [azurerm_network_security_group.app, azurerm_network_security_group.data] : [
      for r in g.security_rule : r.access != "Allow" || r.direction != "Inbound" || !contains(["Internet", "*", "0.0.0.0/0"], r.source_address_prefix) || (r.destination_port_range == "" || r.destination_port_range == null) && toset(r.destination_port_ranges) == toset(["80", "443"])
    ]]))
    error_message = "Something other than 80 and 443 is open to the internet."
  }
  assert {
    condition     = length(azurerm_postgresql_flexible_server.main) == 0 && length(azurerm_private_dns_zone.postgres) == 0
    error_message = "The managed database is on by default."
  }
  assert {
    condition     = !azurerm_storage_account.main.shared_access_key_enabled && !azurerm_storage_account.main.allow_nested_items_to_be_public && alltrue([for c in azurerm_storage_container.main : c.container_access_type == "private"])
    error_message = "Storage can be reached without an identity."
  }
  assert {
    condition     = length(azurerm_linux_virtual_machine.lab) == 0 && length(azurerm_user_assigned_identity.deploy) == 0
    error_message = "Something optional is on by default."
  }
  assert {
    condition     = azurerm_linux_virtual_machine.app.os_disk[0].disk_size_gb == 64 && azurerm_linux_virtual_machine.app.os_disk[0].storage_account_type == "Premium_LRS"
    error_message = "The disk isn't the P6 size of the free allowance."
  }
}

run "a_managed_database_is_private_and_free_sized" {
  command = plan
  variables { managed_database = true }
  assert {
    condition     = !azurerm_postgresql_flexible_server.main[0].public_network_access_enabled && azurerm_postgresql_flexible_server.main[0].sku_name == "B_Standard_B1ms" && azurerm_postgresql_flexible_server.main[0].storage_mb == 32768 && !azurerm_postgresql_flexible_server.main[0].auto_grow_enabled
    error_message = "PostgreSQL is public, or outside the free allowance."
  }
}

run "the_laboratory_is_cut_off" {
  command = plan
  variables { cassandra_lab = true }
  assert {
    condition     = length(azurerm_linux_virtual_machine.lab[0].identity) == 0 && azurerm_network_interface.lab[0].ip_configuration[0].public_ip_address_id == null && alltrue([for r in azurerm_network_security_group.lab[0].security_rule : r.access == "Deny"])
    error_message = "The laboratory has an identity, a public address or an open port."
  }
  assert {
    condition     = azurerm_dev_test_global_vm_shutdown_schedule.lab[0].enabled
    error_message = "The laboratory doesn't switch itself off."
  }
}

run "paid_sizes_are_refused" {
  command = plan
  variables { vm_size = "Standard_D2s_v5" }
  expect_failures = [var.vm_size]
}

run "an_open_portal_is_refused" {
  command = plan
  variables { admin_cidrs = ["0.0.0.0/0"] }
  expect_failures = [var.admin_cidrs]
}

run "the_outside_check_stays_free" {
  command = plan
  variables { uptime_monitor = true }
  assert {
    condition     = azurerm_logic_app_trigger_recurrence.uptime[0].frequency == "Minute" && 2 * 31 * 1440 / azurerm_logic_app_trigger_recurrence.uptime[0].interval < 4000
    error_message = "The check runs so often that Azure would charge for it."
  }
}

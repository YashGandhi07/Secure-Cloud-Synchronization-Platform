output "address" { value = "https://${azurerm_public_ip.gateway.fqdn}" }
output "resource_group" { value = azurerm_resource_group.main.name }
output "vm" { value = azurerm_linux_virtual_machine.app.name }
output "releases" { value = "${azurerm_storage_account.main.primary_blob_endpoint}releases" }
output "deploy_identity" { value = try(azurerm_user_assigned_identity.deploy[0].client_id, null) }
output "architecture" { value = local.arm ? "linux/arm64" : "linux/amd64" }
output "managed_database_host" { value = try(azurerm_postgresql_flexible_server.main[0].fqdn, null) }
output "vault" { value = azurerm_key_vault.main.vault_uri }

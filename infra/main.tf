data "azurerm_client_config" "me" {}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

locals {
  name = "pcloud-${var.environment}"
  id   = "pcloud${var.environment}${random_string.suffix.result}"
  tags = { project = "personal-cloud", environment = var.environment, managed-by = "terraform" }
  arm  = var.vm_size == "Standard_B2pts_v2"
}

resource "azurerm_resource_group" "main" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}

# --- Network: one public door (443, and 80 for the certificate and redirect). No SSH, no database port. ---

resource "azurerm_virtual_network" "main" {
  name                = "vnet-${local.name}"
  location            = var.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = ["10.40.0.0/16"]
  tags                = local.tags
}

resource "azurerm_subnet" "app" {
  name                            = "app"
  resource_group_name             = azurerm_resource_group.main.name
  virtual_network_name            = azurerm_virtual_network.main.name
  address_prefixes                = ["10.40.1.0/24"]
  service_endpoints               = ["Microsoft.Storage", "Microsoft.KeyVault"]
  default_outbound_access_enabled = false
}

resource "azurerm_subnet" "data" {
  name                            = "data"
  resource_group_name             = azurerm_resource_group.main.name
  virtual_network_name            = azurerm_virtual_network.main.name
  address_prefixes                = ["10.40.2.0/28"]
  default_outbound_access_enabled = false
  delegation {
    name = "postgres"
    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_network_security_group" "app" {
  name                = "nsg-${local.name}-app"
  location            = var.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
  security_rule {
    name                       = "web"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_address_prefix      = "Internet"
    source_port_range          = "*"
    destination_address_prefix = "*"
    destination_port_ranges    = ["80", "443"]
  }
  security_rule {
    name                       = "nothing-else"
    priority                   = 4000
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_address_prefix      = "*"
    source_port_range          = "*"
    destination_address_prefix = "*"
    destination_port_range     = "*"
  }
}

resource "azurerm_network_security_group" "data" {
  name                = "nsg-${local.name}-data"
  location            = var.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
  security_rule {
    name                       = "postgres-from-app"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_address_prefix      = "10.40.1.0/24"
    source_port_range          = "*"
    destination_address_prefix = "*"
    destination_port_range     = "5432"
  }
  security_rule {
    name                       = "nothing-else"
    priority                   = 4000
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_address_prefix      = "*"
    source_port_range          = "*"
    destination_address_prefix = "*"
    destination_port_range     = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "app" {
  subnet_id                 = azurerm_subnet.app.id
  network_security_group_id = azurerm_network_security_group.app.id
}

resource "azurerm_subnet_network_security_group_association" "data" {
  subnet_id                 = azurerm_subnet.data.id
  network_security_group_id = azurerm_network_security_group.data.id
}

resource "azurerm_public_ip" "gateway" {
  name                = "pip-${local.name}"
  location            = var.location
  resource_group_name = azurerm_resource_group.main.name
  allocation_method   = "Static"
  sku                 = "Standard"
  domain_name_label   = local.id
  tags                = local.tags
}

# --- Identities: Azure proves who the VM and the pipeline are; no cloud password exists to leak. ---

resource "azurerm_user_assigned_identity" "vm" {
  name                = "id-${local.name}-vm"
  location            = var.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_role_assignment" "vm" {
  for_each = {
    secrets   = { scope = azurerm_key_vault.main.id, role = "Key Vault Secrets User" }
    objects   = { scope = azurerm_storage_container.main["objects"].id, role = "Storage Blob Data Contributor" }
    backups   = { scope = azurerm_storage_container.main["backups"].id, role = "Storage Blob Data Contributor" }
    releases  = { scope = azurerm_storage_container.main["releases"].id, role = "Storage Blob Data Reader" }
    inventory = { scope = azurerm_resource_group.main.id, role = "Reader" }
    costs     = { scope = "/subscriptions/${var.subscription_id}", role = "Cost Management Reader" }
  }
  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = azurerm_user_assigned_identity.vm.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_user_assigned_identity" "deploy" {
  count               = var.github_repository == "" ? 0 : 1
  name                = "id-${local.name}-deploy"
  location            = var.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "github" {
  count                     = length(azurerm_user_assigned_identity.deploy)
  name                      = "github"
  user_assigned_identity_id = azurerm_user_assigned_identity.deploy[0].id
  audience                  = ["api://AzureADTokenExchange"]
  issuer                    = "https://token.actions.githubusercontent.com"
  subject                   = "repo:${var.github_repository}:environment:${var.environment}"
}

resource "azurerm_role_assignment" "deploy" {
  for_each = length(azurerm_user_assigned_identity.deploy) == 0 ? {} : {
    releases = { scope = azurerm_storage_container.main["releases"].id, role = "Storage Blob Data Contributor" }
    run      = { scope = azurerm_linux_virtual_machine.app.id, role = "Virtual Machine Contributor" }
  }
  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = azurerm_user_assigned_identity.deploy[0].principal_id
  principal_type       = "ServicePrincipal"
}

# --- Secrets: generated during apply, sent to Key Vault, never written to the state file. ---

ephemeral "random_password" "secret" {
  for_each = toset(["db-admin", "platform-api", "northflint-owner", "northflint-app", "integritycore-owner", "integritycore-app", "hmac"])
  length   = 40
  special  = false
}

ephemeral "random_password" "key" {
  for_each = toset(["data", "backup"])
  length   = 32 # exactly 32 ASCII bytes, ~190 bits
  special  = false
}

ephemeral "tls_private_key" "signing" {
  algorithm = "ED25519"
}

resource "azurerm_key_vault" "main" {
  name                       = "kv-${local.id}"
  location                   = var.location
  resource_group_name        = azurerm_resource_group.main.name
  tenant_id                  = data.azurerm_client_config.me.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = var.environment == "prod"
  soft_delete_retention_days = 7
  tags                       = local.tags
  network_acls {
    default_action             = "Deny"
    bypass                     = "None"
    ip_rules                   = var.admin_cidrs
    virtual_network_subnet_ids = [azurerm_subnet.app.id]
  }
}

resource "azurerm_role_assignment" "me_secrets" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.me.object_id
}

resource "azurerm_role_assignment" "me_releases" { # owning a subscription doesn't include writing blobs; this container only
  scope                = azurerm_storage_container.main["releases"].id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.me.object_id
}

resource "azurerm_key_vault_secret" "platform" {
  name         = "platform-env"
  key_vault_id = azurerm_key_vault.main.id
  # One secret holding the whole environment: read in one call and always consistent with itself.
  value_wo = jsonencode({
    DB_PASSWORD = ephemeral.random_password.secret["db-admin"].result
    HMAC_KEY    = ephemeral.random_password.secret["hmac"].result
    DATA_KEY    = base64encode(ephemeral.random_password.key["data"].result)
    BACKUP_KEY  = base64encode(ephemeral.random_password.key["backup"].result)
    SIGNING_KEY = base64encode(ephemeral.tls_private_key.signing.private_key_pem_pkcs8)
    ROLE_PASSWORDS = jsonencode({
      platform_api        = ephemeral.random_password.secret["platform-api"].result
      northflint_owner    = ephemeral.random_password.secret["northflint-owner"].result, northflint_app = ephemeral.random_password.secret["northflint-app"].result
      integritycore_owner = ephemeral.random_password.secret["integritycore-owner"].result, integritycore_app = ephemeral.random_password.secret["integritycore-app"].result
    })
  })
  value_wo_version = var.secrets_version
  depends_on       = [azurerm_role_assignment.me_secrets]
}

# --- Database. By default it runs on the server (deploy/compose.db.yml). With managed_database, a private Azure server is
# created as well; docs/OPERATIONS.md says how to move the data. Its password is read from Key Vault, so no key changes. ---

ephemeral "azurerm_key_vault_secret" "platform" {
  count        = var.managed_database ? 1 : 0
  name         = azurerm_key_vault_secret.platform.name
  key_vault_id = azurerm_key_vault.main.id
}

resource "azurerm_private_dns_zone" "postgres" {
  count               = var.managed_database ? 1 : 0
  name                = "${local.id}.private.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  count                 = var.managed_database ? 1 : 0
  name                  = "main"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.postgres[0].name
  virtual_network_id    = azurerm_virtual_network.main.id
  tags                  = local.tags
}

resource "azurerm_postgresql_flexible_server" "main" {
  count                             = var.managed_database ? 1 : 0
  name                              = "psql-${local.id}"
  location                          = var.location
  resource_group_name               = azurerm_resource_group.main.name
  version                           = "17"
  sku_name                          = "B_Standard_B1ms" # free allowance: 750 h a month, 32 GB
  storage_mb                        = 32768
  auto_grow_enabled                 = false # growth would leave the free allowance
  backup_retention_days             = 7
  geo_redundant_backup_enabled      = false
  public_network_access_enabled     = false
  delegated_subnet_id               = azurerm_subnet.data.id
  private_dns_zone_id               = azurerm_private_dns_zone.postgres[0].id
  administrator_login               = "pcadmin"
  administrator_password_wo         = jsondecode(ephemeral.azurerm_key_vault_secret.platform[0].value).DB_PASSWORD
  administrator_password_wo_version = var.secrets_version
  tags                              = local.tags
  depends_on                        = [azurerm_private_dns_zone_virtual_network_link.postgres, azurerm_subnet_network_security_group_association.data]
  lifecycle {
    ignore_changes  = [zone]
    prevent_destroy = true
  }
}

# --- Storage: files, backups and releases. No account keys, no anonymous access. ---

resource "azurerm_storage_account" "main" {
  name                            = "st${local.id}"
  location                        = var.location
  resource_group_name             = azurerm_resource_group.main.name
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  default_to_oauth_authentication = true
  tags                            = local.tags
  blob_properties {
    delete_retention_policy { days = 14 }
    container_delete_retention_policy { days = 14 }
  }
}

resource "azurerm_storage_container" "main" {
  for_each              = toset(["objects", "backups", "releases"])
  name                  = each.key
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"
}

resource "azurerm_storage_container_immutability_policy" "backups" {
  storage_container_resource_manager_id = azurerm_storage_container.main["backups"].id
  immutability_period_in_days           = 14 # a compromised server can't erase or replace recent backups
  protected_append_writes_enabled       = false
}

resource "azurerm_storage_management_policy" "expiry" {
  storage_account_id = azurerm_storage_account.main.id
  rule {
    name    = "backups"
    enabled = true
    filters {
      prefix_match = ["backups/"]
      blob_types   = ["blockBlob"]
    }
    actions {
      base_blob { delete_after_days_since_creation_greater_than = 30 }
    }
  }
}

# --- The server ---

resource "azurerm_network_interface" "app" {
  name                = "nic-${local.name}"
  location            = var.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
  ip_configuration {
    name                          = "main"
    subnet_id                     = azurerm_subnet.app.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.gateway.id
  }
}

resource "tls_private_key" "unused" {
  # Azure insists on an SSH key. Port 22 is closed and nobody holds this one; administration is `az vm run-command`.
  algorithm = "RSA"
  rsa_bits  = 3072
}

resource "azurerm_linux_virtual_machine" "app" {
  name                       = "vm-${local.name}"
  location                   = var.location
  resource_group_name        = azurerm_resource_group.main.name
  size                       = var.vm_size
  admin_username             = "pcloud"
  network_interface_ids      = [azurerm_network_interface.app.id]
  secure_boot_enabled        = !local.arm
  vtpm_enabled               = !local.arm
  allow_extension_operations = true
  tags                       = local.tags
  admin_ssh_key {
    username   = "pcloud"
    public_key = tls_private_key.unused.public_key_openssh
  }
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.vm.id]
  }
  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = 64 # P6: inside the free allowance
  }
  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = local.arm ? "server-arm64" : "server"
    version   = "latest"
  }
  custom_data = base64encode(templatefile("${path.module}/cloud-init.yaml", {
    deploy_script = base64encode(file("${path.module}/../deploy/server-deploy.sh"))
    settings = base64encode(join("\n", [
      "VAULT=${azurerm_key_vault.main.vault_uri}",
      "RELEASES=${azurerm_storage_account.main.primary_blob_endpoint}releases",
      "IDENTITY=${azurerm_user_assigned_identity.vm.client_id}",
      "PLATFORM_ENV=${var.environment == "prod" ? "production" : "staging"}",
      "PLATFORM_ISSUER=https://${azurerm_public_ip.gateway.fqdn}",
      "SITE=${azurerm_public_ip.gateway.fqdn}",
      "ADMIN_CIDRS='${join(" ", var.admin_cidrs)}'",
      "OBJECT_STORE=${azurerm_storage_account.main.primary_blob_endpoint}objects",
      "BACKUP_CONTAINER_URL=${azurerm_storage_account.main.primary_blob_endpoint}backups",
      "AZURE_SUBSCRIPTION=${var.subscription_id}",
      "MONTHLY_BUDGET=${var.monthly_limit}",
      "ALERT_TO=${var.alert_email}",
      "HOST_NAME=azure-${var.environment}",
      "DB_HOST=db", "BACKUP_HOURS=1", "BACKUP_KEEP=24", "DRILL_HOURS=24",
      "",
    ]))
  }))
  lifecycle {
    ignore_changes = [custom_data] # releases update the server; a changed script must not replace the machine
  }
}

# --- Cost guards ---

resource "azurerm_resource_group_policy_assignment" "sizes" {
  name                 = "only-approved-vm-sizes"
  resource_group_id    = azurerm_resource_group.main.id
  policy_definition_id = "/providers/Microsoft.Authorization/policyDefinitions/cccc23c7-8427-4f53-ad12-b6a63eb452b3"
  parameters           = jsonencode({ listOfAllowedSKUs = { value = [var.vm_size] } })
}

resource "azurerm_consumption_budget_subscription" "main" {
  name            = "budget-${local.name}"
  subscription_id = "/subscriptions/${var.subscription_id}"
  amount          = var.monthly_limit
  time_grain      = "Monthly"
  time_period { start_date = formatdate("YYYY-MM-01'T'00:00:00Z", plantimestamp()) }
  dynamic "notification" {
    for_each = { half = [50, "Actual"], most = [80, "Actual"], forecast = [100, "Forecasted"] }
    content {
      operator       = "GreaterThanOrEqualTo"
      threshold      = notification.value[0]
      threshold_type = notification.value[1]
      contact_emails = [var.alert_email]
    }
  }
  lifecycle { ignore_changes = [time_period] }
}

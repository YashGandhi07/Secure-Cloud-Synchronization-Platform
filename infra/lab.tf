# IntegrityCore's laboratory: experimental Cassandra builds with injected faults. Its own resource group and network,
# not connected to the platform, with no way in from the internet and no identity, so it can reach none of our data.
# It costs credit while it exists: create it for an experiment, then set cassandra_lab = false.

resource "azurerm_resource_group" "lab" {
  count    = var.cassandra_lab ? 1 : 0
  name     = "rg-${local.name}-lab"
  location = var.location
  tags     = merge(local.tags, { purpose = "experiment" })
}

resource "azurerm_virtual_network" "lab" {
  count               = length(azurerm_resource_group.lab)
  name                = "vnet-lab"
  location            = var.location
  resource_group_name = azurerm_resource_group.lab[0].name
  address_space       = ["10.99.0.0/24"]
}

resource "azurerm_network_security_group" "lab" {
  count               = length(azurerm_resource_group.lab)
  name                = "nsg-lab"
  location            = var.location
  resource_group_name = azurerm_resource_group.lab[0].name
  security_rule {
    name                       = "nothing-in"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_address_prefix      = "*"
    source_port_range          = "*"
    destination_address_prefix = "*"
    destination_port_range     = "*"
  }
}

resource "azurerm_subnet" "lab" {
  count                = length(azurerm_resource_group.lab)
  name                 = "lab"
  resource_group_name  = azurerm_resource_group.lab[0].name
  virtual_network_name = azurerm_virtual_network.lab[0].name
  address_prefixes     = ["10.99.0.0/26"]
}

resource "azurerm_subnet_network_security_group_association" "lab" {
  count                     = length(azurerm_resource_group.lab)
  subnet_id                 = azurerm_subnet.lab[0].id
  network_security_group_id = azurerm_network_security_group.lab[0].id
}

resource "azurerm_network_interface" "lab" {
  count               = length(azurerm_resource_group.lab)
  name                = "nic-lab"
  location            = var.location
  resource_group_name = azurerm_resource_group.lab[0].name
  ip_configuration {
    name                          = "main"
    subnet_id                     = azurerm_subnet.lab[0].id
    private_ip_address_allocation = "Dynamic"
  }
}

resource "azurerm_linux_virtual_machine" "lab" {
  count                 = length(azurerm_resource_group.lab)
  name                  = "vm-lab"
  location              = var.location
  resource_group_name   = azurerm_resource_group.lab[0].name
  size                  = "Standard_B2as_v2" # 8 GB: three small Cassandra nodes; ~0.12 CAD an hour
  admin_username        = "lab"
  network_interface_ids = [azurerm_network_interface.lab[0].id]
  admin_ssh_key {
    username   = "lab"
    public_key = tls_private_key.unused.public_key_openssh
  }
  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = 32
  }
  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }
}

resource "azurerm_dev_test_global_vm_shutdown_schedule" "lab" {
  count                 = length(azurerm_resource_group.lab)
  virtual_machine_id    = azurerm_linux_virtual_machine.lab[0].id
  location              = var.location
  enabled               = true
  daily_recurrence_time = "2300" # a forgotten laboratory stops costing compute the same night
  timezone              = "Eastern Standard Time"
  notification_settings { enabled = false }
}

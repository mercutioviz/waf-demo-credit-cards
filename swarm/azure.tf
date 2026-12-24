# Azure reaches every region from one provider, so these for_each cleanly.
# The resource group is read, never created: the principal is scoped to it, and
# creating a group needs Contributor at subscription scope -- a far larger grant
# than a fleet of throwaway VMs justifies. A group spans regions freely, so all
# the Azure nodes live in this one whichever region they run in.

data "azurerm_resource_group" "lab" {
  name = var.azure_resource_group
}

locals {
  azure_node_map   = { for node in local.azure_nodes : node.key => node }
  azure_region_map = { for index, region in var.azure_regions : region => index }
}

resource "azurerm_virtual_network" "node" {
  for_each = local.azure_region_map

  name                = "${var.name_prefix}-vnet-${each.key}"
  location            = each.key
  resource_group_name = data.azurerm_resource_group.lab.name
  address_space       = ["10.${each.value + 10}.0.0/16"]
  tags                = local.tags
}

resource "azurerm_subnet" "node" {
  for_each = local.azure_region_map

  name                 = "nodes"
  resource_group_name  = data.azurerm_resource_group.lab.name
  virtual_network_name = azurerm_virtual_network.node[each.key].name
  address_prefixes     = ["10.${each.value + 10}.1.0/24"]
}

# No inbound rules at all. Azure's default rules already deny inbound from the
# internet, so this is belt and braces -- but it is also the thing that makes
# "no SSH anywhere" enforceable rather than merely intended.
resource "azurerm_network_security_group" "node" {
  for_each = local.azure_region_map

  name                = "${var.name_prefix}-nsg-${each.key}"
  location            = each.key
  resource_group_name = data.azurerm_resource_group.lab.name
  tags                = local.tags
}

resource "azurerm_subnet_network_security_group_association" "node" {
  for_each = local.azure_region_map

  subnet_id                 = azurerm_subnet.node[each.key].id
  network_security_group_id = azurerm_network_security_group.node[each.key].id
}

resource "azurerm_public_ip" "node" {
  for_each = local.azure_node_map

  name                = "${var.name_prefix}-ip-${each.key}"
  location            = each.value.region
  resource_group_name = data.azurerm_resource_group.lab.name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.tags
}

resource "azurerm_network_interface" "node" {
  for_each = local.azure_node_map

  name                = "${var.name_prefix}-nic-${each.key}"
  location            = each.value.region
  resource_group_name = data.azurerm_resource_group.lab.name
  tags                = local.tags

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.node[each.value.region].id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.node[each.key].id
  }
}

# Azure insists on an admin credential even when nothing will ever connect, so
# one throwaway key is generated per apply and its private half is never
# written anywhere. The NSG makes port 22 unreachable regardless.
resource "tls_private_key" "azure_admin" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "azurerm_linux_virtual_machine" "node" {
  for_each = local.azure_node_map

  name                  = "${var.name_prefix}-${each.key}"
  location              = each.value.region
  resource_group_name   = data.azurerm_resource_group.lab.name
  size                  = var.azure_vm_size
  admin_username        = "swarm"
  network_interface_ids = [azurerm_network_interface.node[each.key].id]
  custom_data           = base64encode(local.cloud_init[each.key])

  # max_bid_price -1 means "pay up to the on-demand price", so the node is
  # evicted for want of capacity rather than for being outbid mid-demo.
  priority        = "Spot"
  eviction_policy = "Delete"
  max_bid_price   = -1

  admin_ssh_key {
    username   = "swarm"
    public_key = tls_private_key.azure_admin.public_key_openssh
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Standard_LRS"
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  tags = merge(local.tags, { shard = tostring(local.shard_of[each.key]) })
}

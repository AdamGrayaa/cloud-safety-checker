# A practice account with mistakes on purpose, so there is something real to find and fix.
#
# Everything that is created by default is free while it is empty. The two things that cost
# money are only created if you ask for them with -var paid=true.
# Never put real files or passwords in here.

terraform {
  required_version = ">= 1.5"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "azurerm" {
  features {}
  # Switch on only the Azure services the lab uses.
  resource_provider_registrations = "none"
  resource_providers_to_register  = ["Microsoft.Storage", "Microsoft.Network"]
}

variable "location" {
  description = "Azure region. Azure for Students allows only a few."
  type        = string
  default     = "francecentral"
}

variable "paid" {
  description = "Also create an unused public address and an unused 4 GB disk. Together about 3.70 euros a month, or half a cent an hour, for as long as they exist."
  type        = bool
  default     = false
}

# Storage account names must be unique in the whole world.
resource "random_string" "suffix" {
  length  = 8
  special = false
  upper   = false
}

resource "azurerm_resource_group" "lab" {
  name     = "safety-lab"
  location = var.location
}

# Mistakes: files can be made public, plain HTTP works, and the master keys work.
resource "azurerm_storage_account" "files" {
  name                            = "safetylab${random_string.suffix.result}"
  resource_group_name             = azurerm_resource_group.lab.name
  location                        = azurerm_resource_group.lab.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  allow_nested_items_to_be_public = true
  https_traffic_only_enabled      = false
}

# Mistake: strangers can list and download everything in here. It stays empty.
resource "azurerm_storage_container" "public" {
  name                  = "everyone-can-read-this"
  storage_account_id    = azurerm_storage_account.files.id
  container_access_type = "container"
}

resource "azurerm_virtual_network" "lab" {
  name                = "lab-network"
  resource_group_name = azurerm_resource_group.lab.name
  location            = azurerm_resource_group.lab.location
  address_space       = ["10.0.0.0/24"]
}

resource "azurerm_subnet" "lab" {
  name                 = "machines"
  resource_group_name  = azurerm_resource_group.lab.name
  virtual_network_name = azurerm_virtual_network.lab.name
  address_prefixes     = ["10.0.0.0/27"]
}

# Mistakes: SSH and a database port are open to the whole internet.
# There is no machine behind this firewall, so nobody can get in anywhere.
resource "azurerm_network_security_group" "lab" {
  name                = "lab-firewall"
  resource_group_name = azurerm_resource_group.lab.name
  location            = azurerm_resource_group.lab.location

  security_rule {
    name                       = "ssh-from-anywhere"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "22"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }

  security_rule {
    name                       = "database-from-anywhere"
    priority                   = 110
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "5432"
    source_address_prefix      = "Internet"
    destination_address_prefix = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "lab" {
  subnet_id                 = azurerm_subnet.lab.id
  network_security_group_id = azurerm_network_security_group.lab.id
}

# --- These two cost money, so they are off unless you ask for them. ---

resource "azurerm_public_ip" "unused" {
  count               = var.paid ? 1 : 0
  name                = "unused-address"
  resource_group_name = azurerm_resource_group.lab.name
  location            = azurerm_resource_group.lab.location
  allocation_method   = "Static"
  sku                 = "Standard"
}

resource "azurerm_managed_disk" "unused" {
  count                = var.paid ? 1 : 0
  name                 = "unused-disk"
  resource_group_name  = azurerm_resource_group.lab.name
  location             = azurerm_resource_group.lab.location
  storage_account_type = "StandardSSD_LRS"
  create_option        = "Empty"
  disk_size_gb         = 4
}

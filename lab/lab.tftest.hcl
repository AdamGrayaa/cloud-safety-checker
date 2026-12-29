# Checks the lab against a pretend Azure, so it needs no account and costs nothing.

mock_provider "azurerm" {
  mock_resource "azurerm_storage_account" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/safety-lab/providers/Microsoft.Storage/storageAccounts/safetylab"
    }
  }
  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/safety-lab/providers/Microsoft.Network/virtualNetworks/lab-network/subnets/machines"
    }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/safety-lab/providers/Microsoft.Network/networkSecurityGroups/lab-firewall"
    }
  }
}

run "free_unless_asked" {
  assert {
    condition     = length(azurerm_public_ip.unused) == 0 && length(azurerm_managed_disk.unused) == 0
    error_message = "Nothing that costs money may be created by default."
  }
  assert {
    condition     = azurerm_storage_container.public.container_access_type == "container"
    error_message = "The lab needs a public container for the checker to find."
  }
}

run "paid_when_asked" {
  variables {
    paid = true
  }
  assert {
    condition     = length(azurerm_public_ip.unused) == 1 && azurerm_managed_disk.unused[0].disk_size_gb == 4
    error_message = "The paid examples must stay as small as possible."
  }
}

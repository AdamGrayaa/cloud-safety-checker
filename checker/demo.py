"""A made-up Azure account with typical mistakes, for the sample report and the tests.

DemoAzure answers the same questions as the real thing, in the same shape, so a demo run
goes through exactly the same code as a real one.
"""
from .azure import DETAILS, LISTS, AzureError

SUBSCRIPTION = "00000000-0000-0000-0000-000000000000"
BASE = "/subscriptions/" + SUBSCRIPTION
ROLES = BASE + "/providers/Microsoft.Authorization/roleDefinitions/"


def resource(group, service, name, properties=None, **extra):
    return dict({"id": "%s/resourceGroups/%s/providers/%s/%s" % (BASE, group, service, name), "name": name, "type": service,
                 "location": "francecentral", "properties": properties or {}}, **extra)


def rule(name, priority, port, source="*", access="Allow", direction="Inbound", **extra):
    return {"name": name, "properties": dict({
        "priority": priority, "direction": direction, "access": access, "protocol": "Tcp", "sourcePortRange": "*",
        "destinationPortRange": port, "sourceAddressPrefix": source, "destinationAddressPrefix": "*"}, **extra)}


def role(who, role_id, kind="User"):
    return {"id": BASE + "/providers/Microsoft.Authorization/roleAssignments/" + who, "name": who, "properties": {
        "principalId": who, "principalType": kind, "roleDefinitionId": ROLES + role_id, "scope": BASE}}


def demo_account():
    """Everything in the made-up account, sorted under the names used in azure.py."""
    storage = LISTS["storage"][0]
    good_storage = {"allowBlobPublicAccess": False, "supportsHttpsTrafficOnly": True, "minimumTlsVersion": "TLS1_2",
                    "allowSharedKeyAccess": False}
    uploads = resource("webshop", storage, "shopuploads", dict(
        good_storage, allowBlobPublicAccess=True, allowSharedKeyAccess=True))
    old_files = resource("old-lab", storage, "labfiles2025", dict(
        good_storage, supportsHttpsTrafficOnly=False, minimumTlsVersion="TLS1_0", allowSharedKeyAccess=True))
    website_files = resource("portfolio", storage, "portfoliofiles", good_storage)
    database = resource("webshop", LISTS["postgres"][0], "shop-database", {"network": {"publicNetworkAccess": "Enabled"}})
    machine = resource("old-lab", LISTS["vms"][0], "lab-machine", {
        "hardwareProfile": {"vmSize": "Standard_B1s"},
        "storageProfile": {"osDisk": {"osType": "Linux"}},
        "osProfile": {"linuxConfiguration": {"disablePasswordAuthentication": False}}})
    subnet = [{"id": BASE + "/resourceGroups/webshop/providers/Microsoft.Network/virtualNetworks/shop-network/subnets/main"}]

    return {
        "subscription": {"id": BASE, "subscriptionId": SUBSCRIPTION, "displayName": "Sample account",
                         "subscriptionPolicies": {"quotaId": "PayAsYouGo_2014-09-01", "spendingLimit": "Off"}},
        "storage": [uploads, old_files, website_files],
        "containers": {
            uploads["id"]: [{"name": "invoices", "properties": {"publicAccess": "Container"}},
                            {"name": "backups", "properties": {"publicAccess": "None"}}],
            old_files["id"]: [{"name": "notes", "properties": {"publicAccess": "None"}}]},
        "nsgs": [
            resource("webshop", LISTS["nsgs"][0], "shop-firewall", {
                "subnets": subnet, "securityRules": [rule("allow-https", 100, "443"),
                                                     rule("office-ssh", 110, "22", "203.0.113.8/32")]}),
            resource("old-lab", LISTS["nsgs"][0], "lab-firewall", {
                "networkInterfaces": [{"id": machine["id"] + "-nic"}],
                "securityRules": [rule("ssh-from-anywhere", 300, "22")]})],
        "public_ips": [
            resource("old-lab", LISTS["public_ips"][0], "lab-address-old", {
                "publicIPAllocationMethod": "Static", "publicIPAddressVersion": "IPv4"}, sku={"name": "Standard"}),
            resource("old-lab", LISTS["public_ips"][0], "lab-address", {
                "publicIPAllocationMethod": "Static", "ipConfiguration": {"id": "nic"}}, sku={"name": "Standard"})],
        "nat_gateways": [],
        "vms": [machine],
        "vm_status": [dict(machine, properties={"instanceView": {"statuses": [
            {"code": "ProvisioningState/succeeded"}, {"code": "PowerState/stopped"}]}})],
        "disks": [
            resource("old-lab", LISTS["disks"][0], "lab-machine-disk", {"diskState": "Reserved", "diskSizeGB": 30},
                     managedBy=machine["id"], sku={"name": "StandardSSD_LRS"}),
            resource("old-lab", LISTS["disks"][0], "forgotten-disk", {"diskState": "Unattached", "diskSizeGB": 128},
                     sku={"name": "StandardSSD_LRS"})],
        "snapshots": [resource("old-lab", LISTS["snapshots"][0], "before-upgrade", {
            "diskSizeGB": 30, "timeCreated": "2026-06-02T09:12:44.1234567+00:00"})],
        "sql": [], "mysql": [], "cosmos": [],
        "postgres": [database],
        "postgres_firewall": {database["id"]: [
            {"name": "temporary-test", "properties": {"startIpAddress": "0.0.0.0", "endIpAddress": "255.255.255.255"}}]},
        "vaults": [resource("webshop", LISTS["vaults"][0], "shop-secrets", {
            "enablePurgeProtection": True, "publicNetworkAccess": "Enabled"})],
        "registries": [resource("webshop", LISTS["registries"][0], "shopimages", {
            "adminUserEnabled": True, "anonymousPullEnabled": False})],
        "websites": [resource("portfolio", LISTS["websites"][0], "my-portfolio", {"httpsOnly": True}, kind="app,linux")],
        "app_plans": [
            resource("portfolio", LISTS["app_plans"][0], "portfolio-plan", {"numberOfSites": 1}, kind="linux",
                     sku={"name": "F1", "tier": "Free", "capacity": 1}),
            resource("old-lab", LISTS["app_plans"][0], "lab-plan", {"numberOfSites": 0}, kind="linux",
                     sku={"name": "B1", "tier": "Basic", "capacity": 1})],
        "container_apps": [resource("webshop", LISTS["container_apps"][0], "shop-api", {
            "configuration": {"ingress": {"external": True, "allowInsecure": False}},
            "template": {"scale": {"minReplicas": 1}, "containers": [{"name": "api", "env": [
                {"name": "DB_PASSWORD", "value": "this-text-must-never-reach-the-report"},
                {"name": "PAYMENT_TOKEN", "secretRef": "payment-token"},
                {"name": "TOKEN_URL", "value": "https://example.com/token"}]}]}})],
        "roles": [role("11111111-1111-1111-1111-111111111111", "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"),
                  role("22222222-2222-2222-2222-222222222222", "b24988ac-6180-42a0-ab88-20f7382dd24c", "ServicePrincipal"),
                  role("33333333-3333-3333-3333-333333333333", "acdd72a7-3385-48ef-bd42-f606fba81ae7")],
        "budgets": [],
        # Things no check looks at. The report shows them as "not checked".
        "others": [resource("webshop", "Microsoft.Network/virtualNetworks", "shop-network"),
                   resource("old-lab", "Microsoft.Network/networkInterfaces", "lab-machine-nic")],
    }


class DemoAzure:
    """Stands in for azure.Azure. `refuse` makes chosen lists fail, to see how the report copes."""

    def __init__(self, account=None, refuse=()):
        self.subscription = SUBSCRIPTION
        self.account = account or demo_account()
        self.refuse = refuse

    def get(self, path, version, **query):
        assert path == BASE
        return self.account["subscription"]

    def list(self, path, version, **query):
        for name, (parent, extra, _) in DETAILS.items():
            if path.endswith(extra) and any(path == item["id"] + extra for item in self.account[parent]):
                return self._answer(name, self.account.get(name, {}).get(path[:-len(extra)], []))
        kind = path.split("/providers/")[-1]
        if path == BASE + "/resources":
            return self._answer("resources", [item for name in LISTS for item in self.account[name]] + self.account["others"])
        if kind == "Microsoft.Authorization/roleAssignments":
            return self._answer("roles", self.account["roles"])
        if kind == "Microsoft.Consumption/budgets":
            return self._answer("budgets", self.account["budgets"])
        if query.get("statusOnly"):
            return self._answer("vm_status", self.account["vm_status"])
        name = next(name for name, (listed, _) in LISTS.items() if listed == kind)
        return self._answer(name, self.account[name])

    def _answer(self, name, items):
        if name in self.refuse:
            raise AzureError("AuthorizationFailed", "Your account is not allowed to read this.")
        return items


# Public prices in France Central, in euros, read from Microsoft's price list on 29 December 2026.
PRICE_LIST = [
    ("Virtual Network", "IP Addresses", "Standard", "Standard IPv4 Static Public IP", "", "1 Hour", 0.0046, "francecentral"),
    ("Azure App Service", "Azure App Service Basic Plan - Linux", "B1", "B1", "", "1 Hour", 0.0164, "francecentral"),
    ("Azure App Service", "Azure App Service Basic Plan", "B1", "B1 App", "", "1 Hour", 0.0857, "francecentral"),
    ("Virtual Machines", "Virtual Machines BS Series", "B1s", "B1s", "Standard_B1s", "1 Hour", 0.0108, "francecentral"),
    ("Virtual Machines", "Virtual Machines BS Series Windows", "B1s", "B1s", "Standard_B1s", "1 Hour", 0.0144, "francecentral"),
    ("NAT Gateway", "NAT Gateway", "Standard", "Standard Gateway", "", "1 Hour", 0.0410, "Global"),
    ("Storage", "Standard SSD Managed Disks", "E1 LRS", "E1 LRS Disk", "", "1/Month", 0.3008, "francecentral"),
    ("Storage", "Standard SSD Managed Disks", "E10 LRS", "E10 LRS Disk", "", "1/Month", 9.6258, "francecentral"),
]
COLUMNS = ("serviceName", "productName", "skuName", "meterName", "armSkuName", "unitOfMeasure", "retailPrice", "armRegionName")


def demo_prices(text):
    """Answers a price question the way Microsoft's price list does."""
    wanted = dict(part.replace("''", "'").split(" eq ") for part in text.split(" and "))
    wanted = {key: value.strip("'") for key, value in wanted.items()}
    rows = [dict(zip(COLUMNS, row), priceType="Consumption", tierMinimumUnits=0.0) for row in PRICE_LIST]
    return [row for row in rows if all(row[key] == value for key, value in wanted.items())]

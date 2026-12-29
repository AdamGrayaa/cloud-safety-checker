"""Looks up what things cost in Microsoft's public price list.

Azure does not share the real bill of an "Azure for Students" account with programs,
so the report uses the public price instead. The price list needs no sign-in and is
never told anything about the account: only a region and a product name.
"""
import http.client
import json
import re
import urllib.parse
import urllib.request

ADDRESS = "https://prices.azure.com/api/retail/prices"
HOURS_IN_A_MONTH = 730  # the number Microsoft uses in its own price calculator

# Azure sells managed disks in fixed sizes. A 40 GB disk is billed as the next size up.
DISK_SIZES = [(4, 1), (8, 2), (16, 3), (32, 4), (64, 6), (128, 10), (256, 15), (512, 20), (1024, 30),
              (2048, 40), (4096, 50), (8192, 60), (16384, 70), (32767, 80)]
DISK_LETTERS = {"Standard_LRS": ("S", "LRS"), "StandardSSD_LRS": ("E", "LRS"), "StandardSSD_ZRS": ("E", "ZRS"),
                "Premium_LRS": ("P", "LRS"), "Premium_ZRS": ("P", "ZRS")}


class Prices:
    """fetch(filter_text) returns the matching rows of the price list."""

    def __init__(self, currency="EUR", fetch=None):
        self.currency = currency
        self.failed = False
        self._fetch = fetch or self._download
        self._known = {}

    def disk(self, disk):
        letter, copies = DISK_LETTERS.get((disk.get("sku") or {}).get("name"), (None, None))
        size = (disk.get("properties") or {}).get("diskSizeGB")
        if not letter or not size:
            return None
        number = next((n for limit, n in DISK_SIZES if size <= limit), None)
        if number is None:
            return None
        if letter == "S":
            number = max(number, 4)  # the smallest hard disk Azure sells is 32 GB
        return self._month(disk, meterName="%s%d %s Disk" % (letter, number, copies))

    def public_ip(self, address):
        if (address.get("properties") or {}).get("publicIPAddressVersion") == "IPv6":
            return None
        kind = (address.get("sku") or {}).get("name") or "Basic"
        method = (address.get("properties") or {}).get("publicIPAllocationMethod") or "Static"
        return self._month(address, serviceName="Virtual Network",
                           meterName="%s IPv4 %s Public IP" % (kind, method))

    def nat_gateway(self, gateway):
        if (gateway.get("sku") or {}).get("name", "Standard") != "Standard":
            return None  # newer kinds have their own price
        return self._month(gateway, region="Global", serviceName="NAT Gateway", meterName="Standard Gateway")

    def app_plan(self, plan):
        sku = plan.get("sku") or {}
        name = re.sub(r"(?<=\d)v(?=\d)", " v", sku.get("name") or "")  # Azure writes P1v3 in one place, "P1 v3" in the other
        linux = "linux" in (plan.get("kind") or "").lower()
        price = self._month(plan, serviceName="Azure App Service", skuName=name,
                            keep=lambda row: row["productName"].endswith("- Linux") == linux)
        return price and price * max(sku.get("capacity") or 1, 1)

    def vm(self, machine):
        properties = machine.get("properties") or {}
        size = (properties.get("hardwareProfile") or {}).get("vmSize")
        disk = (properties.get("storageProfile") or {}).get("osDisk") or {}
        windows = disk.get("osType") == "Windows"
        if not size or properties.get("priority") in ("Spot", "Low"):
            return None
        return self._month(machine, serviceName="Virtual Machines", armSkuName=size, keep=lambda row: (
            row["productName"].endswith("Windows") == windows
            and not re.search("Spot|Low Priority", row.get("skuName", ""))))

    def _month(self, resource, region=None, keep=lambda row: True, **wanted):
        """The price of one month, or None unless exactly one price fits."""
        wanted = dict(wanted, armRegionName=region or resource.get("location", "").replace(" ", "").lower(),
                      priceType="Consumption")
        text = " and ".join("%s eq '%s'" % (key, str(value).replace("'", "''"))
                            for key, value in sorted(wanted.items()))
        if text not in self._known:
            if self.failed:
                return None  # it did not answer before, so don't make the person wait again
            try:
                self._known[text] = self._fetch(text)
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                self.failed = True
                self._known[text] = []
        found = {(row["retailPrice"], row["unitOfMeasure"]) for row in self._known[text]
                 if not row.get("tierMinimumUnits") and keep(row)}
        if len(found) != 1:
            return None
        price, unit = found.pop()
        return {"1 Hour": price * HOURS_IN_A_MONTH, "1/Month": price}.get(unit)

    def _download(self, text):
        query = urllib.parse.urlencode({"currencyCode": "'%s'" % self.currency, "$filter": text})
        with urllib.request.urlopen(ADDRESS + "?" + query, timeout=20) as answer:
            return json.loads(answer.read())["Items"]

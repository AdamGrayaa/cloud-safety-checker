"""Reads an Azure account. It can only look: there is no code here that writes.

Every request is a GET to Azure's management address, so the scanner could not
change or delete anything even if the person running it is allowed to.
"""
import http.client
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HOST = "management.azure.com"

# What to read: a short name, Azure's name for it, and the version of the API to use.
LISTS = {
    "storage": ("Microsoft.Storage/storageAccounts", "2025-08-01"),
    "nsgs": ("Microsoft.Network/networkSecurityGroups", "2026-01-01"),
    "public_ips": ("Microsoft.Network/publicIPAddresses", "2026-01-01"),
    "nat_gateways": ("Microsoft.Network/natGateways", "2026-01-01"),
    "vms": ("Microsoft.Compute/virtualMachines", "2026-04-01"),
    "disks": ("Microsoft.Compute/disks", "2025-01-02"),
    "snapshots": ("Microsoft.Compute/snapshots", "2025-01-02"),
    "sql": ("Microsoft.Sql/servers", "2023-08-01"),
    "postgres": ("Microsoft.DBforPostgreSQL/flexibleServers", "2024-08-01"),
    "mysql": ("Microsoft.DBforMySQL/flexibleServers", "2023-12-30"),
    "cosmos": ("Microsoft.DocumentDB/databaseAccounts", "2025-04-15"),
    "vaults": ("Microsoft.KeyVault/vaults", "2025-05-01"),
    "registries": ("Microsoft.ContainerRegistry/registries", "2025-04-01"),
    "websites": ("Microsoft.Web/sites", "2026-03-15"),
    "app_plans": ("Microsoft.Web/serverfarms", "2026-03-15"),
    "container_apps": ("Microsoft.App/containerApps", "2025-07-01"),
}

# Some answers need one more question for each resource: parent list, path to add, API version.
DETAILS = {
    "containers": ("storage", "/blobServices/default/containers", "2025-08-01"),
    "sql_firewall": ("sql", "/firewallRules", "2023-08-01"),
    "postgres_firewall": ("postgres", "/firewallRules", "2024-08-01"),
    "mysql_firewall": ("mysql", "/firewallRules", "2023-12-30"),
}


class AzureError(Exception):
    """Azure refused or failed. `code` is Azure's own short name for the reason."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Following a redirect would hand the sign-in token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


class Azure:
    def __init__(self, token, subscription, opener=None, sleep=time.sleep):
        self.subscription = subscription
        self._token = token
        self._opener = opener or urllib.request.build_opener(_NoRedirects)
        self._sleep = sleep

    @classmethod
    def from_cli(cls, subscription=None):
        """Borrow the sign-in that the Azure command line tool already has."""
        command = [shutil.which("az") or "az", "account", "get-access-token",
                   "--resource", "https://management.azure.com/", "--output", "json"]
        if subscription:
            command += ["--subscription", subscription]
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=90)
        except FileNotFoundError:
            raise AzureError("NoCli", "The Azure command line tool (az) is not installed. "
                             "The easiest place to run this is https://shell.azure.com, which has it.")
        except subprocess.TimeoutExpired:
            raise AzureError("NoAnswer", "The Azure command line tool did not answer. Try again.")
        if done.returncode != 0:
            raise AzureError("SignedOut", "Azure did not accept the sign-in. Run `az login`, then try again.\n"
                             + done.stderr.strip())
        answer = json.loads(done.stdout)
        return cls(answer["accessToken"], answer["subscription"])

    def get(self, path, version, **query):
        """Ask one question. Returns Azure's answer as a dictionary."""
        query["api-version"] = version
        return self._fetch("https://" + HOST + urllib.parse.quote(path) + "?" + urllib.parse.urlencode(query))

    def list(self, path, version, **query):
        """Ask for a list, following Azure's "next page" links to the end."""
        page = self.get(path, version, **query)
        items = list(page.get("value") or [])
        seen = set()
        while page.get("nextLink"):
            link = page["nextLink"]
            if link in seen:
                raise AzureError("Loop", "Azure sent the same page twice.")
            seen.add(link)
            page = self._fetch(link)
            items += page.get("value") or []
        return items

    def _fetch(self, url):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc.lower() not in (HOST, HOST + ":443"):
            raise AzureError("WrongAddress", "Refused to send the sign-in to " + parts.netloc)
        request = urllib.request.Request(url, headers={
            "Authorization": "Bearer " + self._token, "Accept": "application/json"}, method="GET")
        for attempt in range(4):
            last = attempt == 3
            try:
                with self._opener.open(request, timeout=40) as answer:
                    return json.loads(answer.read() or b"{}")
            except urllib.error.HTTPError as error:
                if not last and (error.code == 429 or error.code >= 500):
                    self._sleep(_wait(error.headers.get("Retry-After"), attempt))
                    continue
                raise _explain(error)
            except (OSError, http.client.HTTPException) as error:
                if last:
                    raise AzureError("NoAnswer", "Azure did not answer: %s" % error)
                self._sleep(2 ** attempt)
            except ValueError:
                raise AzureError("BadAnswer", "Azure sent something that is not JSON.")


def _wait(header, attempt):
    try:
        return min(max(float(header), 0), 30)
    except (TypeError, ValueError):
        return 2 ** attempt


def _explain(error):
    code, message = str(error.code), "Azure answered with error %s." % error.code
    try:
        body = json.loads(error.read())
        body = body.get("error") or body
        code = body.get("code") or code
        message = body.get("message") or message
    except (ValueError, AttributeError, OSError):
        pass
    if error.code == 403:
        message = "Your account is not allowed to read this."
    return AzureError(code, message)


def stops_when_empty(subscription):
    """True if Azure switches the account off when the credit is gone, instead of sending a bill."""
    policies = subscription.get("subscriptionPolicies") or {}
    return policies.get("spendingLimit") == "On" or (policies.get("quotaId") or "").startswith("AzureForStudents")


def _has_no_details(item):
    """Azure answers with an error if you ask these for containers or firewall rules."""
    network = (item.get("properties") or {}).get("network") or {}
    return item.get("kind") == "FileStorage" or network.get("publicNetworkAccess") == "Disabled"


def read_account(azure):
    """Read everything the checks need.

    Returns {"subscription": {...}, "resources": [...], "problems": {name: reason}, name: [...]}.
    Something Azure would not show us goes into "problems". A check that needed it then
    says "couldn't check", never "all fine".
    """
    base = "/subscriptions/" + azure.subscription
    account = {"problems": {}}

    # The first question also proves that the sign-in works, so an error here stops the scan.
    account["subscription"] = azure.get(base, "2022-12-01")

    jobs = {name: (base + "/providers/" + kind, version, {}) for name, (kind, version) in LISTS.items()}
    jobs["resources"] = (base + "/resources", "2021-04-01", {})
    jobs["vm_status"] = (base + "/providers/Microsoft.Compute/virtualMachines", "2026-04-01", {"statusOnly": "true"})
    jobs["roles"] = (base + "/providers/Microsoft.Authorization/roleAssignments", "2022-04-01",
                     {"$filter": "atScope()"})
    jobs["budgets"] = (base + "/providers/Microsoft.Consumption/budgets", "2024-08-01", {})

    with ThreadPoolExecutor(max_workers=8) as pool:
        def run(wanted):
            asked = {key: pool.submit(azure.list, path, version, **query)
                     for key, (path, version, query) in wanted.items()}
            for key, answer in asked.items():
                name = key if isinstance(key, str) else key[0]
                try:
                    yield key, answer.result()
                except AzureError as error:
                    # The account never used this service, so there is nothing to find.
                    if error.code not in ("MissingSubscriptionRegistration", "SubscriptionNotRegistered"):
                        account["problems"][name] = str(error)
                    yield key, []

        for name, items in run(jobs):
            account[name] = items

        more = {}
        for name, (parent, path, version) in DETAILS.items():
            account[name] = []
            if parent in account["problems"]:
                account["problems"][name] = account["problems"][parent]
            for item in account[parent]:
                if _has_no_details(item):
                    continue
                more[(name, item["id"])] = (item["id"] + path, version, {})
        for (name, parent_id), items in run(more):
            account[name] += [dict(item, parent=parent_id) for item in items]

    account["databases"] = account["sql"] + account["postgres"] + account["mysql"]
    account["account"] = [account["subscription"]]
    if stops_when_empty(account["subscription"]):
        account["problems"].pop("budgets", None)  # no budget is needed, so not seeing them is no problem
    return account

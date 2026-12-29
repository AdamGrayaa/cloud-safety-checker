"""The checks. Each one looks at what Azure returned and yields what is wrong.

A check never talks to Azure itself. It gets the account as plain data, which is why
every check can be tested without an Azure account.

To add one: write a function that yields Finding objects and put @check(...) above it.
"""
import ipaddress
import re
import shlex
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, List, Optional

from .azure import stops_when_empty

TODAY, SOON, KNOW = "today", "soon", "know"
URGENCY = [TODAY, SOON, KNOW]  # most urgent first
SECURITY, MONEY = "security", "money"


@dataclass
class Finding:
    resource: str                   # the full Azure id
    problem: str                    # one sentence about this resource
    command: str = ""               # what to type to fix it
    urgency: str = ""               # empty means the check's usual urgency
    part: str = ""                  # which part of the resource, if it can have several problems
    monthly: Optional[float] = None  # what it costs a month at the public price
    check: Optional["Check"] = None

    @property
    def id(self):
        """Stays the same between scans, so the report can tell what got fixed."""
        return "|".join([self.check.id, self.resource.lower(), self.part.lower()])


@dataclass
class Check:
    id: str
    title: str
    kind: str
    urgency: str
    needs: List[str]  # the lists it reads; the first one holds the resources it is about
    why: str
    fix: str
    careful: str
    about: str        # what the resources are called, in plain words
    run: Callable = field(repr=False, default=None)


@dataclass
class Result:
    check: Check
    findings: List[Finding]
    looked_at: int
    trouble: str = ""  # why some or all of it could not be checked

    @property
    def state(self):
        if self.findings:
            return "found"
        if self.trouble:
            return "unknown"
        return "clear" if self.looked_at else "none"


CHECKS = []


def check(id, title, kind, urgency, needs, why, fix, about, careful=""):
    def add(function):
        CHECKS.append(Check(id, title, kind, urgency, needs.split(), why, fix, careful, about, function))
        return function
    return add


def run_checks(account, prices, now=None):
    now = now or datetime.now(timezone.utc)
    results = []
    for each in CHECKS:
        findings = list(each.run(account, prices, now))
        for finding in findings:
            finding.check = each
            finding.urgency = finding.urgency or each.urgency
        trouble = next((account["problems"][name] for name in each.needs if name in account["problems"]), "")
        results.append(Result(each, findings, len(account.get(each.needs[0]) or []), trouble))
    return results


# --- small helpers -----------------------------------------------------------

def props(resource):
    return resource.get("properties") or {}


def name_of(resource_id):
    return resource_id.rstrip("/").split("/")[-1]


def group_of(resource_id):
    found = re.search("/resourceGroups/([^/]+)", resource_id, re.I)
    return found.group(1) if found else ""


def az(command, resource_id, flag="--name", rest=""):
    """Build a command line. Names are quoted, so an odd name can't smuggle in a second command."""
    words = [command, "--resource-group", shlex.quote(group_of(resource_id)), flag, shlex.quote(name_of(resource_id))]
    return " ".join(words + ([rest] if rest else []))


def children(account, name, parent):
    return [item for item in account[name] if item["parent"].lower() == parent["id"].lower()]


# --- storage -----------------------------------------------------------------

def _public_containers(account, store):
    """The containers a stranger can really open. The settings of the whole account win over each container's."""
    if props(store).get("allowBlobPublicAccess") is False:
        return []
    if (props(store).get("publicNetworkAccess") in ("Disabled", "SecuredByPerimeter")
            or (props(store).get("networkAcls") or {}).get("defaultAction") == "Deny"):
        return []
    return [box for box in children(account, "containers", store)
            if props(box).get("publicAccess") in ("Blob", "Container")]


@check("storage-public-files", "Files anyone on the internet can open", SECURITY, TODAY, "storage containers",
       why="Anyone who has or guesses the link can download these files without signing in. "
           "Forgotten public storage is one of the most common ways companies leak customer data.",
       fix="Turn off public access for the whole storage account. Apps that sign in keep working.",
       careful="If a public website shows pictures from here, they will stop loading. Give those files their own storage account.",
       about="storage accounts")
def _(account, prices, now):
    for store in account["storage"]:
        for box in _public_containers(account, store):
            yield Finding(store["id"], part=box["name"], problem=(
                "Anyone can list and download everything in the container “%s”."
                if props(box)["publicAccess"] == "Container"
                else "Anyone with a link can download files from the container “%s”.") % box["name"],
                command=az("az storage account update", store["id"], rest="--allow-blob-public-access false"))


@check("storage-public-possible", "Storage that could be made public by mistake", SECURITY, SOON, "storage containers",
       why="No stranger can open a file yet, but one wrong click would be enough. "
           "Turning the switch off for the whole account makes that mistake impossible.",
       fix="Turn off public access for the whole storage account.",
       about="storage accounts")
def _(account, prices, now):
    for store in account["storage"]:
        if props(store).get("allowBlobPublicAccess") and not _public_containers(account, store):
            yield Finding(store["id"], "Public access is allowed, although nothing here is public.",
                          az("az storage account update", store["id"], rest="--allow-blob-public-access false"))


@check("storage-http", "Storage that accepts unencrypted connections", SECURITY, SOON, "storage",
       why="Over plain HTTP, anyone on the same network can read or change files while they travel.",
       fix="Require HTTPS.", about="storage accounts")
def _(account, prices, now):
    for store in account["storage"]:
        if props(store).get("supportsHttpsTrafficOnly") is False:
            yield Finding(store["id"], "Files can be sent and received over plain HTTP.",
                          az("az storage account update", store["id"], rest="--https-only true"))


@check("storage-old-tls", "Storage set up for outdated encryption", SECURITY, KNOW, "storage",
       why="TLS 1.0 and 1.1 have known weaknesses. Microsoft announced the end of both for storage in February 2026, "
           "but this account is still set to allow them.",
       fix="Set the minimum to TLS 1.2.", about="storage accounts")
def _(account, prices, now):
    for store in account["storage"]:
        # Azure's documentation says that a missing value means TLS 1.0.
        if props(store).get("minimumTlsVersion", "TLS1_0") in ("TLS1_0", "TLS1_1"):
            yield Finding(store["id"], "The lowest allowed version is TLS 1.%s." % props(store).get("minimumTlsVersion", "TLS1_0")[-1],
                          az("az storage account update", store["id"], rest="--min-tls-version TLS1_2"))


@check("storage-keys", "Storage that can be opened with a master key", SECURITY, KNOW, "storage",
       why="An account key opens everything, never expires and does not say who used it. "
           "Signing in with a personal or app identity can be limited and switched off.",
       fix="Move apps to identity sign-in, then switch the keys off.",
       careful="Anything that still uses a key stops working, so check that first.", about="storage accounts")
def _(account, prices, now):
    for store in account["storage"]:
        if props(store).get("allowSharedKeyAccess") is not False:
            yield Finding(store["id"], "The two account keys work, and each opens everything inside.",
                          az("az storage account update", store["id"], rest="--allow-shared-key-access false"))


# --- network -----------------------------------------------------------------

REMOTE_CONTROL = {22: "SSH", 3389: "Remote Desktop", 23: "Telnet", 5985: "WinRM", 5986: "WinRM"}
DATABASES = {1433: "SQL Server", 1521: "Oracle", 3306: "MySQL", 5432: "PostgreSQL",
             6379: "Redis", 9200: "Elasticsearch", 27017: "MongoDB"}


def _several(rule, name):
    """Azure keeps one value in "xPrefix" and several in "xPrefixes"."""
    many = rule.get(name + ("es" if name.endswith("x") else "s")) or []
    one = rule.get(name)
    return many + ([one] if one else [])


def _from_anywhere(rule):
    for source in _several(rule, "sourceAddressPrefix"):
        if source.lower() in ("*", "internet", "any"):
            return True
        try:
            # /0 is everything. /1 is half of everything, a known way around a check for /0.
            if ipaddress.ip_network(source, strict=False).prefixlen <= 1:
                return True
        except ValueError:
            pass  # a name such as "VirtualNetwork", which is not the internet
    return False


def _everyone(rule):
    return any(source.lower() in ("*", "internet", "any", "0.0.0.0/0") for source in _several(rule, "sourceAddressPrefix"))


def _has_port(rule, port):
    for ports in _several(rule, "destinationPortRange"):
        first, _, last = ports.partition("-")
        if ports == "*" or (first.isdigit() and int(first) <= port <= int(last if last.isdigit() else first)):
            return True
    return False


def opening_rule(firewall, port):
    """The rule that lets the internet reach this port, or None. Azure uses the first rule that fits."""
    rules = [dict(props(rule), name=rule.get("name")) for rule in props(firewall).get("securityRules") or []]
    for rule in sorted(rules, key=lambda rule: rule.get("priority", 65000)):
        if rule.get("direction") != "Inbound" or not _has_port(rule, port):
            continue
        if (rule.get("protocol") or "*").lower() not in ("*", "tcp"):
            continue
        if rule.get("access") == "Allow" and _from_anywhere(rule):
            return rule
        if (rule.get("access") == "Deny" and _everyone(rule) and "*" in _several(rule, "sourcePortRange")
                and "*" in _several(rule, "destinationAddressPrefix")):
            return None  # everything after this is already blocked
    return None


def _open_ports(account, ports, all_ports_too):
    for firewall in account["nsgs"]:
        by_rule = {}
        for port, service in ports.items():
            rule = opening_rule(firewall, port)
            if rule:
                by_rule.setdefault(rule["name"], (rule, []))[1].append((port, service))
        used = props(firewall).get("subnets") or props(firewall).get("networkInterfaces")
        for rule_name, (rule, open_now) in by_rule.items():
            if "*" in _several(rule, "destinationPortRange") or "0-65535" in _several(rule, "destinationPortRange"):
                if not all_ports_too:
                    continue  # the other check already reports a rule that opens everything
                problem = "The rule “%s” lets the whole internet reach every port." % rule_name
            else:
                services = list(dict.fromkeys("%s (port %d)" % (service, port) for port, service in open_now))
                problem = "The rule “%s” lets the whole internet reach %s." % (rule_name, " and ".join(services))
            if not used:
                problem += " Nothing uses this firewall yet."
            yield Finding(firewall["id"], problem, part=rule_name, urgency="" if used else SOON,
                          command=az("az network nsg rule update", firewall["id"], "--nsg-name",
                                     "--name %s --source-address-prefixes YOUR_ADDRESS" % shlex.quote(rule_name)))


@check("network-remote-control", "Remote control open to the whole internet", SECURITY, TODAY, "nsgs",
       why="Bots try passwords on open SSH and Remote Desktop ports all day, on every address on the internet. A second "
           "firewall may still block them, but this one lets everybody through.",
       fix="Allow only your own address. Search the web for “what is my IP” and put it in place of YOUR_ADDRESS.",
       careful="Your address at home can change. If you can't connect one day, look it up again.",
       about="network firewalls")
def _(account, prices, now):
    yield from _open_ports(account, REMOTE_CONTROL, all_ports_too=True)


@check("network-database", "Database ports open to the whole internet", SECURITY, TODAY, "nsgs",
       why="A database should only talk to the app that uses it. Bots search the whole internet for open ones.",
       fix="Allow only the address of the app that uses it. Put that address in place of YOUR_ADDRESS.",
       careful="Everything else that connects through this rule loses access.",
       about="network firewalls")
def _(account, prices, now):
    yield from _open_ports(account, DATABASES, all_ports_too=False)


# --- databases ---------------------------------------------------------------

# The lists, the command that deletes a rule, and what that command calls the server and the rule.
DATABASE_KINDS = [("sql", "sql_firewall", "az sql server firewall-rule delete", "--server", "--name"),
                  ("postgres", "postgres_firewall", "az postgres flexible-server firewall-rule delete", "--server-name", "--name"),
                  ("mysql", "mysql_firewall", "az mysql flexible-server firewall-rule delete", "--name", "--rule-name")]


def _database_rules(account):
    for servers, rules, command, server_flag, rule_flag in DATABASE_KINDS:
        for server in account[servers]:
            # SQL keeps this switch in one place, PostgreSQL and MySQL in another.
            network = props(server).get("network") or {}
            if "Disabled" in (props(server).get("publicNetworkAccess"), network.get("publicNetworkAccess")):
                continue
            for rule in children(account, rules, server):
                try:
                    first, last = (int(ipaddress.IPv4Address(props(rule)[end])) for end in ("startIpAddress", "endIpAddress"))
                except (KeyError, ValueError):
                    continue
                yield server, rule["name"], first, last, az(
                    command, server["id"], server_flag, "%s %s" % (rule_flag, shlex.quote(rule["name"])))


@check("database-open", "Databases anyone can try to sign in to", SECURITY, TODAY,
       "databases sql postgres mysql sql_firewall postgres_firewall mysql_firewall",
       why="Only the password is left between the internet and your data.",
       fix="Delete the rule, then add one for the single address that needs access.",
       careful="Apps that reach the database through this rule lose access until you add theirs.", about="databases")
def _(account, prices, now):
    for server, rule, first, last, command in _database_rules(account):
        if last - first >= 2 ** 24:  # a sixteenth of the internet is already far too much
            yield Finding(server["id"], "The rule “%s” lets in %s." % (
                rule, "every address on the internet" if last - first >= 2 ** 32 - 2 else "millions of addresses"),
                command, part=rule)


@check("database-azure", "Databases open to every Azure customer", SECURITY, SOON,
       "databases sql postgres mysql sql_firewall postgres_firewall mysql_firewall",
       why="“Allow Azure services” sounds like your own services. It really means every computer on Azure, "
           "including those of strangers.",
       fix="Delete the rule, and connect your app through a private network or its own address.",
       careful="Your own Azure apps may use this rule. Give them their own way in first.", about="databases")
def _(account, prices, now):
    for server, rule, first, last, command in _database_rules(account):
        if first == last == 0:
            yield Finding(server["id"], "“Allow Azure services” is switched on.", command, part=rule)


@check("cosmos-keys", "Cosmos databases that can be opened with a master key", SECURITY, KNOW, "cosmos",
       why="The account key opens every database inside, never expires and does not say who used it. "
           "Signing in with a personal or app identity can be limited and switched off.",
       fix="Move apps to identity sign-in, then switch the keys off.",
       careful="Anything that still uses a key stops working, so check that first.", about="Cosmos databases")
def _(account, prices, now):
    for database in account["cosmos"]:
        if props(database).get("disableLocalAuth") is not True:
            yield Finding(database["id"], "The account keys work, and each opens everything inside.",
                          az("az resource update", database["id"], rest="--resource-type Microsoft.DocumentDB/databaseAccounts "
                                                                       "--set properties.disableLocalAuth=true"))


# --- apps and secrets --------------------------------------------------------

@check("website-http", "Websites that work without HTTPS", SECURITY, SOON, "websites",
       why="Without HTTPS, passwords and cookies travel as readable text.",
       fix="Send every visitor to HTTPS.", about="web apps")
def _(account, prices, now):
    for site in account["websites"]:
        if not props(site).get("httpsOnly"):
            kind = "functionapp" if "functionapp" in (site.get("kind") or "") else "webapp"
            yield Finding(site["id"], "Visitors can use it over plain HTTP.",
                          az("az %s update" % kind, site["id"], rest="--set httpsOnly=true"))


@check("container-http", "Container apps that work without HTTPS", SECURITY, SOON, "container_apps",
       why="Without HTTPS, passwords and cookies travel as readable text.",
       fix="Send every visitor to HTTPS.", about="container apps")
def _(account, prices, now):
    for app in account["container_apps"]:
        ingress = (props(app).get("configuration") or {}).get("ingress") or {}
        if ingress.get("external") and ingress.get("allowInsecure"):
            yield Finding(app["id"], "Visitors can use it over plain HTTP.",
                          az("az containerapp ingress update", app["id"], rest="--allow-insecure false"))


SECRET_NAME = re.compile(r"(^|_)(PASSWORD|PASSWD|PWD|SECRET|TOKEN|APIKEY|API_KEY|ACCESS_KEY|ACCOUNT_KEY|PRIVATE_KEY|"
                         r"CONNECTION_STRING|CONNECTIONSTRING)($|_)", re.I)
# Values that carry a password whatever the setting is called, such as postgres://user:password@server.
SECRET_VALUE = re.compile(r"://[^/\s:@]*:[^/\s@]+@|\b(AccountKey|SharedAccessKey|Password|Pwd)\s*=\s*[^;\s]", re.I)
NOT_A_SECRET = re.compile(r"_(URL|URI|NAME|FILE|PATH|TTL|EXPIRY|LENGTH|LIFETIME|ENDPOINT|ISSUER)$", re.I)


@check("container-secrets", "Passwords stored as readable settings", SECURITY, SOON, "container_apps",
       why="Anyone who can look at the app in Azure can read this value, and it is copied into every old version. "
           "Azure has a separate place for secrets.",
       fix="Save the value as a secret and point the setting at it. Then change the password, because the old one was readable.",
       about="container apps")
def _(account, prices, now):
    for app in account["container_apps"]:
        template = props(app).get("template") or {}
        for container in (template.get("containers") or []) + (template.get("initContainers") or []):
            for setting in container.get("env") or []:
                name = setting.get("name") or ""
                value = setting.get("value") or ""
                named_like_one = SECRET_NAME.search(name) and not NOT_A_SECRET.search(name)
                # Only the setting's name is reported. Its value never leaves this function.
                if value and (named_like_one or SECRET_VALUE.search(value)):
                    secret = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")
                    yield Finding(app["id"], "The setting “%s” looks like a secret and is stored as plain text." % name,
                                  part="%s/%s" % (container.get("name"), name), command="\n".join([
                                      "read -rsp 'New value: ' NEW_VALUE",
                                      az("az containerapp secret set", app["id"], rest="--secrets %s=\"$NEW_VALUE\"" % secret),
                                      az("az containerapp update", app["id"], rest="--container-name %s --set-env-vars %s" % (
                                          shlex.quote(container.get("name") or ""),
                                          shlex.quote("%s=secretref:%s" % (name, secret))))]))


@check("registry-admin", "Container registries with a shared password", SECURITY, SOON, "registries",
       why="The admin account is one password that everybody shares, and it can replace the images your apps run.",
       fix="Switch the admin account off and let apps sign in with their own identity.",
       careful="Apps that download images with the admin password need their own identity first.", about="container registries")
def _(account, prices, now):
    for registry in account["registries"]:
        if props(registry).get("adminUserEnabled"):
            yield Finding(registry["id"], "The shared admin account is switched on.",
                          az("az acr update", registry["id"], rest="--admin-enabled false"))


@check("registry-public", "Container images anyone can download", SECURITY, SOON, "registries",
       why="Images often hold your source code and settings. With anonymous download on, nobody has to sign in to get them.",
       fix="Switch anonymous download off.", about="container registries")
def _(account, prices, now):
    for registry in account["registries"]:
        if props(registry).get("anonymousPullEnabled"):
            yield Finding(registry["id"], "Every image can be downloaded without signing in.",
                          az("az acr update", registry["id"], rest="--anonymous-pull-enabled false"))


@check("vault-purge", "Secrets that can be deleted for good", SECURITY, KNOW, "vaults",
       why="A deleted key vault can normally be brought back. Without purge protection, an attacker or a tired "
           "colleague can empty the bin too.",
       fix="Turn on purge protection.",
       careful="This cannot be turned off again, and the vault's name stays taken for up to 90 days after you delete it.",
       about="key vaults")
def _(account, prices, now):
    for vault in account["vaults"]:
        if not props(vault).get("enablePurgeProtection"):
            yield Finding(vault["id"], "Purge protection is off.",
                          az("az keyvault update", vault["id"], rest="--enable-purge-protection true"))


@check("vault-network", "Key vaults reachable from anywhere", SECURITY, KNOW, "vaults",
       why="People still need to sign in, but a stolen sign-in would work from any place in the world.",
       fix="Let the vault answer only to Azure's trusted services and the addresses you add.",
       careful="Add your own address first, or you lock yourself out until you change it back.", about="key vaults")
def _(account, prices, now):
    for vault in account["vaults"]:
        if (props(vault).get("publicNetworkAccess") or "Enabled").lower() == "enabled" and \
                (props(vault).get("networkAcls") or {}).get("defaultAction", "Allow") == "Allow":
            yield Finding(vault["id"], "It answers requests from every network.",
                          az("az keyvault update", vault["id"], rest="--default-action Deny --bypass AzureServices"))


@check("vm-password", "Virtual machines that accept a password", SECURITY, SOON, "vms",
       why="A password can be guessed. An SSH key practically can't.",
       fix="Sign in with an SSH key, check that it works, then switch passwords off on the machine: set "
           "PasswordAuthentication to no in /etc/ssh/sshd_config and restart SSH.",
       careful="Azure only reads its own setting when the machine is created, so this report keeps listing the machine "
               "until you create it again with keys only.", about="virtual machines")
def _(account, prices, now):
    for machine in account["vms"]:
        linux = (props(machine).get("osProfile") or {}).get("linuxConfiguration")
        if linux is not None and not linux.get("disablePasswordAuthentication"):
            yield Finding(machine["id"], "It was created with password sign-in switched on.")


# --- people ------------------------------------------------------------------

OWNER = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"
POWERFUL = {OWNER: "Owner",
            "b24988ac-6180-42a0-ab88-20f7382dd24c": "Contributor",
            "18d7d88d-d35e-4fb5-a5c3-7773c20a72d9": "User Access Administrator",
            "f58310d9-a9f6-439a-9e8d-f62e7b41a168": "Role Based Access Control Administrator"}
LIST_ROLES = ("az role assignment list --include-inherited --output table "
              "--query \"[].{Who:principalName, Kind:principalType, Role:roleDefinitionName, Where:scope}\"")


def _role(assignment):
    return POWERFUL.get(name_of(props(assignment).get("roleDefinitionId", "")).lower())


@check("access-owners", "Too many owners", SECURITY, SOON, "roles",
       why="An owner can do anything, including locking you out. Each extra one is another password that must never leak.",
       fix="List who has access, then give people who only need to look the Reader role instead.",
       about="access rights")
def _(account, prices, now):
    owners = {props(role).get("principalId") for role in account["roles"] if _role(role) == "Owner"}
    if len(owners) > 3:
        yield Finding(account["subscription"]["id"],
                      "%d people, groups or apps own the whole subscription. Microsoft advises 3 at most." % len(owners), LIST_ROLES)


@check("access-apps", "Apps that control the whole account", SECURITY, SOON, "roles",
       why="If the app or its key is stolen, the thief gets the whole subscription and not just that one app.",
       fix="Give the app a role on its own resource group, then remove the one on the subscription.",
       careful="Do it in that order, or the app loses access in between.", about="access rights")
def _(account, prices, now):
    for role in account["roles"]:
        if props(role).get("condition") and _role(role) not in ("Owner", "Contributor"):
            continue  # a condition limits which roles it may hand out, which is the careful way to do it
        if _role(role) and props(role).get("principalType") == "ServicePrincipal":
            yield Finding(account["subscription"]["id"], part=props(role).get("principalId", ""), command=LIST_ROLES,
                          problem="The app with ID %s is %s of the whole subscription." % (
                              props(role).get("principalId"), _role(role)))


# --- money -------------------------------------------------------------------

DELETE = "This can't be undone. Check that nobody needs it first."


@check("money-disks", "Disks that no machine uses", MONEY, SOON, "disks",
       why="Deleting a virtual machine often leaves its disk behind, and Azure keeps charging for it.",
       fix="Delete the disk.", careful="Everything on the disk is lost for good. Make sure you don't need its files.",
       about="disks")
def _(account, prices, now):
    for disk in account["disks"]:
        if props(disk).get("diskState") == "Unattached" and not disk.get("managedBy"):
            yield Finding(disk["id"], "A %s GB disk that is not connected to anything." % props(disk).get("diskSizeGB", "?"),
                          az("az disk delete", disk["id"]), monthly=prices.disk(disk))


@check("money-addresses", "Public addresses nobody uses", MONEY, SOON, "public_ips",
       why="Azure charges for a reserved public address whether or not something answers on it.",
       fix="Delete the address.", careful="You can't get the same address back later.", about="public IP addresses")
def _(account, prices, now):
    for address in account["public_ips"]:
        if not any(props(address).get(user) for user in ("ipConfiguration", "natGateway", "linkedPublicIPAddress")):
            yield Finding(address["id"], "The address is reserved, but nothing is connected to it.",
                          az("az network public-ip delete", address["id"]), monthly=prices.public_ip(address))


@check("money-stopped", "Machines that are off but still charged", MONEY, TODAY, "vms vm_status",
       why="Shutting a machine down from the inside turns it off, but Azure keeps it reserved for you at full price. "
           "It has to be stopped from Azure to stop the charge.",
       fix="Stop it from Azure. The machine and its disk stay, and you can start it again.", about="virtual machines")
def _(account, prices, now):
    status = {machine["id"].lower(): [state.get("code") for state in (props(machine).get("instanceView") or {}).get("statuses") or []]
              for machine in account["vm_status"]}
    for machine in account["vms"]:
        if "PowerState/stopped" in status.get(machine["id"].lower(), []):
            yield Finding(machine["id"], "It is shut down, but Azure still charges for it.",
                          az("az vm deallocate", machine["id"]), monthly=prices.vm(machine))


@check("money-app-plans", "Web hosting with no website on it", MONEY, SOON, "app_plans",
       why="A paid App Service plan costs the same with no apps as with ten.",
       fix="Delete the plan.", careful=DELETE, about="App Service plans")
def _(account, prices, now):
    for plan in account["app_plans"]:
        tier = (plan.get("sku") or {}).get("tier")
        if props(plan).get("numberOfSites") == 0 and tier not in ("Free", "Shared", "Dynamic", "FlexConsumption"):
            yield Finding(plan["id"], "A %s plan that hosts nothing." % tier,
                          az("az appservice plan delete", plan["id"]), monthly=prices.app_plan(plan))


@check("money-nat", "Network gateways nobody uses", MONEY, SOON, "nat_gateways",
       why="A NAT gateway is charged by the hour from the moment it exists.",
       fix="Delete the gateway.", careful=DELETE, about="NAT gateways")
def _(account, prices, now):
    for gateway in account["nat_gateways"]:
        if not props(gateway).get("subnets") and not props(gateway).get("sourceVirtualNetwork"):
            yield Finding(gateway["id"], "No network is connected to it.",
                          az("az network nat gateway delete", gateway["id"]), monthly=prices.nat_gateway(gateway))


@check("money-always-on", "Container apps that never sleep", MONEY, KNOW, "container_apps",
       why="With a minimum of one copy, the app keeps using up your free allowance, and then your money, even when nobody "
           "visits. Azure charges less while it is idle, but not nothing. With zero, it sleeps for free.",
       fix="Let it go down to zero copies.", careful="The first visitor after a quiet spell waits while the app wakes up.",
       about="container apps")
def _(account, prices, now):
    for app in account["container_apps"]:
        copies = ((props(app).get("template") or {}).get("scale") or {}).get("minReplicas") or 0
        if copies > 0:
            yield Finding(app["id"], "At least %d %s running day and night." % (copies, "copy is" if copies == 1 else "copies are"),
                          az("az containerapp update", app["id"], rest="--min-replicas 0"))


@check("money-snapshots", "Disk snapshots older than 90 days", MONEY, KNOW, "snapshots",
       why="Snapshots are charged every month for as long as they exist, and old ones are easy to forget.",
       fix="Delete the ones you no longer need.", careful=DELETE, about="disk snapshots")
def _(account, prices, now):
    for snapshot in account["snapshots"]:
        made = re.match(r"\d{4}-\d\d-\d\d", props(snapshot).get("timeCreated") or "")
        if made:
            age = (now.date() - datetime.strptime(made.group(), "%Y-%m-%d").date()).days
            if age > 90:
                yield Finding(snapshot["id"], "A %s GB snapshot made %d days ago." % (props(snapshot).get("diskSizeGB", "?"), age),
                              az("az snapshot delete", snapshot["id"]))


@check("money-budget", "No warning before the money runs out", MONEY, SOON, "account budgets",
       why="Without a budget, the first sign of a mistake is the bill.",
       fix="In the Azure portal, open Cost Management, then Budgets, and add one with an email alert at 80%.",
       about="subscriptions")
def _(account, prices, now):
    if stops_when_empty(account["subscription"]) or account["budgets"] or "budgets" in account["problems"]:
        return
    yield Finding(account["subscription"]["id"], "There is no budget and no spending limit.")

import copy
import re
import unittest
from datetime import datetime, timezone

from checker.azure import LISTS, read_account
from checker.checks import CHECKS, KNOW, SOON, TODAY, opening_rule, run_checks
from checker.demo import BASE, DemoAzure, demo_account, demo_prices, resource, role, rule
from checker.prices import Prices

NOW = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
OWNER = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"


def empty_account():
    account = {key: {} if isinstance(value, dict) and key != "subscription" else [] for key, value in demo_account().items()}
    account["subscription"] = demo_account()["subscription"]
    account["budgets"] = [{"name": "monthly"}]
    return account


def scan(raw, refuse=()):
    account = read_account(DemoAzure(raw, refuse))
    return {result.check.id: result for result in run_checks(account, Prices("EUR", demo_prices), NOW)}


def scan_one(name, properties=None, children=None, **extra):
    """Put a single resource in an empty account. Returns {check id: findings} for what was found."""
    raw = empty_account()
    item = resource("group", LISTS[name][0], "thing", properties, **extra)
    raw[name] = [item]
    for child, items in (children or {}).items():
        raw[child] = {item["id"]: items}
    return {key: result.findings for key, result in scan(raw).items() if result.findings}


class Sample(unittest.TestCase):
    def test_finds_exactly_the_mistakes_in_the_sample(self):
        found = {(key, finding.resource.split("/")[-1]) for key, result in scan(demo_account()).items()
                 for finding in result.findings}
        subscription = BASE.split("/")[-1]
        self.assertEqual(found, {
            ("storage-public-files", "shopuploads"), ("storage-http", "labfiles2025"), ("storage-old-tls", "labfiles2025"),
            ("storage-keys", "shopuploads"), ("storage-keys", "labfiles2025"), ("network-remote-control", "lab-firewall"),
            ("database-open", "shop-database"), ("container-secrets", "shop-api"), ("registry-admin", "shopimages"),
            ("vault-network", "shop-secrets"), ("vm-password", "lab-machine"), ("access-apps", subscription),
            ("money-disks", "forgotten-disk"), ("money-addresses", "lab-address-old"), ("money-stopped", "lab-machine"),
            ("money-app-plans", "lab-plan"), ("money-always-on", "shop-api"), ("money-snapshots", "before-upgrade"),
            ("money-budget", subscription)})

    def test_an_empty_account_has_no_problems(self):
        for key, result in scan(empty_account()).items():
            self.assertIn(result.state, ("none", "clear"), key)

    def test_every_check_is_complete(self):
        self.assertEqual(len({check.id for check in CHECKS}), len(CHECKS))
        account = read_account(DemoAzure())
        for check in CHECKS:
            for name in check.needs:
                self.assertIn(name, account, check.id)


class Blind(unittest.TestCase):
    """What Azure refuses to show must never look like good news."""

    def test_every_refused_list_is_reported(self):
        for name in set(sum((check.needs for check in CHECKS), [])) - {"databases", "account"}:
            results = scan(empty_account(), refuse=[name])
            if name in ("containers", "sql_firewall", "postgres_firewall", "mysql_firewall"):
                results = scan(demo_account() if name != "sql_firewall" and name != "mysql_firewall" else self.with_servers(), refuse=[name])
            for check in CHECKS:
                if name in check.needs:
                    self.assertTrue(results[check.id].trouble, "%s without %s" % (check.id, name))
                    self.assertNotIn(results[check.id].state, ("clear", "none"))

    def with_servers(self):
        raw = empty_account()
        raw["sql"] = [resource("g", LISTS["sql"][0], "s")]
        raw["mysql"] = [resource("g", LISTS["mysql"][0], "m")]
        return raw

    def test_spending_limit_replaces_a_budget(self):
        raw = empty_account()
        raw["budgets"] = []
        self.assertEqual(scan(raw)["money-budget"].state, "found")
        raw["subscription"]["subscriptionPolicies"]["spendingLimit"] = "On"
        self.assertEqual(scan(raw)["money-budget"].state, "clear")
        self.assertEqual(scan(raw, refuse=["budgets"])["money-budget"].state, "clear")
        raw["subscription"]["subscriptionPolicies"] = {"quotaId": "AzureForStudents_2018-01-01", "spendingLimit": "Off"}
        self.assertEqual(scan(raw)["money-budget"].state, "clear")

    def test_resources_without_containers_or_rules_are_not_asked(self):
        raw = empty_account()
        raw["storage"] = [resource("g", LISTS["storage"][0], "s", kind="FileStorage")]
        raw["postgres"] = [resource("g", LISTS["postgres"][0], "p", {"network": {"publicNetworkAccess": "Disabled"}})]
        self.assertEqual(read_account(DemoAzure(raw, ["containers", "postgres_firewall"]))["problems"], {})


class Storage(unittest.TestCase):
    public = {"containers": [{"name": "photos", "properties": {"publicAccess": "Blob"}}]}

    def test_public_container(self):
        found = scan_one("storage", {"allowBlobPublicAccess": True}, self.public)
        self.assertEqual(found["storage-public-files"][0].urgency, TODAY)
        self.assertIn("with a link", found["storage-public-files"][0].problem)
        self.assertNotIn("storage-public-possible", found)

    def test_unknown_account_setting_does_not_hide_a_public_container(self):
        self.assertIn("storage-public-files", scan_one("storage", {}, self.public))

    def test_settings_of_the_whole_account_win(self):
        for closed in ({"allowBlobPublicAccess": False}, {"publicNetworkAccess": "Disabled"},
                       {"networkAcls": {"defaultAction": "Deny"}}):
            found = scan_one("storage", dict({"allowBlobPublicAccess": True}, **closed), self.public)
            self.assertNotIn("storage-public-files", found, closed)
            self.assertEqual("storage-public-possible" in found, closed.get("allowBlobPublicAccess") is not False)


class Network(unittest.TestCase):
    def reaches(self, port, *rules):
        return opening_rule({"properties": {"securityRules": list(rules)}}, port) is not None

    def test_ways_to_say_the_whole_internet(self):
        for source in ("*", "0.0.0.0/0", "Internet", "internet", "::/0", "0.0.0.0/1"):
            self.assertTrue(self.reaches(22, rule("r", 100, "22", source)), source)
        for source in ("203.0.113.8", "10.0.0.0/8", "VirtualNetwork", "AzureLoadBalancer"):
            self.assertFalse(self.reaches(22, rule("r", 100, "22", source)), source)

    def test_ways_to_write_a_port(self):
        for port in ("22", "*", "20-30", "0-65535"):
            self.assertTrue(self.reaches(22, rule("r", 100, port)), port)
        for port in ("23", "2200-2300", "222"):
            self.assertFalse(self.reaches(22, rule("r", 100, port)), port)
        self.assertTrue(self.reaches(22, rule("r", 100, None, destinationPortRanges=["80", "20-25"])))
        self.assertTrue(self.reaches(22, rule("r", 100, "22", None, sourceAddressPrefixes=["10.0.0.1", "0.0.0.0/0"])))

    def test_the_first_matching_rule_decides(self):
        opened, closed = rule("open", 200, "22"), rule("close", 100, "*", access="Deny")
        self.assertFalse(self.reaches(22, opened, closed))
        self.assertTrue(self.reaches(22, rule("open", 50, "22"), closed))

    def test_a_narrow_block_does_not_count_as_closed(self):
        opened = rule("open", 200, "22")
        self.assertTrue(self.reaches(22, opened, rule("one", 100, "22", "203.0.113.8", access="Deny")))
        self.assertTrue(self.reaches(22, opened, rule("udp", 100, "*", access="Deny", protocol="Udp")))
        self.assertTrue(self.reaches(22, opened, rule("dest", 100, "*", access="Deny", destinationAddressPrefix="10.0.0.4")))

    def test_harmless_directions_and_protocols(self):
        self.assertFalse(self.reaches(22, rule("out", 100, "22", direction="Outbound")))
        self.assertFalse(self.reaches(22, rule("ping", 100, "*", protocol="Icmp")))

    def test_unused_firewall_is_less_urgent(self):
        rules = {"securityRules": [rule("r", 100, "3389")]}
        self.assertEqual(scan_one("nsgs", rules)["network-remote-control"][0].urgency, SOON)
        self.assertEqual(scan_one("nsgs", dict(rules, subnets=[{"id": "x"}]))["network-remote-control"][0].urgency, TODAY)

    def test_a_rule_for_every_port_is_reported_once(self):
        found = scan_one("nsgs", {"securityRules": [rule("all", 100, "*")]})
        self.assertEqual(list(found), ["network-remote-control"])
        self.assertIn("every port", found["network-remote-control"][0].problem)


class Databases(unittest.TestCase):
    def found(self, first, last, **properties):
        firewall = [{"name": "r", "properties": {"startIpAddress": first, "endIpAddress": last}}]
        return set(scan_one("sql", properties, {"sql_firewall": firewall}))

    def test_firewall_ranges(self):
        self.assertEqual(self.found("0.0.0.0", "255.255.255.255"), {"database-open"})
        self.assertEqual(self.found("1.0.0.0", "200.0.0.0"), {"database-open"})
        self.assertEqual(self.found("0.0.0.0", "0.0.0.0"), {"database-azure"})
        self.assertEqual(self.found("203.0.113.8", "203.0.113.8"), set())
        self.assertEqual(self.found("0.0.0.0", "255.255.255.255", publicNetworkAccess="Disabled"), set())


    def test_cosmos_keys(self):
        self.assertIn("cosmos-keys", scan_one("cosmos", {}))
        self.assertIn("cosmos-keys", scan_one("cosmos", {"disableLocalAuth": False}))
        self.assertEqual(scan_one("cosmos", {"disableLocalAuth": True}), {})


class Apps(unittest.TestCase):
    def secrets(self, *settings):
        found = scan_one("container_apps", {"template": {"containers": [{"name": "c", "env": list(settings)}]}})
        return found.get("container-secrets", [])

    def test_secret_names(self):
        for name in ("DB_PASSWORD", "password", "STRIPE_API_KEY", "Auth_Token", "AZURE_CLIENT_SECRET"):
            self.assertTrue(self.secrets({"name": name, "value": "x"}), name)
        for name in ("TOKEN_URL", "MONKEY", "COMPASS", "SECRET_NAME", "PORT"):
            self.assertFalse(self.secrets({"name": name, "value": "x"}), name)
        self.assertFalse(self.secrets({"name": "DB_PASSWORD", "secretRef": "db-password"}))
        self.assertFalse(self.secrets({"name": "DB_PASSWORD", "value": ""}))

    def test_passwords_inside_values(self):
        for value in ("postgres://shop:hunter2@db.example/shop", "redis://:hunter2@cache:6379",
                      "DefaultEndpointsProtocol=https;AccountName=a;AccountKey=abc==", "Server=db;User=a;Password=hunter2"):
            found = self.secrets({"name": "SETTING", "value": value})
            self.assertTrue(found, value)
            self.assertNotIn("hunter2", repr(found))
        for value in ("https://example.com/a:b@c", "https://example.com:8080/", "Password=;x=1"):
            self.assertFalse(self.secrets({"name": "SETTING", "value": value}), value)

    def test_http(self):
        self.assertIn("website-http", scan_one("websites", {"httpsOnly": False}))
        for external, insecure, bad in ((True, True, True), (True, False, False), (False, True, False)):
            found = scan_one("container_apps", {"configuration": {"ingress": {"external": external, "allowInsecure": insecure}}})
            self.assertEqual("container-http" in found, bad)

    def test_container_app_without_ingress_or_template(self):
        self.assertEqual(scan_one("container_apps", {"configuration": {"ingress": None}, "template": None}), {})


class Access(unittest.TestCase):
    def test_owners(self):
        raw = empty_account()
        raw["roles"] = [role(str(number), OWNER) for number in range(3)] + [role("0", OWNER)]
        self.assertEqual(scan(raw)["access-owners"].state, "clear")
        raw["roles"].append(role("4", OWNER))
        self.assertIn("4 people", scan(raw)["access-owners"].findings[0].problem)

    def test_apps_with_small_roles_are_fine(self):
        raw = empty_account()
        raw["roles"] = [role("app", "acdd72a7-3385-48ef-bd42-f606fba81ae7", "ServicePrincipal"), role("me", OWNER)]
        self.assertEqual(scan(raw)["access-apps"].state, "clear")


    def test_a_limited_right_to_hand_out_roles_is_fine(self):
        raw = empty_account()
        helper = role("app", "f58310d9-a9f6-439a-9e8d-f62e7b41a168", "ServicePrincipal")
        raw["roles"] = [helper]
        self.assertEqual(scan(raw)["access-apps"].state, "found")
        helper["properties"]["condition"] = "@Request[...]"
        self.assertEqual(scan(raw)["access-apps"].state, "clear")


class Money(unittest.TestCase):
    def test_gateways(self):
        self.assertIn("money-nat", scan_one("nat_gateways", {}))
        self.assertEqual(scan_one("nat_gateways", {"subnets": [{"id": "x"}]}), {})
        self.assertEqual(scan_one("nat_gateways", {"sourceVirtualNetwork": {"id": "x"}}), {})

    def test_disks_in_use_are_left_alone(self):
        for state in ("Attached", "Reserved", "ActiveSAS"):
            self.assertEqual(scan_one("disks", {"diskState": state, "diskSizeGB": 4}), {})

    def test_addresses_in_use_are_left_alone(self):
        for user in ("ipConfiguration", "natGateway"):
            self.assertEqual(scan_one("public_ips", {user: {"id": "x"}}), {})

    def test_free_plans_are_left_alone(self):
        for tier in ("Free", "Dynamic", "FlexConsumption"):
            self.assertEqual(scan_one("app_plans", {"numberOfSites": 0}, sku={"tier": tier}), {})

    def test_only_stopped_but_reserved_machines(self):
        for power, bad in (("stopped", True), ("deallocated", False), ("running", False)):
            raw = empty_account()
            machine = resource("g", LISTS["vms"][0], "vm")
            raw["vms"] = [machine]
            # Azure does not always write an id with the same capitals.
            raw["vm_status"] = [dict(machine, id=machine["id"].upper(), properties={
                "instanceView": {"statuses": [{"code": "PowerState/" + power}]}})]
            self.assertEqual(scan(raw)["money-stopped"].state == "found", bad, power)

    def test_snapshot_age(self):
        self.assertEqual(scan_one("snapshots", {"timeCreated": "2026-10-01T00:00:00Z"}), {})
        self.assertIn("money-snapshots", scan_one("snapshots", {"timeCreated": "2026-09-29T00:00:00Z"}))


class Commands(unittest.TestCase):
    def test_names_cannot_smuggle_in_a_command(self):
        nasty = "x; rm -rf ~ $(id) `id`"
        found = scan_one("nsgs", {"securityRules": [rule(nasty, 100, "22")]})
        self.assertIn("--name '%s'" % nasty, found["network-remote-control"][0].command)

    def test_no_check_changes_the_account_it_reads(self):
        account = read_account(DemoAzure())
        before = copy.deepcopy(account)
        run_checks(account, Prices("EUR", demo_prices), NOW)
        self.assertEqual(account, before)

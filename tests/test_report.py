import contextlib
import io
import json
import os
import re
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

import check
from checker.azure import Azure, AzureError, LISTS, read_account
from checker.checks import run_checks
from checker.demo import DemoAzure, demo_account, demo_prices, resource
from checker.prices import Prices
from checker.report import render
from tests.test_checks import empty_account

NOW = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
VOID = {"meta", "path", "circle", "rect"}


class Balanced(HTMLParser):
    """Fails on a tag that is never closed, or closed in the wrong order."""

    def __init__(self):
        super().__init__()
        self.open, self.ids, self.links = [], [], []

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        self.ids += [attributes["id"]] if "id" in attributes else []
        self.links += [attributes["href"]] if "href" in attributes else []
        if tag not in VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attributes):
        pass

    def handle_endtag(self, tag):
        assert self.open and self.open[-1] == tag, "%s closes %s" % (tag, self.open[-3:])
        self.open.pop()


def page(raw=None, refuse=(), **options):
    account = read_account(DemoAzure(raw, refuse))
    return render(account, run_checks(account, Prices("EUR", demo_prices), NOW), NOW, **options)


class Report(unittest.TestCase):
    def test_html_is_sound_and_links_lead_somewhere(self):
        for raw, refuse in ((None, ()), (empty_account(), ()), (None, ("storage", "roles", "postgres_firewall")), (empty_account(), ("nsgs",))):
            parser = Balanced()
            parser.feed(page(raw, refuse))
            self.assertEqual(parser.open, [])
            self.assertEqual(len(parser.ids), len(set(parser.ids)))
            for link in parser.links:
                self.assertIn(link[1:], parser.ids)

    def test_secrets_never_reach_the_page(self):
        self.assertNotIn("this-text-must-never-reach-the-report", page())

    def test_names_from_azure_stay_text(self):
        raw = demo_account()
        nasty = "<img src=x onerror=alert(1)>{{SCRIPT}}\"'"
        raw["storage"].append(resource(nasty, LISTS["storage"][0], nasty, {"supportsHttpsTrafficOnly": False}))
        raw["subscription"]["displayName"] = nasty
        self.assertNotIn("<img", page(raw))
        self.assertEqual(page(raw).count("<script>"), 1)

    def test_the_page_loads_nothing_from_the_internet(self):
        found = re.sub(r"base64,[\w+/=]+", "", page())
        self.assertNotRegex(found, r"(src|href)=\"?https?:|url\(['\"]?http|@import")
        self.assertIn("default-src 'none'", found)

    def test_the_headline_fits_the_result(self):
        self.assertIn("<h1>3 doors are open to strangers</h1>", page())
        self.assertIn('<body class="open">', page())
        self.assertIn("<h1>Every door is shut</h1>", page(empty_account()))
        self.assertIn('<body class="safe">', page(empty_account()))
        blind = page(empty_account(), ("nsgs",))
        self.assertIn('<body class="careful">', blind)
        self.assertIn("not everything could be checked", blind)
        self.assertIn("Couldn&#x27;t check", blind)

    def test_money_adds_up(self):
        self.assertIn("€32.84", page())


class Command(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_it(self, *arguments, azure=None):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as problems, \
                mock.patch.object(Azure, "from_cli", side_effect=azure if isinstance(azure, Exception) else None, return_value=azure), \
                mock.patch.object(Prices, "_download", lambda self, text: demo_prices(text)):
            code = check.main(["--folder", str(self.folder), *arguments])
        return code, out.getvalue() + problems.getvalue()

    def test_sample(self):
        code, out = self.run_it("--demo")
        self.assertEqual(code, 0)
        self.assertIn("Fix today (4)", out)
        self.assertIn("Sample report", (self.folder / "sample.html").read_text(encoding="utf-8"))
        self.assertFalse((self.folder / "history.json").exists())

    def test_says_what_it_looked_at(self):
        out = self.run_it(azure=DemoAzure())[1]
        self.assertIn("There are 20 things in “Sample account”, in 3 resource groups: old-lab, portfolio, webshop", out)
        self.assertIn("Container app (1)", out)
        self.assertIn("Virtual network (1)", out.split("Not checked")[1])

    def test_an_empty_subscription_is_not_just_good_news(self):
        raw = empty_account()
        raw["others"] = []
        self.assertIn("is empty. If that is wrong", self.run_it(azure=DemoAzure(raw))[1])

    def test_an_incomplete_list_is_admitted(self):
        self.assertIn("may be too low", self.run_it(azure=DemoAzure(refuse=["resources"]))[1])
        self.assertIn("Azure did not list everything", page(refuse=["resources"]))
        self.assertIn("Container app (1)", self.run_it(azure=DemoAzure(refuse=["container_apps"]))[1].split("Not checked")[1])

    def test_shows_what_got_fixed(self):
        self.run_it(azure=DemoAzure())
        raw = demo_account()
        raw["public_ips"] = []
        raw["websites"][0]["properties"]["httpsOnly"] = False
        _, out = self.run_it(azure=DemoAzure(raw))
        self.assertIn("1 fixed, 1 new", out)
        report = (self.folder / "report.html").read_text(encoding="utf-8")
        self.assertIn("1 problem fixed and 1 new problem", report)
        self.assertIn("lab-address-old", report)

    def test_not_seeing_a_problem_is_not_fixing_it(self):
        self.run_it(azure=DemoAzure())
        self.assertIn("0 fixed, 0 new", self.run_it(azure=DemoAzure(refuse=["nsgs"]))[1])
        # Once it can be seen again, it is still an old problem and not a new one.
        self.assertIn("0 fixed, 0 new", self.run_it(azure=DemoAzure())[1])

    def test_a_damaged_history_is_ignored(self):
        for text in ("", "[]", "{", "null", '{"when": 1}'):
            (self.folder / "history.json").write_text(text, encoding="utf-8")
            self.assertEqual(self.run_it(azure=DemoAzure())[0], 0, text)

    def test_only_the_owner_can_read_the_files(self):
        self.run_it(azure=DemoAzure())
        for name in ("report.html", "history.json"):
            self.assertEqual(stat.S_IMODE(os.stat(self.folder / name).st_mode), 0o600)
        self.assertNotIn("must-never", (self.folder / "history.json").read_text(encoding="utf-8"))
        json.loads((self.folder / "history.json").read_text(encoding="utf-8"))

    def test_exit_codes(self):
        self.assertEqual(self.run_it("--fail-on", "today", azure=DemoAzure())[0], 1)
        self.assertEqual(self.run_it("--fail-on", "know", azure=DemoAzure(empty_account()))[0], 0)
        code, out = self.run_it(azure=AzureError("SignedOut", "Run az login"))
        self.assertEqual(code, 2)
        self.assertIn("Run az login", out)

    def test_names_cannot_control_the_terminal(self):
        raw = demo_account()
        raw["websites"] = [resource("g", LISTS["websites"][0], "evil\x1b[2Jname")]
        self.assertNotIn("\x1b", self.run_it(azure=DemoAzure(raw))[1])

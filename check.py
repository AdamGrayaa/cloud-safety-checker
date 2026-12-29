#!/usr/bin/env python3
"""Checks an Azure account for security mistakes and wasted money. It only looks.

    python3 check.py           check the account you are signed in to
    python3 check.py --demo    make a sample report, without an Azure account
"""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from checker.azure import Azure, AzureError, read_account
from checker.checks import URGENCY, group_of, name_of, run_checks
from checker.demo import DemoAzure, demo_prices
from checker.prices import Prices
from checker.report import SIGNS, inventory, kind_name, many, render


def main(arguments=None):
    options = _options(arguments)
    try:
        azure = DemoAzure() if options.demo else Azure.from_cli(options.subscription)
        print("Looking around. This changes nothing.")
        account = read_account(azure)
    except AzureError as error:
        print("Stopped: %s" % error, file=sys.stderr)
        return 2

    prices = Prices("EUR" if options.demo else options.currency, demo_prices if options.demo else None)
    now = datetime.now(timezone.utc)
    results = run_checks(account, prices, now)

    folder = Path(options.folder)
    folder.mkdir(parents=True, exist_ok=True)
    history = folder / ("sample-history.json" if options.demo else "history.json")
    changes = None if options.demo else compare(_read(history), account, results)
    report = folder / ("sample.html" if options.demo else "report.html")
    _write(report, render(account, results, now.astimezone(), prices.currency, changes, options.demo, prices.failed))
    if not options.demo:
        _write(history, json.dumps(remember(_read(history), account, results, now), indent=1))

    _say_seen(account)
    _say(results, changes, report)
    limit = URGENCY.index(options.fail_on) if options.fail_on else -1
    return 1 if any(URGENCY.index(finding.urgency) <= limit for result in results for finding in result.findings) else 0


def _options(arguments):
    parser = argparse.ArgumentParser(description="Checks an Azure account for security mistakes and wasted money. It only looks.")
    parser.add_argument("--demo", action="store_true", help="make a sample report from a made-up account")
    parser.add_argument("--subscription", help="name or ID of the subscription, if you have more than one")
    parser.add_argument("--currency", default="EUR", type=str.upper, help="currency for prices (default: EUR)")
    parser.add_argument("--folder", default="reports", help="where to put the report (default: reports)")
    parser.add_argument("--fail-on", choices=URGENCY, help="end with exit code 1 if something this urgent, or more, is found")
    options = parser.parse_args(arguments)
    if not (len(options.currency) == 3 and options.currency.isalpha()):
        parser.error("--currency needs three letters, such as EUR")
    return options


# --- what changed since last time ---------------------------------------------

def _facts(results):
    return {finding.id: {"title": finding.check.title, "where": name_of(finding.resource), "check": finding.check.id}
            for result in results for finding in result.findings}


def remember(before, account, results, now):
    """What to keep for next time. A problem that couldn't be checked again is kept, not forgotten."""
    blind = {result.check.id for result in results if result.trouble}
    kept = {}
    if before and before["subscription"] == account["subscription"]["id"]:
        kept = {key: fact for key, fact in before["problems"].items() if fact["check"] in blind}
    return {"subscription": account["subscription"]["id"], "when": now.isoformat(), "problems": dict(kept, **_facts(results))}


def compare(before, account, results):
    if not before or before["subscription"] != account["subscription"]["id"]:
        return None
    now = _facts(results)
    blind = {result.check.id for result in results if result.trouble}  # not seeing it is not the same as fixed
    when = datetime.fromisoformat(before["when"]).astimezone()
    return {
        "since": "%d %s" % (when.day, when.strftime("%B, %H:%M")),
        "fixed": [(fact["title"], fact["where"]) for key, fact in before["problems"].items()
                  if key not in now and fact["check"] not in blind],
        "new": [key for key in now if key not in before["problems"]]}


def _read(path):
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return found if {"subscription", "when", "problems"} <= set(found) else None
    except (OSError, ValueError, TypeError):
        return None


def _write(path, content):
    """Only the person who ran the check may read the file, because it lists what is weak."""
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(content)


# --- the short version for the terminal ---------------------------------------

def _say_seen(account):
    """Print what was there, because "nothing found" means little without it."""
    things = inventory(account)
    name = _plain(account["subscription"].get("displayName") or account["subscription"]["id"])
    if "resources" in account["problems"]:
        print("\nAzure did not list everything, so the count below may be too low: %s" % _plain(account["problems"]["resources"]))
    if not things:
        print("\n“%s” is empty. If that is wrong, choose another subscription with --subscription." % name)
        return
    groups = sorted({group_of(resource).lower() for resource, _, _ in things})
    print("\nThere are %s in “%s”, in %s: %s" % (
        many(len(things), "thing"), name, many(len(groups), "resource group"), _plain(", ".join(groups))))
    for looked_at, title in ((True, "Checked"), (False, "Not checked, because there is no check for it or Azure would not show it")):
        kinds = Counter(kind_name(kind) for _, kind, seen in things if seen == looked_at)
        if kinds:
            print("  %s: %s" % (title, _plain(", ".join("%s (%d)" % (kind, count) for kind, count in sorted(kinds.items())))))


def _say(results, changes, report):
    found = [finding for result in results for finding in result.findings]
    for urgency in URGENCY:
        here = [finding for finding in found if finding.urgency == urgency]
        if here:
            print("\n%s (%d)" % (SIGNS[urgency], len(here)))
            for finding in here:
                group = group_of(finding.resource)
                print("  %s: %s" % (_plain(name_of(finding.resource)) if group else "The whole account", _plain(finding.problem)))
    if not found:
        print("\nNothing to fix was found.")
    unseen = [result for result in results if result.trouble]
    if unseen:
        print("\nCouldn't fully check:")
        for result in unseen:
            print("  %s. %s" % (result.check.title, _plain(result.trouble)))
    if changes:
        print("\nSince last time: %d fixed, %d new." % (len(changes["fixed"]), len(changes["new"])))
    print("\n%s run. The full report, with how to fix each one, is in %s" % (many(len(results), "check"), report))
    if os.environ.get("ACC_CLOUD"):  # set inside Azure Cloud Shell
        print("To open it, type:  download %s" % report)


def _plain(value):
    """Names come from Azure. Keep them from sending control codes to the terminal."""
    return "".join(letter if letter.isprintable() else "?" for letter in value)


if __name__ == "__main__":
    sys.exit(main())

"""Turns the results into one HTML file that opens anywhere, also without internet.

The page is drawn as a building: each resource group is a room, and whatever strangers
can reach from the internet is an open door.
"""
import base64
import html
from pathlib import Path

from .azure import LISTS
from .checks import CHECKS, KNOW, MONEY, SECURITY, SOON, TODAY, URGENCY, group_of, name_of

STATIC = Path(__file__).parent / "static"
SIGNS = {TODAY: "Fix today", SOON: "Fix soon", KNOW: "Good to know"}
CALM_LIMIT = 8  # how many resources without problems to draw in a room before "and 12 more"

KIND_NAMES = {
    "microsoft.storage/storageaccounts": "Storage account",
    "microsoft.network/networksecuritygroups": "Network firewall",
    "microsoft.network/publicipaddresses": "Public address",
    "microsoft.network/natgateways": "NAT gateway",
    "microsoft.network/virtualnetworks": "Virtual network",
    "microsoft.network/networkinterfaces": "Network card",
    "microsoft.compute/virtualmachines": "Virtual machine",
    "microsoft.compute/disks": "Disk",
    "microsoft.compute/snapshots": "Disk snapshot",
    "microsoft.sql/servers": "SQL server",
    "microsoft.dbforpostgresql/flexibleservers": "PostgreSQL server",
    "microsoft.dbformysql/flexibleservers": "MySQL server",
    "microsoft.documentdb/databaseaccounts": "Cosmos database",
    "microsoft.keyvault/vaults": "Key vault",
    "microsoft.containerregistry/registries": "Container registry",
    "microsoft.web/sites": "Web app",
    "microsoft.web/serverfarms": "App Service plan",
    "microsoft.app/containerapps": "Container app",
    "microsoft.app/managedenvironments": "Container Apps home",
    "microsoft.managedidentity/userassignedidentities": "App identity",
    "microsoft.operationalinsights/workspaces": "Log storage",
    "microsoft.insights/components": "App monitoring",
    "microsoft.eventgrid/systemtopics": "Event topic",
}

# The picture on each sign, drawn on a 24 by 24 grid.
PICTURES = {
    "file": '<path d="M6 3h8l4 4v14H6z"/><path class="cut" d="M9 11h6M9 14.5h6M9 18h4"/>',
    "wall": '<path d="M3 5h18v14H3z"/><path class="cut" d="M3 9.7h18M3 14.3h18M9 5v4.7M15 5v4.7M6 9.7v4.6M12 9.7v4.6M18 9.7v4.6M9 14.3V19M15 14.3V19"/>',
    "database": '<path d="M5 6c0-4 14-4 14 0v12c0 4-14 4-14 0z"/><path class="cut" d="M5 7.5c0 3.4 14 3.4 14 0M5 13c0 3.4 14 3.4 14 0"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path class="cut" d="M3 12h18M12 3c-5 5-5 13 0 18M12 3c5 5 5 13 0 18"/>',
    "key": '<path fill-rule="evenodd" d="M8 7a5 5 0 1 1-.01 0zm0 3.2a1.8 1.8 0 1 0 .01 0zM12 10.6h10v3.4h-1.6v3H17v-3h-5z"/>',
    "person": '<circle cx="12" cy="6.5" r="3.8"/><path d="M4.5 21c0-6 3-9 7.5-9s7.5 3 7.5 9z"/>',
    "machine": '<path d="M2.5 4h19v12.500h-19zM9 16.500h6l1 3.500H8z"/><path class="cut" d="M6 7.5l3 2.700L6 13M11 13h5"/>',
    "coin": '<circle cx="12" cy="12" r="9.2"/><path class="cut" d="M16 8.200c-3.7-3-7.5-.600-7.5 3.800s3.8 6.8 7.5 3.800M6.8 10.700h6M6.8 13.300h6"/>',
    "check": '<path d="M9.7 19.500L3 12.800l2.9-2.9 3.8 3.800L18.1 5.3 21 8.200z"/>',
}
PICTURE_OF = {"storage": "file", "network": "wall", "database": "database", "cosmos": "database", "website": "globe", "container": "globe",
              "registry": "key", "vault": "key", "vm": "machine", "access": "person", "money": "coin"}


def kind_name(kind):
    return KIND_NAMES.get(kind.lower(), kind.split("/")[-1])


def inventory(account):
    """Everything in the account once, as (id, kind, whether the checks could look at it)."""
    # A kind counts as looked at only if Azure showed us everything the checks need.
    seen = {kind.lower() for name, (kind, _) in LISTS.items() if name not in account["problems"]}
    known = {}
    for item in account["resources"] + [item for name in LISTS for item in account[name]]:
        kind = item.get("type") or ""
        if group_of(item["id"]):
            known.setdefault(item["id"].lower(), (item["id"], kind, kind.lower() in seen))
    return list(known.values())


def text(value):
    return html.escape(str(value), quote=True)


def many(number, one, more=None):
    return "%d %s" % (number, one if number == 1 else more or one + "s")


def sign(look, picture="check"):
    """A safety sign. The shape carries the meaning too, so it works without seeing colour."""
    shape = {
        TODAY: '<circle class="ring" cx="32" cy="32" r="27.5"/>',
        SOON: '<path class="triangle" d="M32 6L60 56H4z"/>',
        KNOW: '<circle class="disc" cx="32" cy="32" r="31"/>',
        "clear": '<rect class="square" x="2" y="2" width="60" height="60" rx="6"/>',
        "unknown": '<rect class="empty" x="4" y="4" width="56" height="56" rx="6"/>',
    }[look]
    place = {SOON: "translate(20.5 27) scale(.96)", TODAY: "translate(17 17) scale(1.25)"}.get(look, "translate(14 14) scale(1.5)")
    drawing = "" if look == "unknown" else '<g class="picture" transform="%s">%s</g>' % (place, PICTURES[picture])
    slash = '<path class="slash" d="M13 13l38 38"/>' if look == TODAY else ""
    return '<svg class="sign %s" viewBox="0 0 64 64" aria-hidden="true">%s%s%s</svg>' % (look, shape, drawing, slash)


def picture_of(check):
    return PICTURE_OF[check.id.split("-")[0]]


class Money:
    MARKS = {"EUR": "€", "USD": "$", "GBP": "£"}

    def __init__(self, currency):
        self.mark = self.MARKS.get(currency, currency + " ")

    def __call__(self, amount):
        return "%s%s" % (self.mark, format(amount, ",.2f"))


def render(account, results, when, currency="EUR", changes=None, demo=False, prices_failed=False):
    money = Money(currency)
    found = [finding for result in results for finding in result.findings]
    page = (STATIC / "report.html").read_text(encoding="utf-8")
    parts = {
        "STYLE": (STATIC / "report.css").read_text(encoding="utf-8").replace(
            "FONT", base64.b64encode((STATIC / "overpass.woff2").read_bytes()).decode()),
        "SCRIPT": (STATIC / "report.js").read_text(encoding="utf-8"),
        "STATE": _state(found, results),
        "TITLE": text(_headline(found, results)),
        "INTRO": text(_intro(found, results)),
        "ACCOUNT": text(account["subscription"].get("displayName") or "Azure account"),
        "WHEN": "%d %s" % (when.day, when.strftime("%B %Y, %H:%M")),
        "DEMO": '<p class="demo">Sample report of a made-up account</p>' if demo else "",
        "PLAN": _plan(account, results),
        "CHANGES": _changes(changes),
        "FILTERS": _filters(results),
        "BOARDS": "".join(_board(urgency, results, account, money) for urgency in URGENCY) or _nothing(results),
        "CHECKED": _checked(results),
        "MONEY": _money(found, money, prices_failed),
        "COUNT": str(len(CHECKS)),
    }
    # One pass over the template, so text that comes from Azure is never searched for more placeholders.
    pieces = page.split("{{")
    return pieces[0] + "".join(parts[piece.split("}}", 1)[0]] + piece.split("}}", 1)[1] for piece in pieces[1:])


# --- the top -----------------------------------------------------------------

def _doors(found):
    return [finding for finding in found if finding.urgency == TODAY and finding.check.kind == SECURITY]


def _unknown(results):
    return [result for result in results if result.trouble]


def _state(found, results):
    if _doors(found):
        return "open"
    return "careful" if found or _unknown(results) else "safe"


def _headline(found, results):
    doors = len(_doors(found))
    if doors:
        return "%s open to strangers" % ("One door is" if doors == 1 else "%d doors are" % doors)
    if found:
        return "No open doors%s, %s to fix" % (" found" if _unknown(results) else "", many(len(found), "thing"))
    return "No open doors found, but not everything could be checked" if _unknown(results) else "Every door is shut"


def _intro(found, results):
    doors, said = len(_doors(found)), []
    if doors:
        said.append("This part lets in anyone on the internet. Close it first." if doors == 1
                    else "These parts let in anyone on the internet. Close them first.")
        if len(found) > doors:
            said.append("%s can be made safer or cheaper." % many(len(found) - doors, "other thing"))
    elif found:
        said.append("Nothing was found that strangers can walk into, but the account can be safer or cheaper.")
    elif not _unknown(results):
        said.append("None of the checks found a security mistake or wasted money.")
    if _unknown(results):
        said.append("Azure did not show everything. The list at the end says what is missing.")
    return " ".join(said)


def _changes(changes):
    if not changes:
        return ""
    fixed, new = changes["fixed"], changes["new"]
    if not fixed and not new:
        said = "Nothing changed"
    else:
        said = " and ".join(([many(len(fixed), "problem") + " fixed"] if fixed else [])
                            + ([many(len(new), "new problem")] if new else []))
    listed = "".join("<li>%s, on %s</li>" % (text(title), text(where)) for title, where in fixed)
    return '<div class="changes"><p><strong>%s</strong> since the check on %s.</p>%s</div>' % (
        said, text(changes["since"]), "<ul>%s</ul>" % listed if listed else "")


# --- the floor plan ----------------------------------------------------------

DOOR = ('<svg class="door" viewBox="0 0 60 60" aria-hidden="true"><path class="gap" d="M4 0h48v9H4z"/>'
        '<path class="swing" d="M52 5A48 48 0 0 1 4 53"/><path class="leaf" d="M4 4v49"/></svg>')
SHUT = '<svg class="door shut" viewBox="0 0 60 60" aria-hidden="true"><path class="gap" d="M4 0h48v9H4z"/><path class="leaf" d="M4 4.500h48"/></svg>'


def _plan(account, results):
    by_resource = {}
    for result in results:
        for finding in result.findings:
            by_resource.setdefault(finding.resource.lower(), []).append(finding)

    rooms = {}
    for resource, kind, looked_at in inventory(account):
        rooms.setdefault(group_of(resource).lower(), []).append(
            (resource, kind, by_resource.get(resource.lower(), []), looked_at))

    whole = by_resource.get(account["subscription"]["id"].lower(), [])
    drawn = [_room("The whole account", [(account["subscription"]["id"], "", whole, True)])] if whole else []
    order = sorted(rooms.values(), key=lambda room: (-sum(len(_doors(item[2])) for item in room),
                                                     -sum(len(item[2]) for item in room), room[0][0].lower()))
    drawn = [_room(group_of(room[0][0]), room) for room in order] + drawn
    if not drawn:
        return '<p class="nothing">This account has nothing in it yet.</p>'
    missing = "<p>Azure did not list everything in this account, so rooms or things may be missing.</p>"
    return '<div class="plan">%s</div>%s' % ("".join(drawn), missing if "resources" in account["problems"] else "")


def _room(name, items):
    def look(item):
        _, _, findings, looked_at = item
        if findings:
            return min((finding.urgency for finding in findings), key=URGENCY.index)
        return "clear" if looked_at else "unknown"

    order = URGENCY + ["clear", "unknown"]
    items = sorted(items, key=lambda item: (order.index(look(item)), name_of(item[0]).lower()))
    calm = [item for item in items if not item[2]]
    hidden = len(calm) - CALM_LIMIT if len(calm) > CALM_LIMIT + 1 else 0
    tiles = []
    for item in items[:len(items) - hidden]:
        resource, kind, findings, _ = item
        state = look(item)
        kind = kind_name(kind)
        words = {"clear": "nothing found", "unknown": "not checked"}.get(state) or many(len(findings), "problem")
        label = '%s<span><b>%s</b><i>%s</i></span>' % (
            sign(state, picture_of(_worst(findings).check) if findings else "check"),
            text(name_of(resource) if kind else "Access and budget"),
            text((kind + ", " if kind else "") + words.replace(" ", "\u00a0")))  # keeps "3 problems" on one line
        tiles.append('<li><a href="#%s">%s</a></li>' % (_worst(findings).check.id, label) if findings
                     else "<li>%s</li>" % label)
    if hidden:
        tiles.append('<li class="more">and %d more without problems</li>' % hidden)
    doors = sum(len(_doors(item[2])) for item in items)
    note = '<p class="room-doors">%s</p>' % many(doors, "open door") if doors else ""
    return '<section class="room" style="--size:%d"><h3>%s</h3>%s<ul>%s</ul><div class="doors">%s</div></section>' % (
        min(len(tiles), 9), text(name), note, "".join(tiles), DOOR * min(doors, 4) or SHUT)


def _worst(findings):
    return min(findings, key=lambda finding: URGENCY.index(finding.urgency))


# --- the boards with what to do ----------------------------------------------

def _filters(results):
    counts = {kind: sum(len(result.findings) for result in results if result.check.kind == kind) for kind in (SECURITY, MONEY)}
    if not all(counts.values()):
        return ""
    buttons = [("all", "All", sum(counts.values())), (SECURITY, "Security", counts[SECURITY]), (MONEY, "Money", counts[MONEY])]
    return '<div class="filters" role="group" aria-label="Show">%s</div>' % "".join(
        '<button type="button" data-show="%s" aria-pressed="%s">%s <span>%d</span></button>' % (
            key, "true" if key == "all" else "false", name, count) for key, name, count in buttons)


def _rows(results, kind=None, urgency=None):
    """One row for each check and urgency. The same check can be urgent on one resource and not on another."""
    for result in results:
        for level in URGENCY:
            findings = [finding for finding in result.findings if finding.urgency == level]
            if findings and kind in (None, result.check.kind) and urgency in (None, level):
                yield result.check, findings


def _board(urgency, results, account, money):
    rows = list(_rows(results, urgency=urgency))
    if not rows:
        return ""
    used = set()
    for earlier in URGENCY[:URGENCY.index(urgency)]:
        used |= {check.id for check, _ in _rows(results, urgency=earlier)}
    return '<section class="board %s"><h2>%s <span>%s</span></h2>%s</section>' % (
        urgency, SIGNS[urgency], many(sum(len(findings) for _, findings in rows), "problem"),
        "".join(_row(check, findings, urgency, account, money, check.id not in used) for check, findings in rows))


def _row(check, findings, urgency, account, money, first):
    whole = account["subscription"]["id"]
    names = list(dict.fromkeys("the whole account" if finding.resource == whole else name_of(finding.resource) for finding in findings))
    where = ", ".join(names[:3]) + (" and %d more" % (len(names) - 3) if len(names) > 3 else "")
    cost = sum(finding.monthly or 0 for finding in findings)
    return """
<details class="row" data-kind="{kind}"{id}>
<summary>{sign}<span class="what"><strong>{title}</strong><span class="where">{where}</span></span>{cost}<svg class="arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 9l7 7 7-7"/></svg></summary>
<div class="help"><div class="advice"><h3>Why it matters</h3><p>{why}</p><h3>How to fix it</h3><p>{fix}</p>{careful}</div>
<ul class="places">{places}</ul></div>
</details>""".format(
        kind=check.kind, id=' id="%s"' % check.id if first else "", sign=sign(urgency, picture_of(check)),
        title=text(check.title), where=text(where), why=text(check.why), fix=text(check.fix),
        cost='<span class="cost"><b>%s</b> a month</span>' % money(cost) if cost else "",
        careful='<p class="careful"><strong>Before you do:</strong> %s</p>' % text(check.careful) if check.careful else "",
        places="".join(_place(finding, whole, money) for finding in findings))


def _place(finding, whole, money):
    name = "The whole account" if finding.resource == whole else name_of(finding.resource)
    group = group_of(finding.resource)
    command = ""
    if finding.command:
        command = ('<div class="command"><pre tabindex="0" aria-label="Command"><code>%s</code></pre>'
                   '<button type="button" class="copy">Copy command</button></div>') % _words(finding.command)
    return '<li><p class="place"><b>%s</b>%s%s</p><p>%s</p>%s</li>' % (
        text(name), '<span>in %s</span>' % text(group) if group else "",
        "<span>%s a month</span>" % money(finding.monthly) if finding.monthly else "", text(finding.problem), command)


def _words(command):
    """Each word gets its own box, so a narrow screen breaks the line between words and not inside --a-long-option."""
    return "\n".join(" ".join("<span>%s</span>" % text(word) for word in line.split(" ")) for line in command.split("\n"))


def _nothing(results):
    return '<div class="all-clear">%s<p>%s</p></div>' % (sign("clear"), (
        "There is nothing to fix. Check again after you add something new to the account."
        if not _unknown(results) else "Nothing to fix was found in the parts that could be checked."))


# --- the end -----------------------------------------------------------------

def _money(found, money, prices_failed):
    paid = [finding for finding in found if finding.check.kind == MONEY and finding.monthly]
    if prices_failed:
        return "<p>Some prices are missing, because Microsoft's price list did not answer.</p>"
    if not paid:
        return ""
    return ('<div class="saving"><p><b>%s</b> a month is going to things nobody uses.</p><p class="small">%s</p></div>' % (
        money(sum(finding.monthly for finding in paid)),
        "Worked out from Microsoft's public price list, before any discount or free allowance."))


def _checked(results):
    rows = []
    for result in results:
        if result.findings:
            look = min((finding.urgency for finding in result.findings), key=URGENCY.index)
            said = many(len(result.findings), "problem")
            if result.trouble:
                said += ". Part of it couldn't be checked: " + result.trouble
        else:
            look, said = {"unknown": ("unknown", "Couldn't check: " + result.trouble),
                          "clear": ("clear", "Nothing found"),
                          "none": ("none", "You have no %s" % result.check.about)}[result.state]
        mark = sign(look, picture_of(result.check) if result.findings else "check") if look != "none" else '<span class="sign"></span>'
        title = text(result.check.title)
        if result.findings:
            title = '<a href="#%s">%s</a>' % (result.check.id, title)
        rows.append('<li class="%s">%s<span>%s</span><span class="said">%s</span></li>' % (look, mark, title, text(said)))
    return "<ul>%s</ul>" % "".join(rows)

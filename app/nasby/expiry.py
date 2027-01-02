"""Expiry and warranty reminders: passports, licenses, vehicle registrations, insurance policies,
warranties, leases, memberships. Each kind gets its own warning time (a passport needs months:
many countries want 6 months left on it; a bill needs days), and an alert at that point and again
a week before.

The AI already reads an "expires" date off documents. For documents it read before that existed,
or without the AI, a pattern pass looks for "Expires 03/14/2029", "EXP 03/2029", "Valid thru…",
"Warranty until…" in the text. Add-ons add their own dates (warranties, lease ends) to the same list."""
import calendar
import hashlib
import re
from collections import Counter
from datetime import date

from . import config

# (key, label, words, warn this many days ahead)
KINDS = [
    ("passport", "Passport expires", r"passport", 180),
    ("license", "License expires", r"driver'?s? licen[cs]e|\bdl\b|state id|identification card|real id|concealed carry|permit", 60),
    ("vehicle", "Registration or inspection due", r"registration|inspection|tag renewal|title|dmv|vehicle", 30),
    ("insurance", "Policy renews", r"insurance|policy|declarations?|premium|coverage", 30),
    ("warranty", "Warranty ends", r"warrant|guarantee|protection plan|applecare", 30),
    ("lease", "Lease ends", r"\blease\b|rental agreement", 60),
    ("membership", "Renews", r"membership|subscription|renewal|annual plan|domain", 14),
    ("card", "Card expires", r"credit card|debit card|card ending", 30),
    ("bill", "Due", r"bill|invoice|statement|payment due|amount due", None),
]
_RX = [(k, lbl, re.compile(p, re.I), lead) for k, lbl, p, lead in KINDS]


def kind_of(r):
    hay = " ".join(str(r.get(k) or "") for k in ("doc_type", "title", "name", "correspondent", "category"))
    for k, lbl, rx, lead in _RX:
        if rx.search(hay):
            return k, lbl, lead if lead is not None else config.NOTIFY_DUE_DAYS
    return "other", "Due", config.NOTIFY_DUE_DAYS


# ---------------------------------------------------------------- finding dates in text
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
CUE = r"(?:expir(?:es|ation|y)(?:\s+date)?|exp\.?(?:\s+date)?|valid\s+(?:until|thru|through|to)|good\s+(?:thru|through)|" \
      r"warranty\s+(?:ends|expires|until|through|period ends)|coverage\s+(?:ends|through)|renew(?:al)?\s+(?:date|by|on)|policy\s+period\s+(?:ends|to))"
DATE = r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{4})"
FIND = re.compile(CUE + r"[\s:\-–]*(?:on\s+|date[:\s]*)?" + DATE, re.I)


def parse_date(s):
    s = s.strip().rstrip(".,")
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return date.fromisoformat(s)
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", s)
        if m:
            mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y += 2000 if y < 100 else 0
            return date(y, mo, d)
        m = re.fullmatch(r"(\d{1,2})[/-](\d{4})", s)              # MM/YYYY: the end of that month
        if m:
            mo, y = int(m.group(1)), int(m.group(2))
            return date(y, mo, calendar.monthrange(y, mo)[1])
        m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", s)
        if m and m.group(1).lower() in MONTHS:
            return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
        m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4})", s)
        if m and m.group(2).lower() in MONTHS:
            return date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
        m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{4})", s)
        if m and m.group(1).lower() in MONTHS:
            y, mo = int(m.group(2)), MONTHS[m.group(1).lower()]
            return date(y, mo, calendar.monthrange(y, mo)[1])
    except ValueError:
        return None
    return None


def find_expiry(text, doc_date=None):
    """The latest expiry-like date the text states (after the document's own date), or None."""
    best = None
    for m in FIND.finditer(text or ""):
        d = parse_date(m.group(1))
        if not d or not 1990 <= d.year <= 2100:
            continue
        if doc_date and d <= doc_date:
            continue
        if best is None or d > best:
            best = d
    return best


def _look_again(conn, limit: int) -> int:
    """Once, a few hundred at each turn: the documents without a date that were looked at before. A date found here used to go
    when the document was read after that, by the AI or the rules, with no date named, and wasn't looked for again. (Since
    then the reading asks for another look.) Not in a file whose details were changed by hand: there the date may have been
    taken away. Their words are read where they are, and only a document that gets its date back is written: marking all of
    them to be looked at again, in one statement, kept the database at it for minutes where there are many, and whatever
    else changes a file waiting that long. Returns how many got their date back."""
    from . import db
    upto = int(db.get_state(conn, "expiry_after_reading") or 2 ** 62)      # the number below which they're still to be looked at: 1 when it's done
    if upto <= 1:
        return 0
    rows = conn.execute("""SELECT id, doc_date, left(text_content, 30000) AS text FROM items
                           WHERE id < %s AND expiry_checked AND expires IS NULL AND NOT locked AND text_content IS NOT NULL
                           ORDER BY id DESC LIMIT %s""", (upto, limit)).fetchall()
    found = [(r["id"], d) for r in rows if (d := find_expiry(r["text"], r["doc_date"]))]
    if found:                            # (asked again what it is by now: it may have been read or edited this moment)
        conn.execute("""UPDATE items i SET expires = f.d FROM unnest(%s::bigint[], %s::date[]) AS f(id, d)
                        WHERE i.id = f.id AND i.expires IS NULL AND i.expiry_checked AND NOT i.locked""",
                     ([x for x, _ in found], [d for _, d in found]))
    db.set_state(conn, "expiry_after_reading", str(rows[-1]["id"] if len(rows) == limit else 1))
    return len(found)


def backfill(conn, limit=300):
    """Look for expiry dates in text the AI didn't date. Worker calls this; returns how many found."""
    again = _look_again(conn, limit)
    rows = conn.execute("""SELECT id, doc_date, left(text_content, 30000) AS text FROM items
                           WHERE expires IS NULL AND NOT expiry_checked AND text_content IS NOT NULL
                           ORDER BY id DESC LIMIT %s""", (limit,)).fetchall()
    found = [(r["id"], d) for r in rows if (d := find_expiry(r["text"], r["doc_date"]))]
    if rows:                             # one write for the batch, not one per document
        conn.execute("""UPDATE items i SET expiry_checked = true, expires = coalesce(i.expires, f.d)
                        FROM unnest(%s::bigint[]) AS a(id) LEFT JOIN unnest(%s::bigint[], %s::date[]) AS f(id, d) USING (id) WHERE i.id = a.id""",
                     ([r["id"] for r in rows], [x for x, _ in found], [d for _, d in found]))
    return len(found) + again


# ---------------------------------------------------------------- one list for Coming up and alerts
def upcoming(conn, days=120, past=60):
    """Dated things from documents and from add-ons (warranties, leases), soonest first."""
    today = date.today()
    out = []
    for r in conn.execute("""SELECT id, path, name, title, doc_type, correspondent, amount, doc_date, expires, category, ext, kind
                             FROM items WHERE expires IS NOT NULL AND expires BETWEEN current_date - %s::int AND current_date + %s::int
                             ORDER BY expires""", (past, days)):
        k, lbl, lead = kind_of(r)
        out.append({**r, "source": "document", "what": k, "label": lbl, "warn_days": lead})
    from . import addons
    for rows in addons.call_all("coming_up", conn, days, past):   # warranties, leases (from add-ons)
        out += rows
    from . import automations
    out += automations.coming_up(conn, days, past)
    out = [x for x in out if x["expires"] and (x["expires"] - today).days >= -past]
    from . import sensitive
    if sensitive.hiding():          # coming up all the same, and told of, without saying which photo it is
        marked = {r["id"] for r in conn.execute("SELECT id FROM items WHERE sensitive AND id = ANY(%s)",
                                                ([x["id"] for x in out if x.get("source") == "document"],))}
        for x in out:
            if x.get("source") == "document" and x["id"] in marked:
                x.update(title=sensitive.A_MARKED_ONE, name=sensitive.A_MARKED_ONE, path=sensitive.A_MARKED_ONE)
    from . import prefs
    leads = prefs.owner_prefs(conn)["due.leads"]          # the owner's own warning times (Coming up's options)
    for x in out:
        x["days_left"] = (x["expires"] - today).days
        if x["what"] in leads:
            x["warn_days"] = leads[x["what"]]
    out.sort(key=lambda x: x["expires"])
    return out


def _told_as(x, stage):
    """(what an alert for this thing at this stage is remembered by, what it was remembered by before). A thing with a number
    goes by that, as it always did. One without (somebody's record in Family, a car's dates, a trip) went by where it comes
    from and the day alone: of a car's registration, insurance and inspection that end on one day, or of two children's
    passports, only the first was ever told. It goes by what ends, its page and its title as well now."""
    n = x.get("id") or x.get("inventory_id") or x.get("unit_id")
    before = f"expiry:{x['source']}:{n}:{x['expires']}:{stage}"
    if n:
        return before, before
    own = hashlib.sha256(f"{x.get('link') or ''}\n{x.get('title') or x.get('name') or ''}".encode(errors="replace")).hexdigest()[:16]
    return f"expiry:{x['source']}:{x['what']}:{own}:{x['expires']}:{stage}", before


def alerts(conn):
    """Things reaching their warning time (and a week out). One message per thing per stage."""
    from . import notify
    msgs = []
    due = []
    for x in upcoming(conn, days=200, past=0):
        left, lead = x["days_left"], x["warn_days"]
        stage = "week" if left <= 7 else "lead" if left <= lead else None
        if not stage or x["what"] in ("bill", "other", "reminder"):
            continue                         # bills and other due dates are in the daily summary
        due.append((x, *_told_as(x, stage)))
    shared = Counter(before for _, _, before in due)
    for x, key, before in due:
        left = x["days_left"]
        if key != before and shared[before] == 1:
            # Told by an older Nasby, which can only have meant this one: it stays told, from when it was. Where several
            # things have those words, nobody can say which of them was told, and each is told once
            conn.execute("""INSERT INTO notify_log (key, at) SELECT %s, at FROM notify_log WHERE key = %s AND at > now() - make_interval(hours => %s)
                            ON CONFLICT (key) DO NOTHING""", (key, before, 24 * 400))
        if notify._once(conn, key, 24 * 400):
            when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
            link = x.get("link") or "#/deadlines"
            msgs.append((f"{x['label']} {when}", f"{x['title'] or x['name']}: {x['expires']:%b %-d, %Y}", link, "due", "default"))
    return msgs

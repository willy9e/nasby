"""Notifications: the owner's browsers and iPhone or iPad app (push.py), ntfy, Pushover, Telegram, a webhook (e.g. Home
Assistant) or email. Another account's devices hear only of what is theirs (tell_account).

Alerts (each sent once, then not again for a while; one that no place takes is kept for a later round):
  backup   a scheduled backup (Time Machine, File History, …) is overdue
  disk     the NAS is over 90% full
  update   a new Nasby version is out
  signin   a browser Nasby hasn't seen before signs in, or several wrong passwords, quickly or slowly
Watched searches (a bell on a saved search) send new matches as they're found.
Daily digest at NOTIFY_DIGEST_HOUR (only when there's something to say):
  due      things due or ending in the next NOTIFY_DUE_DAYS days
  review   filing suggestions waiting in Review, and files sitting in the inbox
"""
import json
import logging
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import requests

from . import analytics, config, db

log = logging.getLogger("nasby.notify")


class NotifyError(Exception):
    pass


def _main_ok():
    p = config.NOTIFY_PROVIDER
    if p in ("ntfy", "webhook"):
        return bool(config.NOTIFY_URL)
    if p in ("pushover", "telegram"):
        return bool(config.NOTIFY_TOKEN and config.NOTIFY_USER)
    return False


def channels() -> list[tuple[str, str, str, str]]:
    """Every place an alert goes: (kind, url or token, token or user, label). The main provider
    (NOTIFY_PROVIDER), plus ntfy, Pushover and email set up besides it, and the owner's own devices."""
    out = []
    if _main_ok():
        p = config.NOTIFY_PROVIDER
        out.append((p, config.NOTIFY_URL if p in ("ntfy", "webhook") else config.NOTIFY_TOKEN,
                    config.NOTIFY_TOKEN if p == "ntfy" else config.NOTIFY_USER, p))
    if config.NTFY_URL and not (config.NOTIFY_PROVIDER == "ntfy" and config.NTFY_URL == config.NOTIFY_URL):
        out.append(("ntfy", config.NTFY_URL, config.NTFY_TOKEN, "ntfy"))
    if config.PUSHOVER_TOKEN and config.PUSHOVER_USER and not (config.NOTIFY_PROVIDER == "pushover" and config.PUSHOVER_USER == config.NOTIFY_USER):
        out.append(("pushover", config.PUSHOVER_TOKEN, config.PUSHOVER_USER, "Pushover"))
    if config.NOTIFY_EMAIL:
        from . import mailer
        if mailer.ready():
            out.append(("email", config.NOTIFY_EMAIL, "", "email"))
    from . import push
    try:
        with db.connect() as c:
            if push.devices(c, "owner"):
                out.append(("push", "", "", "your devices"))
    except Exception as e:                  # the other places don't wait for the database
        log.warning("couldn't look for your devices: %s", type(e).__name__)
    return out


def enabled():
    return bool(channels())


def _link(path=""):
    return f"{config.NASBY_URL}/{path.lstrip('/')}" if config.NASBY_URL else None


NAMES = {"ntfy": "ntfy", "pushover": "Pushover", "telegram": "Telegram", "webhook": "the webhook", "email": "email", "push": "your devices"}


def names(chans) -> list[str]:
    """What each place is called in a sentence. Of two of a kind, the second is the one under "Also send the same alerts to"."""
    kinds = [ch[0] for ch in chans]
    return [NAMES[k] if kinds.count(k) == 1 else f"the {'second' if k in kinds[:n] else 'first'} {NAMES[k]} {'topic' if k == 'ntfy' else 'key'}"
            for n, k in enumerate(kinds)]


def send(title, body, path="", event="test", priority="default") -> list[tuple[str, str]]:
    """Send one message to every place set up (channels()). Raises NotifyError if none got it; one that fails while
    another works is logged, not raised. Hands back how it went at each, for whoever can say so: (the place's name, why
    it didn't get it or "")."""
    chans = channels()
    if not chans:
        raise NotifyError("Notifications are off")
    went = []
    for ch, name in zip(chans, names(chans)):
        try:
            _send_one(ch, title, body, path if ch[0] == "push" else _link(path), event, priority)       # a device has Nasby open
            went.append((name, ""))
        except NotifyError as e:
            went.append((name, str(e) or "it couldn't be sent"))
            log.warning("alert not sent to %s: %s", ch[3], e)
    if all(why for _, why in went):
        raise NotifyError("; ".join(f"{ch[3]}: {why}" for ch, (_, why) in zip(chans, went)))
    return went


def missed(went) -> str:
    """Of what send() hands back: the places that didn't get it and why, for a page to say. "" when each of them did."""
    return " ".join(f"Not sent to {name}: {why.rstrip('.')}." for name, why in went if why)


def _send_one(ch, title, body, url, event, priority):
    kind, a, b, _label = ch
    if kind == "push":
        _send_push(title, body, url or "", event, priority)
        return
    try:
        if kind == "ntfy":
            h = {"Title": title.encode("utf-8"), "Tags": {"backup": "warning", "disk": "warning", "space": "warning"}.get(event, "file_folder"),
                 "Priority": priority}
            if url:
                h["Click"] = url.encode("utf-8")
            if b:
                if not b.isascii():                  # it goes in a header, which takes plain letters only
                    raise NotifyError("The access token has a character in it that can't be in a token. Copy it again, all of it")
                h["Authorization"] = f"Bearer {b}"
            r = requests.post(a, data=body.encode("utf-8"), headers=h, timeout=15)
        elif kind == "pushover":
            d = {"token": a, "user": b, "title": title, "message": body, "priority": 1 if priority == "high" else 0}
            if url:
                d["url"], d["url_title"] = url, "Open Nasby"
            r = requests.post("https://api.pushover.net/1/messages.json", data=d, timeout=15)
        elif kind == "telegram":
            text = f"*{_tg(title)}*\n{_tg(body)}" + (f"\n[Open Nasby]({url})" if url else "")
            r = requests.post(f"https://api.telegram.org/bot{a}/sendMessage",
                              json={"chat_id": b, "text": text, "parse_mode": "MarkdownV2",
                                    "disable_web_page_preview": True}, timeout=15)
        elif kind == "webhook":
            r = requests.post(a, json={"title": title, "message": body, "event": event, "url": url}, timeout=15)
        elif kind == "email":
            from . import mailer
            try:
                mailer.send(a, f"Nasby: {title}", body + (f"\n\n{url}" if url else ""))
            except Exception as e:
                raise NotifyError(f"Couldn't send the email ({e})")
            return
        else:
            raise NotifyError("unknown channel")
    except (requests.RequestException, ValueError) as e:     # ValueError: two dots in a row in the address, which requests doesn't look for
        raise NotifyError(f"Couldn't reach the notification service ({type(e).__name__})")
    if r.status_code >= 400:
        raise NotifyError(f"The notification service said no ({r.status_code}): {r.text[:160]}")


def _send_push(title, body, path, event, priority):
    """To the owner's devices: it has arrived when one of them took it."""
    from . import push
    try:
        with db.connect() as c:
            went = push.to(c, "owner", title, body, path, event, priority)
    except Exception as e:
        raise NotifyError(f"Couldn't send to your devices ({type(e).__name__})")
    if all(why for _, why in went):         # without the devices' names: an Admin reads this too
        reasons = "; ".join(dict.fromkeys(why for _, why in went))
        raise NotifyError(f"None of them took it: {reasons}" if reasons else "None of them gets notifications now")


def tell_account(who, title, body, path="", event="test") -> None:
    """For an account that isn't the owner: to its own devices only. Nothing is kept for later and nothing is raised. Hand it
    only words that are the account's own: nothing is filtered here. Looking for locked folders' names in what an account
    typed itself (a link's title, its browser's name) would tell it whether a guess is one."""
    from . import push
    if who == "owner":
        return
    try:
        with db.connect() as c:
            push.to(c, who, title, body, path, event)
    except Exception as e:
        log.warning("no notification for %s: %s", who, type(e).__name__)


def account_signins(conn) -> list[tuple[str, str, str]]:
    """(who, title, body) for accounts with a device: a new browser or app signed in to theirs, or several wrong passwords
    were tried on it. Read up to here on its own: it doesn't wait for the owner to have set up anything."""
    last = db.get_state(conn, "notify_account_activity_id")
    top = conn.execute("SELECT coalesce(max(id), 0) AS m FROM activity").fetchone()["m"]
    db.set_state(conn, "notify_account_activity_id", top)
    if last is None:                            # first run: start from now
        return []
    theirs = {r["name"].lower(): f"user:{r['id']}" for r in conn.execute(
        "SELECT id, name FROM users WHERE 'user:' || id IN (SELECT who FROM push_devices)").fetchall()}
    if not theirs:
        return []
    rows = conn.execute("SELECT id, at, detail, ip, agent, who FROM activity WHERE id > %s AND id <= %s "
                        "AND kind = 'signin' AND who <> '' ORDER BY id LIMIT 500", (int(last), top)).fetchall()
    # the history goes by name, and a removed account's name may be another's now: only what's since this one was made is its own
    made = {f"user:{r['id']}": r["created_at"] for r in conn.execute("SELECT id, created_at FROM users").fetchall()}
    out: list[tuple[str, str, str]] = []
    for r in rows:
        who = theirs.get(r["who"].lower())
        if not who or r["at"] < made[who]:
            continue
        seen = conn.execute("""SELECT 1 FROM activity WHERE kind = 'signin' AND id < %s AND agent IS NOT DISTINCT FROM %s
                               AND who = %s AND at >= %s AND at > now() - interval '180 days' LIMIT 1""",
                            (r["id"], r["agent"], r["who"], made[who])).fetchone()
        if not seen:
            out.append((who, f"New sign-in to your account from {r['agent'] or 'an unknown browser'}",
                        f"{r['detail']}, from {r['ip'] or 'an unknown address'}. If this wasn't you, sign it out and change your password."))
    for f in conn.execute("SELECT DISTINCT lower(who) AS name FROM activity WHERE id > %s AND id <= %s "
                          "AND kind = 'signin_failed' AND who <> ''", (int(last), top)).fetchall():
        who = theirs.get(f["name"])
        if not who:
            continue
        run = _runs(conn, [f["name"]], made[who]).get(f["name"])
        if run and run["n"] >= 3 and _once_a_run(conn, f"signin:fails:{who}", run["start"]):
            out.append((who, f"{run['n']} wrong passwords were tried on your account", "If this wasn't you, change your password."))
    return out


def _runs(conn, names, since=None) -> dict[str, Any]:
    """The run of wrong passwords each of these names is in: tries with less than a day from one to the next, however slowly
    they come and whatever signed in between. Of each, when it began, how many tries and from where. `names` in small
    letters, "" for the owner's."""
    rows = conn.execute("""
        SELECT name, min(at) AS start, count(*) AS n, array_agg(DISTINCT coalesce(ip, '?')) AS ips
        FROM (SELECT name, at, ip, count(*) FILTER (WHERE newer - at >= interval '24 hours')
                                   OVER (PARTITION BY name ORDER BY at DESC, id DESC) AS gaps
              FROM (SELECT id, at, ip, lower(who) AS name, lag(at) OVER (PARTITION BY lower(who) ORDER BY at DESC, id DESC) AS newer
                    FROM activity WHERE kind = 'signin_failed' AND lower(who) = ANY(%s)
                                  AND at >= coalesce(%s, '-infinity'::timestamptz)) AS tries) AS walked
        WHERE gaps = 0 GROUP BY name""", (names, since)).fetchall()
    return {r["name"]: r for r in rows}


def _tg(s):
    """Escape for Telegram MarkdownV2."""
    for ch in r"\_*[]()~`>#+-=|{}.!":
        s = s.replace(ch, "\\" + ch)
    return s


def _once(conn, key, every_hours):
    """True if this alert hasn't been sent in the last `every_hours` (and records it)."""
    row = conn.execute("SELECT at FROM notify_log WHERE key=%s AND at > now() - make_interval(hours => %s)",
                       (key, every_hours)).fetchone()
    if row:
        return False
    conn.execute("INSERT INTO notify_log (key) VALUES (%s) ON CONFLICT (key) DO UPDATE SET at = now()", (key,))
    return True


def _once_a_run(conn, key, start):
    """True if the run of wrong passwords that began at `start` hasn't been told of yet (and records it)."""
    if conn.execute("SELECT 1 FROM notify_log WHERE key = %s AND at >= %s", (key, start)).fetchone():
        return False
    # there's a note for every name anyone cared to make up: the old ones go
    conn.execute("DELETE FROM notify_log WHERE key LIKE 'signin:%' AND at < now() - interval '30 days'")
    # the time of writing, not of the round's beginning: tries that came in between are of this run too
    conn.execute("INSERT INTO notify_log (key, at) VALUES (%s, clock_timestamp()) ON CONFLICT (key) DO UPDATE SET at = EXCLUDED.at", (key,))
    return True


@contextmanager
def _part(conn, what, out):
    """One kind of alert by itself: `with _part(...) as made`, and its messages go into `made`. They're added to `out`, and are
    written down as told, once all of them are there. When something goes wrong before that, none of them is: they're looked
    for again in the next round, and the other kinds don't wait for this one. Unless it's the database that went away: then
    nothing more can be looked for."""
    made: list[Any] = []
    try:
        with conn.transaction():
            yield made
    except Exception as e:
        if conn.closed:
            raise
        log.warning("no alerts about %s in this round: %s", what, e, exc_info=True)
    else:
        out += made


def alerts(conn):
    """Messages that go out as soon as something happens."""
    out: list[Any] = []
    ev = set(config.NOTIFY_EVENTS)
    vol = None
    with _part(conn, "the last measuring of the disk", out):
        vol = json.loads(db.get_state(conn, "analytics_volume") or "null")
    if vol and "backup" in ev:
        with _part(conn, "the backups of computers", out) as made:
            for b in analytics.told_backups(conn, vol):
                if analytics.backup_status(b) == "serious" and _once(conn, f"backup:{b['path']}", 72):
                    days = (datetime.now().timestamp() - b["last"]) / 86400
                    made.append((f"Backup overdue: {b['name']}", f"{b['kind']} hasn't backed up in {days:.0f} days.",
                                 "#/analytics", "backup", "high"))
    if vol and "disk" in ev and vol.get("disk"):
        with _part(conn, "how full the NAS is", out) as made:
            d = vol["disk"]
            pct = d["used"] / d["total"] * 100 if d["total"] else 0
            if pct >= 90 and _once(conn, "disk:90", 24):
                made.append(("NAS almost full", f"{pct:.0f}% used, {analytics_fmt(d['free'])} free.", "#/analytics", "disk", "high"))
    if "disk" in ev:
        with _part(conn, "when the NAS will be full", out) as made:
            fc = analytics.forecast(conn)
            if fc["days_left"] is not None and fc["days_left"] < 60 and _once(conn, "space:forecast", 24 * 7):
                made.append(("The NAS will be full in about " + (f"{fc['days_left']} days" if fc["days_left"] > 1 else "a day"),
                             f"It's been filling by about {analytics_fmt(fc['per_day'])} a day; at that rate it's full around {fc['full_on']}.",
                             "#/analytics", "space", "default"))
    if "disk" in ev:
        from . import health
        with _part(conn, "the drives", out) as made:
            for d in health.info()["drives"]:
                if d["status"] in ("warn", "fail") and _once(conn, f"drive:{d['serial'] or d['device']}:{d['status']}", 24 * 7 if d["status"] == "warn" else 24):
                    what = "is failing" if d["status"] == "fail" else "needs attention"
                    made.append((f"Drive {what}: {d['name']}", "; ".join(d["notes"])[:300] or "See Status for details.",
                                 "#/status", "disk", "high" if d["status"] == "fail" else "default"))
    if "disk" in ev:
        from . import storage
        with _part(conn, "the storage pools", out) as made:
            for p in storage.pool_problems(storage.overview()):
                if _once(conn, f"pool:{p['name']}:{p['state']}", 24):
                    what = {"degraded": "is degraded", "rebuilding": "is rebuilding", "inactive": "has stopped", "failed": "has failed"}.get(p["state"], f"is {p['state']}")
                    missing = (p["want"] or 0) - (p["have"] or 0)
                    body = (f"{missing} of its {p['want']} drives {'is' if missing == 1 else 'are'} missing. " if missing > 0 else "") + \
                        ("It's copying data onto a drive now; keep the NAS on until it's done." if p["state"] == "rebuilding"
                         else "Your files are still there, but there's less protection until it's repaired in the NAS's storage manager.")
                    made.append((f"Storage pool {p['name']} {what}", body, "#/status", "disk", "default" if p["state"] == "rebuilding" else "high"))
    if "disk" in ev:
        from . import integrity
        with _part(conn, "damaged files", out) as made:
            seen = int(db.get_state(conn, "integrity_alerted") or 0)
            new = integrity.new_issues(conn, seen)
            if new:
                db.set_state(conn, "integrity_alerted", str(new[-1]["id"]))
                made += integrity.alerts(new)        # "A file changed by itself", "A file can't be read"
    if "backup" in ev:
        from . import backups
        with _part(conn, "Nasby's own backups", out) as made:
            v = backups.info().get("verify")
            if v and v.get("ok") is False and _once(conn, f"verify:{v.get('at')}", 24 * 30):
                made.append(("A backup didn't restore", v.get("message") or "See Status → Backups.", "#/status", "backup", "high"))
    if "signin" in ev:
        with _part(conn, "sign-ins", out) as made:
            made += signin_alerts(conn)
    if "due" in ev:
        from . import expiry
        with _part(conn, "what's coming up", out) as made:
            made += expiry.alerts(conn)
        from . import automations
        with _part(conn, "reminders", out) as made:
            made += automations.alerts(conn)
    with _part(conn, "watched searches", out) as made:
        made += watch_alerts(conn)
    from . import prefs
    with _part(conn, "updates of the apps", out) as made:
        if prefs.owner_prefs(conn)["apps.alerts"]:
            from . import apps
            for name in apps.listing()["updates"]:
                if _once(conn, f"app-update:{name}", 24 * 14):
                    made.append((f"Update available: {name}", "A newer image is published for this app. Update it the way you installed it.",
                                 "#/apps", "update", "default"))
    if "update" in ev:
        with _part(conn, "a new Nasby", out) as made:
            latest = db.get_state(conn, "update_latest") or ""
            from . import __version__, updates
            if latest and updates.ver(latest) and updates.ver(latest) > updates.ver(__version__) and _once(conn, f"update:{latest}", 24 * 365):
                made.append((f"Nasby {latest} is available", "Install it from Settings → Updates.", "#/settings/updates", "update", "default"))
    return out


def signin_alerts(conn):
    """New browsers signing in, and runs of wrong passwords, since the last look."""
    out: list[Any] = []
    last = int(db.get_state(conn, "notify_activity_id") or 0)
    top = conn.execute("SELECT coalesce(max(id), 0) AS m FROM activity").fetchone()["m"]
    if not last:                              # first run: start from now, don't replay history
        db.set_state(conn, "notify_activity_id", top)
        return out
    rows = conn.execute("SELECT id, at, detail, ip, agent, who FROM activity WHERE id > %s AND id <= %s AND kind = 'signin' "
                        "ORDER BY id LIMIT 500", (last, top)).fetchall()
    db.set_state(conn, "notify_activity_id", top)
    for r in rows:
        seen = conn.execute("""SELECT 1 FROM activity WHERE kind = 'signin' AND id < %s AND agent IS NOT DISTINCT FROM %s
                               AND who = %s AND at > now() - interval '180 days' LIMIT 1""", (r["id"], r["agent"], r["who"])).fetchone()
        if not seen:
            who = f"{r['who']} signed in" if r["who"] else "New sign-in"
            out.append((f"{who} from {r['agent'] or 'an unknown browser'}",
                        f"{r['detail']}, from {r['ip'] or 'an unknown address'}. If this wasn't you, sign it out in Settings → Activity "
                        "and change the password.", "#/settings/security", "signin", "high"))
    # every name that was tried, however many there were: a flood of made-up ones mustn't push a real one out of the round
    new = conn.execute("SELECT lower(who) AS name, count(*) AS n, array_agg(DISTINCT coalesce(ip, '?')) AS ips FROM activity "
                       "WHERE id > %s AND id <= %s AND kind = 'signin_failed' GROUP BY 1", (last, top)).fetchall()
    runs = _runs(conn, [f["name"] for f in new])
    due, loose, tried = [], [], 0             # runs to tell of now; names not yet at three; new tries not told of before
    for f in new:
        run = runs[f["name"]]
        if run["n"] < 3:
            loose.append(f)
        elif _once_a_run(conn, f"signin:run:{f['name']}", run["start"]):
            due.append(run)
        else:
            continue
        tried += f["n"]
    # three tries spread over several names are told of too, though none of them has a run yet
    if not (loose and tried >= 3 and _once(conn, "signin:fails", 6)):
        loose = []
    if told := due + loose:                   # in one message
        ips = sorted({ip for t in told for ip in t["ips"]})
        out.append((f"{sum(t['n'] for t in told)} wrong sign-in attempts", f"From {', '.join(ips[:5])}. Nasby makes an address wait "
                    "after 5 wrong passwords. See Settings → Activity.", "#/settings/security", "signin", "high"))
    return out


# Every filter a search can be saved with (routes/search._search). One that is missing here is dropped
# from the watch, which then tells of new files the search itself would never list. How the results
# are sorted and how many come are the watch's own.
WATCH_KEYS = ("q", "kind", "category", "tag", "doc_type", "correspondent", "folder", "ext", "date_from", "date_to", "size_min", "size_max",
              "not_kind", "not_category", "sensitive", "person")


# How long a new file has to match. Most do when they come in, many only a while later: once their text is read, the AI
# has given them a category, tags or a sender, or their faces are known. One that's tagged after half a year isn't news.
WATCH_DAYS = 30


def watch_alerts(conn):
    """Saved searches with the bell on: the files that came in since it was switched on, match now and weren't told of
    yet (watch_told). watch_last_id is where the bell was switched on, and later the last file whose time is up."""
    out: list[Any] = []
    conn.execute("UPDATE saved_searches SET watch_last_id = (SELECT coalesce(max(id), 0) FROM items) WHERE watch AND watch_last_id IS NULL")
    watched = conn.execute("SELECT id, name, params, watch_last_id FROM saved_searches WHERE watch").fetchall()
    if not watched:
        return out
    from . import prefs
    from .routes import common
    # Search's options, "Never show these kinds" and categories: the search page leaves those out unless the search itself
    # asks for a kind, an ending or a category (withDefaults in search.ts). The bell counts what that page lists, so it does
    # the same. Saved searches are everybody's, and the alerts are the owner's: so are the options
    mine = prefs.owner_prefs(conn)
    no_kinds, no_categories = (",".join(str(x) for x in mine.get(k) or []) for k in ("search.exclude_kinds", "search.exclude_categories"))
    for s in watched:
        last = s["watch_last_id"]
        first = conn.execute("SELECT min(id) AS m FROM items WHERE id > %s AND added_at > now() - make_interval(days => %s)",
                             (last, WATCH_DAYS)).fetchone()["m"]
        old = conn.execute("SELECT max(id) AS m FROM items WHERE id > %s" + (" AND id < %s" if first else ""),
                           (last, first) if first else (last,)).fetchone()["m"]
        if old:                                       # their time is up: the next look begins after them
            last = old
            conn.execute("UPDATE saved_searches SET watch_last_id = %s WHERE id = %s", (last, s["id"]))
            conn.execute("DELETE FROM watch_told WHERE search_id = %s AND item_id <= %s", (s["id"], last))
        if not first:
            continue
        p: dict[str, Any] = {k: str(v) for k, v in (s["params"] or {}).items() if k in WATCH_KEYS}   # its filters, as text
        usual = {**({"not_kind": no_kinds} if no_kinds and not (p.get("kind") or p.get("ext")) else {}),
                 **({"not_category": no_categories} if no_categories and not p.get("category") else {})}
        try:
            with conn.transaction():          # what the database refuses here would else be the end of the others' as well
                words = p.get("q", "").strip()
                ending = common._endings(conn, words)          # ".zip": the files that end so, as the search page lists them
                where, params = common.build_where(common._filters(**{**p, **usual, "q": "" if ending else words, "ending": ending, "_kw_filter": True}))
                new = conn.execute(f"""WITH told AS (INSERT INTO watch_told (search_id, item_id)
                                                     SELECT %s, id FROM items WHERE id > %s AND added_at > now() - make_interval(days => %s) {where}
                                                     ON CONFLICT DO NOTHING RETURNING item_id)
                                       SELECT coalesce(nullif(title, ''), name) AS name, count(*) OVER () AS n
                                       FROM items JOIN told ON item_id = id ORDER BY id DESC LIMIT 3""", (s["id"], last, WATCH_DAYS, *params)).fetchall()
        except Exception as e:
            log.info("watched search %s failed: %s", s["id"], e)
            continue
        if new:
            n = new[0]["n"]
            names = ", ".join(r["name"] for r in new) + (f" and {n - 3} more" if n > 3 else "")
            q = "&".join(f"{k}={requests.utils.quote(v)}" for k, v in p.items())
            out.append((f"{n} new in “{s['name']}”", names[:300], f"#/search?{q}", "watch", "default"))
    return out


def digest(conn):
    """The daily summary, or None if there's nothing worth sending."""
    ev = set(config.NOTIFY_EVENTS)
    lines = []
    if "due" in ev:
        rows = conn.execute(
            "SELECT coalesce(title, name) AS t, expires FROM items WHERE expires BETWEEN current_date AND current_date + %s "
            "ORDER BY expires LIMIT 6", (config.NOTIFY_DUE_DAYS,)).fetchall()
        n = conn.execute("SELECT count(*) AS n FROM items WHERE expires BETWEEN current_date AND current_date + %s",
                         (config.NOTIFY_DUE_DAYS,)).fetchone()["n"]
        if n:
            lines.append(f"{n} due in the next {config.NOTIFY_DUE_DAYS} days:")
            lines += [f"• {r['expires']:%b %d}: {r['t']}" for r in rows]
            if n > len(rows):
                lines.append(f"• …and {n - len(rows)} more")
    if "review" in ev:
        pending = conn.execute("SELECT count(*) AS n FROM suggestions WHERE status='pending'").fetchone()["n"]
        if pending:
            lines.append(f"{pending} filing suggestion{'s' if pending != 1 else ''} waiting in Review.")
        inbox = config.INBOX_FOLDER.strip("/") if config.INBOX_FOLDER else ""
        if inbox:
            n = conn.execute("SELECT count(*) AS n FROM items WHERE path LIKE %s",
                             (inbox.replace("%", r"\%").replace("_", r"\_") + "/%",)).fetchone()["n"]
            if n:
                lines.append(f"{n} file{'s' if n != 1 else ''} in {inbox}.")
    if not lines:
        return None
    return ("Nasby daily summary", "\n".join(lines), "#/deadlines" if "due" in ev else "#/review")


def analytics_fmt(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


# An alert is written down as told while it's made (_once, a reminder's sent_at, where the sign-ins were read up to), and in
# the same step as one that has yet to go out (notify_unsent). One that no place took, the alert service or the internet
# being away at that minute, is kept there and goes out at a later round: for this many days, and no more than this many of them
KEEP_DAYS = 7
KEEP_MOST = 50


def _waiting(kept, now):
    """The alerts no place has taken yet, each with when it was made: (title, body, path, event, priority, at)."""
    try:
        rows = json.loads(kept or "[]")
    except ValueError:
        rows = []
    return [tuple(r) for r in rows if isinstance(r, list) and len(r) == 6 and now.timestamp() - r[5] < KEEP_DAYS * 86400]


def waiting(conn) -> int:
    """How many alerts are kept to go out later, for Settings to say beside the last error."""
    return len(_waiting(db.get_state(conn, "notify_unsent"), datetime.now()))


def tell(title, body, path="", event="test", priority="default") -> str:
    """send() for an alert that's made between two rounds, the moment something happens: a backup that failed, files through
    an upload link. One that no place takes just now is kept for the next round, as the round's own are. Hands back why it
    has to wait, or ""."""
    try:
        send(title, body, path, event, priority)
        return ""
    except NotifyError as e:
        log.warning("notification failed: %s", e)
        why = str(e)
    # Not among those the round keeps: it may be at it just now, in the other container, and writes those anew when it's done
    with db.connect() as c:
        c.execute("INSERT INTO state (key, value) VALUES ('notify_late', %s) "
                  "ON CONFLICT (key) DO UPDATE SET value = concat_ws(',', state.value, EXCLUDED.value)",
                  (json.dumps([title, body, path, event, priority, datetime.now().timestamp()]),))
    return why


def run(conn, now=None):
    """Called by the worker every few minutes. Returns how many of the owner's messages went out."""
    now = now or datetime.now()
    try:
        return _owner_round(conn, now)          # first: what others' devices take doesn't delay it, nor move the summary's hour
    finally:
        _account_round(conn)


def _account_round(conn) -> None:
    theirs: list[tuple[str, str, str]] = []
    try:
        with conn.transaction():
            theirs = account_signins(conn)
    except Exception as e:
        if conn.closed:
            raise
        log.warning("no sign-in alerts for the accounts in this round: %s", e, exc_info=True)
    for who, title, body in theirs:             # once they're written down as told
        tell_account(who, title, body, "#/settings/security", "signin")


def _owner_round(conn, now) -> int:
    if not enabled():
        return 0
    keep = lambda left: db.set_state(conn, "notify_unsent", json.dumps([[*m[:5], m[5] or now.timestamp()] for m in left]))
    # What there is to tell, that it's told, and that it has yet to go out are written down together, or not at all: when
    # the database went away while the alerts were made, those made by then counted as told and never came
    with conn.transaction():
        kept = db.get_state(conn, "notify_unsent")
        held = _waiting(kept, now)
        msgs = alerts(conn)
        if now.hour == config.NOTIFY_DIGEST_HOUR:
            with _part(conn, "the day (the summary)", msgs) as made:
                if _once(conn, f"digest:{now.date()}", 23) and (d := digest(conn)):
                    made.append((*d, "digest", "default"))
            if any(m[3] == "digest" for m in msgs):
                held = [m for m in held if m[3] != "digest"]           # an earlier day's summary that still waits has had its day
        late = conn.execute("DELETE FROM state WHERE key = 'notify_late' RETURNING value").fetchone()       # what tell() kept since the last round
        held += _waiting(f"[{late['value']}]" if late else None, now)
        line: list[tuple[Any, ...]] = [*((*m, None) for m in msgs), *held]         # the new ones first, then those that wait
        if line or kept:
            keep(line)
    sent, why = 0, ""
    went: list[tuple[str, str]] = []
    for n, (title, body, path, event, prio, at) in enumerate(line):
        keep(line[n + 1:])                   # off the list before it goes out: whatever goes wrong from here on, it doesn't come twice
        try:
            # one that comes late says when it's from: "in 3 days" and "95% used" were true then
            went = send(title, body + (f"\n(From {datetime.fromtimestamp(at):%b %-d, %H:%M}: it couldn't be sent then.)" if at else ""), path, event, prio)
            sent += 1
        except NotifyError as e:
            log.warning("notification failed: %s", e)
            why = str(e)[:300]
            # The rest aren't tried in this round: each would wait for its answer in turn. This one goes last: if it's the
            # message itself they refuse, it isn't in the others' way
            left = [*line[n + 1:], line[n]]
            keep(left if len(left) <= KEEP_MOST else sorted(left, key=lambda m: m[5] or now.timestamp())[-KEEP_MOST:])
            break
    if why:
        db.set_state(conn, "notify_error", why)
    elif sent:           # a place that didn't take it while another did: said, too, or nobody would notice that it doesn't work
        db.set_state(conn, "notify_error", missed(went)[:300])
    return sent


# ---------------------------------------------------------------- the weekly email
def _size(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def weekly_text(conn):
    """The week in Nasby, as plain text: new files, what got filed, what's waiting, coming up,
    backups and drives."""
    from . import backups, expiry, offsite, offsite_files, sensitive
    L = []
    new = conn.execute("SELECT count(*) AS n, coalesce(sum(size), 0) AS b FROM items WHERE added_at > now() - interval '7 days'").fetchone()
    tops = conn.execute("""SELECT split_part(path, '/', 1) AS f, count(*) AS n FROM items WHERE added_at > now() - interval '7 days'
                           GROUP BY 1 ORDER BY 2 DESC LIMIT 4""").fetchall()
    L.append(f"New this week: {new['n']:,} file{'s' if new['n'] != 1 else ''} ({_size(new['b'])})"
             + (" — " + ", ".join(f"{t['f']} {t['n']}" for t in tops) if tops and new["n"] else ""))
    filed = conn.execute("SELECT count(*) AS n FROM moves WHERE moved_at > now() - interval '7 days' AND undone_at IS NULL AND suggestion_id IS NOT NULL").fetchone()["n"]
    pending = conn.execute("SELECT count(*) AS n FROM suggestions WHERE status = 'pending'").fetchone()["n"]
    L.append(f"Filed: {filed}. Waiting in Review: {pending}.")
    soon = [x for x in expiry.upcoming(conn, days=14, past=0)]
    if soon:
        L += ["", "Coming up in the next two weeks:"]
        marked = sensitive.places(conn)             # coming up all the same, without the name for whoever hides such photos
        L += [f"  {x['expires']:%a %b %-d}  {x['label']}: {sensitive.A_MARKED_ONE if x.get('path') in marked else x['title'] or x['name']}" + (f" (${float(x['amount']):,.2f})" if x.get("amount") else "") for x in soon[:10]]
        if len(soon) > 10:
            L.append(f"  …and {len(soon) - 10} more")
    L.append("")
    try:
        files = backups.listing()
        L.append(f"Backups: newest {files[0]['day']} {files[0]['time']}, {len(files)} kept." if files else "Backups: none found yet. Check Settings → Backups.")
    except Exception:
        pass
    try:
        st = offsite.status(conn)
        if offsite.configured() and st:
            L.append(f"Off-site: {st.get('message', '')} ({st.get('state')}).")
        st = offsite_files._shown(conn)[0] if offsite_files.configured() else None
        if st and st.get("state"):
            L.append(f"Your chosen folders off-site: {st.get('message', '')}" + ("" if st["state"] == "held" else f" ({st['state']})."))
    except Exception:
        pass
    try:
        from . import health
        bad = [d for d in health.info().get("drives", []) if d.get("status") in ("warn", "fail")]
        L.append(f"Drives: {len(bad)} need attention." if bad else "Drives: all healthy.")
    except Exception:
        pass
    try:
        import shutil
        du = shutil.disk_usage(config.DATA_ROOT)
        L.append(f"Space: {_size(du.free)} free of {_size(du.total)}.")
    except OSError:
        pass
    url = (config.NASBY_URL or "").rstrip("/")
    if url:
        L += ["", f"Open Nasby: {url}"]
    return "\n".join(L)


def weekly(conn, force=False, now=None):
    """Monday morning (after 7, NAS time), once a week. Returns True if sent."""
    from . import mailer, reset
    if not (config.WEEKLY_EMAIL or force):
        return False
    to = config.WEEKLY_EMAIL_TO or reset.recovery_email(conn)
    if not to or not mailer.ready():
        if force:
            raise mailer.SendError("Set an address for the weekly email, and set up sending email (Settings → Accounts → Password reset by email)")
        return False
    now = now or datetime.now()
    week = now.strftime("%G-W%V")
    if not force and (now.weekday() != 0 or now.hour < 7 or db.get_state(conn, "weekly_sent") == week):
        return False
    mailer.send(to, f"Nasby this week ({now:%b %-d})", weekly_text(conn))
    if not force:
        db.set_state(conn, "weekly_sent", week)
    return True

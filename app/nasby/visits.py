"""Who used a shared link: how often it was opened and downloaded from, by how many, from where, and on what.

A visit is one line (share_visits) that is forgotten after share_visit_days; what a link adds up to by the day
(share_days) and in all (shares) stays. Of a visitor's address only the front is kept, which says the network and not
the house, and a mark that tells one visitor of a link from another without saying who. The country comes from a list
inside Nasby (countries.py). Only when the owner turned it on (share_place) is the city asked of ipwho.is, and then
that service is told the visitor's address and nothing else.

Nothing here may keep a link from opening: what can't be written down isn't."""
import hashlib
import hmac
import ipaddress
import logging
import queue
import re
import threading
from collections import OrderedDict
from typing import Any
from urllib.parse import urlsplit

import requests

from . import accounts, config, countries, db, locked, sensitive

log = logging.getLogger("nasby.visits")
AGAIN = 30                      # minutes in which the same visitor opening the link again is the same visit
ROWS = 4                        # of each list
LOOKUP = "https://ipwho.is/"
# What fetches a link to draw its little picture in a chat, or to read it for a search engine: nobody opened it
# (Cubot is a maker of phones)
PREVIEW = re.compile(r"(?<!cu)bot\b|(?<!cu)bot/|crawl|spider|facebookexternalhit|^whatsapp/|skypeuripreview|iframely|embedly|preview|"
                     r"slack-imgproxy|linkexpand|unfurl|headlesschrome", re.I)
# A site by its name, or by one whole word of it: "web.de" isn't spiderweb.de, and "signal" isn't designalley.com
MAIL = ("mail.google.com", "outlook.live.com", "outlook.office.com", "outlook.office365.com", "mail.yahoo.com", "mail.proton.me",
        "app.fastmail.com", "mail.aol.com", "webmail", "mail.zoho.com", "com.google.android.gm", "mail.gmx.net", "mail.gmx.com", "web.de", "mail.ru")
CHAT = ("whatsapp", "telegram", "t.me", "teams.microsoft.com", "slack.com", "discord.com", "messenger.com", "signal",
        "chat.google.com", "wechat", "line.me", "viber")
SEARCH = ("google", "bing.com", "duckduckgo.com", "search.yahoo.com", "yandex", "ecosia.org", "startpage.com", "search.brave.com")
DAY_MOST = 2000                 # visits of one link written down in a day: beyond that they're counted, and not each kept
_asked: "queue.Queue[tuple[int, str]]" = queue.Queue(maxsize=200)
_known: "OrderedDict[str, tuple[str, str]]" = OrderedDict()
_asker: threading.Thread | None = None
_lock = threading.Lock()


def device(agent: str) -> str:
    a = agent.lower()
    for word, name in (("iphone", "iPhone"), ("ipad", "iPad"), ("android", "Android"), ("windows", "Windows"), ("macintosh", "Mac"),
                       ("mac os", "Mac"), ("cros", "Chromebook"), ("linux", "Linux")):
        if word in a:
            return name
    return "Something else"


def came(referer: str, own: str = "") -> str:
    """Where the click came from, as the browser said it: a kind of place, or the site's name. Never the page's address."""
    try:
        at = urlsplit(referer.strip())
        host = (at.hostname or "").lower()
    except ValueError:
        return ""
    if at.scheme not in ("http", "https", "android-app") or not re.fullmatch(r"[a-z0-9.\-]{1,253}", host) or host == own.lower():
        return ""
    words = host.split(".")

    def one_of(sites):
        return any(host == m or host.endswith("." + m) if "." in m else m in words for m in sites)
    if one_of(MAIL):
        return "A link in a mail"
    if one_of(CHAT):
        return "A chat app"
    if one_of(SEARCH):
        return "A search"
    return host.removeprefix("www.")[:80]


def short(address: str) -> str:
    """The front of an address: the network it's in, and not which of its computers."""
    try:
        a = ipaddress.ip_address(address.strip().split("%")[0])
    except ValueError:
        return ""
    return str(ipaddress.ip_network(f"{a}/{24 if a.version == 4 else 48}", strict=False).network_address)


def visitor(token: str, address: str, agent: str) -> str:
    """One visitor of one link. Made with the link's own secret: it says nothing to anyone, and isn't the same on another link."""
    return hmac.new(token.encode(), f"{address}|{agent}".encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:20]


def seen(conn, share, request, kind: str = "open", item_id: int | None = None) -> None:
    """The link was opened, or a file of it downloaded."""
    try:
        with conn.transaction():
            ask = _seen(conn, share, request, kind, item_id)
        if ask:                                             # once the visit is written down: the answer is added to it
            _ask(*ask)
    except Exception as e:                                  # the link opens all the same
        log.warning("a visit to a shared link wasn't noted: %s", e)


def _where(request, address: str) -> str:
    """The country. Not "your own network" for what came through a proxy Nasby wasn't told of (NASBY_TRUSTED_PROXIES): the
    address is the proxy's then, and where the visitor is isn't known."""
    country = countries.find(address)
    said = [p.strip() for p in (request.headers.get("x-forwarded-for") or "").split(",") if p.strip()]
    return "" if country == countries.OWN and said and address not in said else country


def _seen(conn, share, request, kind, item_id):
    address = request.client.host if request.client else ""
    agent = (request.headers.get("user-agent") or "")[:400]
    if not agent.strip() or PREVIEW.search(agent):
        if kind != "open":
            return None
        kind = "preview"
    who, sid = visitor(share["token"], address, agent), share["id"]
    col = {"open": "opens", "download": "downloads", "preview": "previews"}[kind]
    day = f"""INSERT INTO share_days (share_id, day, {col}) VALUES (%s, current_date, 1)
              ON CONFLICT (share_id, day) DO UPDATE SET {col} = share_days.{col} + 1 RETURNING opens + downloads AS n"""
    if kind == "preview":
        conn.execute(day, (sid,))                           # counted, and nothing kept of it
        return None
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"visit {sid} {who}",))      # a second click waits for the first
    if kind == "open" and conn.execute(f"""SELECT 1 FROM share_visits WHERE share_id = %s AND visitor = %s AND kind = 'open'
                                           AND at > now() - interval '{AGAIN} minutes' LIMIT 1""", (sid, who)).fetchone():
        conn.execute("UPDATE shares SET last_used = now() WHERE id = %s", (sid,))
        return None                                         # still looking around in it
    # (who comes back after their visits were forgotten is a visitor again: nothing is kept to know them by)
    new = not conn.execute("SELECT 1 FROM share_visits WHERE share_id = %s AND visitor = %s LIMIT 1", (sid, who)).fetchone()
    today = conn.execute(day, (sid,)).fetchone()["n"]
    country, row = _where(request, address), None
    if today <= DAY_MOST:                                   # (a flood is counted; it doesn't fill the disk)
        own = (request.headers.get("host") or "").split(":")[0]
        row = conn.execute("""INSERT INTO share_visits (share_id, kind, item_id, visitor, addr, country, came, device)
                              VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                           (sid, kind, item_id, who, short(address), country, came(request.headers.get("referer") or "", own), device(agent))).fetchone()
    if kind == "open":
        conn.execute("UPDATE shares SET views = views + 1, last_used = now(), visitors = visitors + %s WHERE id = %s", (int(new), sid))
    elif kind == "download":
        conn.execute("UPDATE shares SET downloads = coalesce(downloads, 0) + 1, last_used = now(), visitors = visitors + %s WHERE id = %s", (int(new), sid))
    if row and config.SHARE_PLACE == "online" and countries.find(address) != countries.OWN and short(address):
        return row["id"], address                           # (never an address of your own network, which is nobody's business)
    return None


def sent(token: str, size: int) -> None:
    """So much of a link's files went out just now: what was handed over, and not what was asked for (api.Guard)."""
    try:
        with db.connect() as c:
            c.execute("""INSERT INTO share_days (share_id, day, sent) SELECT id, current_date, %s FROM shares WHERE token = %s
                         ON CONFLICT (share_id, day) DO UPDATE SET sent = share_days.sent + EXCLUDED.sent""", (size, token))
    except Exception as e:
        log.warning("what a shared link sent wasn't noted: %s", e)


def forget(conn) -> int:
    """What's known of each visit goes when it's older than the owner keeps it. What the link adds up to stays."""
    return conn.execute("DELETE FROM share_visits WHERE at < now() - make_interval(days => %s)", (config.SHARE_VISIT_DAYS,)).rowcount


# ---------------------------------------------------------------- the city, asked of a service (only when turned on)
def _ask(visit: int, address: str) -> None:
    global _asker
    try:
        _asked.put_nowait((visit, address))
    except queue.Full:
        return                                              # a crowd: the country from the list is what's known of these
    with _lock:
        if _asker is None or not _asker.is_alive():
            _asker = threading.Thread(target=_answer, name="link-places", daemon=True)
            _asker.start()


def lookup(address: str) -> tuple[str, str] | None:
    """(country, city) as ipwho.is has it, or None when it doesn't say or can't be reached."""
    try:
        r = requests.get(LOOKUP + address, params={"fields": "success,city,country_code"}, timeout=5, allow_redirects=False)
        said = r.json() if r.status_code == 200 else None
    except (requests.RequestException, ValueError, OSError):
        return None
    if not isinstance(said, dict) or said.get("success") is not True:
        return None
    code, city = said.get("country_code"), said.get("city")
    code = code.upper() if isinstance(code, str) and re.fullmatch(r"[A-Za-z]{2}", code) else ""
    city = re.sub(r"[\x00-\x1f<>]", " ", city).strip()[:80] if isinstance(city, str) else ""
    return (code, city) if code or city else None


def _answer() -> None:
    global _asker
    while True:
        try:
            visit, address = _asked.get(timeout=60)
        except queue.Empty:
            with _lock:                                     # (an address put in just now isn't left waiting for the next visit)
                if _asked.empty():
                    _asker = None
                    return
            continue
        try:
            if config.SHARE_PLACE != "online":              # turned off meanwhile: nothing more is sent
                continue
            place = _known.get(address) or lookup(address)
            if not place:
                continue
            _known[address] = place
            while len(_known) > 500:
                _known.popitem(last=False)
            with db.connect() as c:
                c.execute("UPDATE share_visits SET place = %s, country = coalesce(nullif(%s, ''), country) WHERE id = %s", (place[1], place[0], visit))
        except Exception as e:
            log.info("where a visitor is wasn't found: %s", e)


# ---------------------------------------------------------------- what a link adds up to
def _top(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The most first, and all that doesn't fit in one last row."""
    rows = sorted(rows, key=lambda r: -r["n"])
    if len(rows) <= ROWS:
        return rows
    return rows[:ROWS - 1] + [{"name": "", "n": sum(r["n"] for r in rows[ROWS - 1:]), "rest": True}]


def stats(conn, request, share, hide: str) -> dict[str, Any]:
    """For whoever may see the link (shares.stats). `hide`: what the link itself doesn't show (shares._hide)."""
    sid = share["id"]
    days = conn.execute("""SELECT d::date AS day, coalesce(s.opens, 0) AS opens, coalesce(s.downloads, 0) AS downloads, coalesce(s.sent, 0) AS sent
                           FROM generate_series(current_date - 13, current_date, interval '1 day') d
                           LEFT JOIN share_days s ON s.share_id = %s AND s.day = d::date ORDER BY d""", (sid,)).fetchall()

    def by(cols, kind="open"):
        return conn.execute(f"SELECT {cols}, count(*)::int AS n FROM share_visits WHERE share_id = %s AND kind = %s GROUP BY {cols}", (sid, kind)).fetchall()
    where = [{"name": r["place"], "code": r["country"], "n": r["n"]} for r in by("country, place")]
    files: list[dict[str, Any]] = []
    if share["is_dir"]:
        got = {r["item_id"]: r["n"] for r in by("item_id", "download") if r["item_id"] is not None}
        # A name only of what the link still shows, and whoever asks may see: the rest is counted, and not named
        rows = conn.execute(f"SELECT id, name, path FROM items WHERE id = ANY(%s){hide}{sensitive.sql()}", (list(got),)).fetchall() if got else []
        named = {r["id"]: r["name"] for r in locked.named(conn, request, accounts.visible(rows))
                 if r["path"].startswith(share["path"] + "/")}
        files = _top([{"name": named[i], "n": n} for i, n in got.items() if i in named])
        unnamed = sum(n for i, n in got.items() if i not in named)
        if unnamed:
            if files and files[-1].get("rest"):
                files[-1]["n"] += unnamed
            else:
                files = files[:ROWS - 1] + ([{"name": "", "n": unnamed + sum(f["n"] for f in files[ROWS - 1:]), "rest": True}])
    last = conn.execute("SELECT at, country, place FROM share_visits WHERE share_id = %s AND kind = 'open' ORDER BY at DESC LIMIT 1", (sid,)).fetchone()
    if last:
        last = {"at": last["at"], "code": last["country"], "name": last["place"]}
    elif share["last_used"]:
        last = {"at": share["last_used"], "code": "", "name": ""}
    return {"days": [{"day": str(d["day"]), "opens": d["opens"], "downloads": d["downloads"]} for d in days],
            "sent": int(sum(d["sent"] for d in days)),
            "where": _top(where),
            "came": _top([{"name": r["came"] or "Not said", "n": r["n"]} for r in by("came")]),
            "device": _top([{"name": r["device"] or "Something else", "n": r["n"]} for r in by("device")]),
            "files": files,
            "previews": conn.execute("SELECT coalesce(sum(previews), 0)::int AS n FROM share_days WHERE share_id = %s", (sid,)).fetchone()["n"],
            "last": last, "kept_days": config.SHARE_VISIT_DAYS}

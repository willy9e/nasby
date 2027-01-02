"""Analytics as it's drawn (app/web/src/pages/Analytics.svelte and its network card). What its buttons, its charts under the pointer
and its asking by itself do is in tests/browser/test_analytics.py."""
import html as entities
import re

from web_render import render

GB = 1_000_000_000
_TOTALS = {"files": 0, "bytes": 0}


def answer(index=None, volume=None, **more):
    """What /api/analytics says: nothing counted and nothing measured, unless told"""
    empty = {"totals": _TOTALS, "kinds": [], "exts": [], "folders": [], "subfolders": [], "years": [], "largest": [], "categories": [], "cameras": [],
             "cleanup": {k: _TOTALS for k in ("duplicates", "installers", "big_videos", "old")}, "history": []}
    return {"index": empty | (index or {}), "volume": volume, "running": False, "backup_warn_days": 7, "groups": [],
            "forecast": {"used": None, "total": None, "per_day": None, "days_left": None, "full_on": None, "days": 0, "points": []}, **more}


def volume(**more):
    return {"at": "2026-03-14T12:00:00Z", "seconds": 250, "whole_volume": True, "truncated": False, "disk": {"total": 1000 * GB, "free": 100 * GB, "used": 850 * GB},
            "groups": [{"name": "Your files", "bytes": 850 * GB}], "folders": [], "backups": [], "recycle": 0, "thumb_cache": 0, "files": 0} | more


def page(a):
    return render("app/web/src/pages/Analytics.svelte", {"params": {}, "rest": "", "data": {"a": a, "network": None}})


def words(html):
    return " ".join(entities.unescape(re.sub(r"<[^>]*>", " ", html)).split())


def test_the_disk_says_how_full_it_is():
    html = page(answer(volume=volume()))
    assert 'Used on this NAS' in html and '<div class="hero-n">791.6 GB</div>' in html
    assert '<div class="meter warning" tabindex="0" data-tip="85.0% used">' in html and "Getting full" in html and "Almost full" not in html
    assert re.search(r"Measured .+ ago in 4 min", words(html))
    assert '<button class="sm">Measure again</button>' in html
    full = page(answer(volume=volume(disk={"total": 1000 * GB, "free": 50 * GB, "used": 950 * GB}, whole_volume=False, truncated=True)))
    assert 'class="meter serious"' in full and "Almost full" in full and "Only your Nasby folder is measured." in full and "numbers are a lower bound" in full
    assert "Only your Nasby folder" not in html and "lower bound" not in html


def test_while_its_measured_the_button_waits():
    html = page(answer(volume=volume(), running=True))
    assert "Measuring now…" in html and re.search(r'<button class="sm" disabled(="")?>Measure again</button>', html)
    first = page(answer(running=True))
    assert "Measuring your NAS…" in first and re.search(r'<button class="sm" style="margin-top:8px" disabled(="")?>Measuring…</button>', first)
    assert re.search(r'<button class="sm" style="margin-top:8px">Measure now</button>', page(answer()))


def test_when_it_will_be_full():
    fc = lambda **more: {"used": 1, "total": 2, "per_day": GB, "days_left": 41, "full_on": "2026-04-24", "days": 24, "points": []} | more
    said = words(page(answer(forecast=fc())))
    assert "At this rate the NAS is full in about 41 days (around " in said and "Growing about 953.7 MB a day, over the last 24 daily measurements." in said
    assert "Time to free up space or add a drive" in said
    assert "in about 1 day Growing" in words(page(answer(forecast=fc(days_left=1, full_on=None))))
    calm = words(page(answer(forecast=fc(days_left=None, full_on=None))))
    assert "The NAS isn't filling up noticeably" in calm and "Time to free up" not in calm
    new = words(page(answer(forecast=fc(per_day=None, days_left=None, full_on=None, days=3))))
    assert "When will it be full? Needs two weeks of daily measurements (3 so far)." in new
    assert "card forecast" not in page(answer(forecast=fc(used=None))) and "card forecast" not in page(answer())


def test_backups_are_named_as_text_with_how_old_they_are():
    b = lambda name, status, **more: {"kind": "Time Machine", "name": name, "path": f"/volume1/{name}", "bytes": GB, "files": 1, "last": 1.0, "status": status, **more}
    html = page(answer(volume=volume(backups=[b("Made-up <b>&", "good", snapshots=31), b("Made-up two", "warning"), b("Made-up three", "serious"),
                                              b("Made-up four", None, last=None), b("Made-up two", None)])))
    said = words(html)
    assert "Made-up <b>& Time Machine · 31 backups kept" in said and "<b><b>" not in html and "Made-up &lt;b>&amp;" in html
    for chip, mark, what in (("good", "✓", "Up to date"), ("warning", "!", "Getting old"), ("serious", "✕", "Overdue")):
        assert re.search(rf'<span class="chipst {chip}"><b>{mark}</b>{what} · last \d+ days ago</span>', html), chip
    assert '<span class="small muted">changed never</span>' in html and "older than 7 days are flagged" in said
    assert html.count('<div class="bk">') == 5                                # a path said twice is listed twice
    assert "No backups found on this NAS." in page(answer(volume=volume()))
    assert "Found on the NAS" not in page(answer()) and "No backups found" not in page(answer())


def test_the_numbers_and_where_space_could_be_freed():
    part = lambda bytes_, files: {"bytes": bytes_, "files": files}
    cleanup = {"duplicates": part(2 * GB, 2), "installers": part(3 * GB, 4), "big_videos": part(9 * GB, 1200), "old": part(0, 0)}
    html = page(answer({"totals": part(5 * GB, 1234), "cleanup": cleanup}, volume(recycle=GB)))
    said = words(html)
    assert "Indexed files 1,234 4.7 GB" in said and "Backups – " not in said and "Backups 0 none found" in said
    assert '<a href="#/dupes">2 extra copies</a>' in html and '<a href="#/recycle">See what\'s in it</a>' in html
    # the biggest first, and what there's nothing of isn't listed
    titles = re.findall(r'<div class="bk"><div class="grow" style="min-width:0"><b>([^<]+)</b>', html)
    assert titles == ["Large videos (over 1 GB)", "Installers and disk images", "Duplicate files", "Recycle bin"]
    bare = words(page(answer()))
    assert "Recycle bin – deleted, not yet emptied" in bare and "Backups – none found" in bare and "Where you could free space" not in bare


def test_the_charts_and_their_tables():
    part = lambda n, **more: {"bytes": n * GB, "files": n * 1000, **more}
    index = {"kinds": [part(2, kind="video"), part(1, kind="<i>")], "exts": [part(1, ext=".<b>")], "subfolders": [part(1, path="Made-up/a&b")],
             "years": [part(1, year=2025), part(2, year=2026)], "cameras": [part(1, camera="Madeup Cam", raw=5)],
             "largest": [{"id": 7, "path": "Made-up/<x>.bin", "name": "<x>.bin", "kind": None, "size": GB}, {"id": 8, "path": "top.bin", "name": "top.bin", "kind": None, "size": None}],
             "history": [{"day": "2026-03-01", "used": GB, "total": 2 * GB}, {"day": "2026-03-02", "used": 2 * GB, "total": 2 * GB}]}
    html = page(answer(index))
    # One card for what takes the space and one for how it came to be: each shows the first of its charts, and offers the others
    for title in ("By file type", "Used space over time", "Largest files"):
        assert f"<b>{title}</b>" in html, title
    picks = lambda drawn: re.findall(r'<button(?: class="(on)?")? aria-pressed="(?:true|false)">(\w+)</button>', drawn)
    assert picks(html) == [("on", "Type"), ("", "Folder"), ("", "Extension"), ("", "Camera"), ("on", "Used"), ("", "Age")]
    assert '<a href="#/search?kind=video">Videos</a>' in html and "data-tip=\"Videos: 1.9 GB in 2,000 files\"" in html
    assert "&lt;i>" in html and "<i>" not in html.replace("<i></i>", "")
    assert html.count('<button class="sm ghost">Table</button>') == 2 and html.count("viz-table hidden") == 2
    assert "<th>Type</th><th>Size</th>" in html and '<tr><td>Videos</td><td class="num">1.9 GB</td></tr>' in html
    assert '<a href="javascript:void 0" data-act="open" data-id="7" class="lf-r">' in html
    assert '<span class="muted small"> · Made-up</span>' in html and '<span class="muted small"> · /</span>' in html
    assert '<svg class="line" viewBox="0 0 600 180"' in html and "3/1/2026 to today" in html
    # a chart that has nothing isn't offered, and the next one is shown
    only = lambda *keep: page(answer({k: index[k] for k in keep}))
    folders = only("subfolders", "exts", "cameras")
    assert "<b>Biggest folders</b>" in folders and "In your Nasby folder" in folders and "Made-up/a&amp;b" in folders and picks(folders)[0] == ("on", "Folder")
    assert "Across the whole NAS" in page(answer(volume=volume(folders=[{"path": "Made-up", "bytes": GB, "files": 1}])))
    exts = only("exts", "cameras")
    assert "<b>By file extension</b>" in exts and ".&lt;b>" in exts and "<th>Extension</th><th>Size</th>" in exts
    cameras = only("cameras", "years")
    assert "<b>Cameras</b>" in cameras and 'data-tip="Madeup Cam: 1,000 photos (5 RAW), 953.7 MB"' in cameras and picks(cameras) == [("", "Used"), ("on", "Age")]
    assert "<b>By age</b>" in cameras and 'data-tip="2026: 1.9 GB in 2,000 files"' in cameras
    # without a line to draw yet, the years come first; with neither, the card says when the line starts
    young = page(answer(index | {"history": index["history"][:1]}))
    assert "<b>By age</b>" in young and picks(young)[-2:] == [("", "Used"), ("on", "Age")]
    one = page(answer({"history": index["history"][:1]}))
    assert "Builds up as Nasby measures once a day" in one and "Check back tomorrow" in one and "<svg class=\"line\"" not in one
    assert "By age" not in one and "<b>Cameras</b>" not in one and picks(one) == [] and "hbars" not in one


def test_each_row_is_a_wide_card_and_a_narrow_one_and_a_card_alone_takes_the_row():
    part = lambda bytes_, files, **more: {"bytes": bytes_, "files": files, **more}
    index = {"cleanup": {k: part(GB, 1) for k in ("duplicates", "installers", "big_videos", "old")}, "kinds": [part(GB, 1, kind="video")]}
    cells = lambda drawn: re.findall(r'<div class="vcell (\w+)">', drawn)
    assert cells(page(answer(index, volume()))) == ["wide", "slim"] * 3
    # nothing to free and nothing counted, and no backups before the NAS is measured
    assert cells(page(answer())) == ["full"] * 3
    # the numbers stand in the card of the space used, also while it's measured for the first time
    for drawn in (page(answer(index, volume())), page(answer())):
        assert drawn.count('<div class="stats two inhero"><div class="stat">') == 1 and "card stat" not in drawn


def test_the_network_card_waits_and_says_why_it_has_nothing():
    card = lambda **shown: render("app/web/src/pages/AnalyticsNetwork.svelte", {"shown": {"range": "week", "found": None, "why": "", **shown}})
    assert words(card()) == "Network Loading…"
    assert words(card(why="The owner <b>said no")) == "Network The owner <b>said no" and "<b>said" not in card(why="The owner <b>said no")
    assert "Loading…" in page(answer())                              # on the page too, until its numbers come


def test_the_network_card_says_what_was_sent_and_received():
    nothing = {"range": "week", "since": None, "sent": 0, "received": 0, "reasons": [], "places": {"home": 0, "outside": 0}, "points": []}
    card = lambda found, range_="week": render("app/web/src/pages/AnalyticsNetwork.svelte", {"shown": {"range": range_, "found": found, "why": ""}})
    new = card(nothing)
    assert "Builds up from now: Nasby started counting today." in new and 'role="group"' not in new and "Table" not in new
    found = nothing | {"since": "2026-01-02", "sent": 3 * GB, "received": GB, "places": {"home": 4 * GB, "outside": 0},
                       "reasons": [{"key": "stream", "label": "Videos <and> music", "sent": 3 * GB, "received": 0}, {"key": "upload", "label": "Uploads", "sent": 0, "received": GB},
                                   {"key": "cloud", "label": "Cloud copies", "sent": 0, "received": 0}],
                       "points": [{"t": "2026-03-13T00:00:00-05:00", "by": {}}, {"t": "2026-03-14T00:00:00-05:00", "by": {"stream": 3 * GB, "upload": GB}}]}
    html = card(found)
    said = words(html)
    assert "Sent 2.8 GB Received 953.7 MB" in said and "Videos <and> music 2.8 GB Uploads 953.7 MB" in said and "Cloud copies" not in said
    assert re.findall(r'<button data-v="(\w+)"(?: class="(\w*)")? aria-pressed="(\w+)">', html) == [("day", "", "false"), ("week", "on", "true"), ("month", "", "false"), ("year", "", "false")]
    assert '<div class="net-now" id="netnow">—</div>' in html
    assert 'data-tip="Mar 14, 2026: 3.7 GB · Videos &lt;and> music 2.8 GB, Uploads 953.7 MB"' in html
    assert '<i class="n-stream" style="flex-grow:0.75"></i>' in html
    assert '<i class="n-home"' in html and '<i class="n-outside"' not in html and "At home 3.7 GB Outside 0 B" in said
    assert "<th>Day</th>" in html and "<th>Total</th>" in html and "since Jan 2, 2026." in said
    quiet = card(found | {"reasons": [], "points": []}, "day")
    assert "net-legend" not in quiet and "Table" not in quiet and "Counts what Nasby itself sends" in quiet

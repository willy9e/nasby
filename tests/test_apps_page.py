"""The Apps page as it's drawn (app/web/src/pages/Apps.svelte). What its buttons do, and the log, are in tests/browser/test_apps.py."""
import re

from web_render import render


def _app(name, **more):
    return {"name": name, "image": f"example/{name}:1", "state": "running", "health": None, "up_since": None, "up_seconds": None, "restarts": 0, "exit_code": None,
            "project": "made-up", "service": "", "ports": [], "cpu": None, "mem": None, "mem_pct": None, "update": False, "built_here": False, "can_restart": True, **more}


def page(apps, **more):
    data = {"online": True, "apps": apps, "checked": None, "updates_checked": None, "problems": [], "updates": [], **more}
    return render("app/web/src/pages/Apps.svelte", {"params": {}, "rest": "", "data": data})


def _rows(html):
    """{name: its row}"""
    return {m[1]: m[0] for m in re.finditer(r"<tr><td><b>([^<]*)</b>.*?</tr>", html, re.S)}


def test_each_state_is_said_in_words():
    states = {"fine": ({}, "chip", "Running"), "sick": ({"health": "unhealthy"}, "chip due over", "Unhealthy"), "young": ({"health": "starting"}, "chip due soon", "Starting"),
              "loop": ({"state": "restarting"}, "chip due over", "Restarting over and over"), "done": ({"state": "exited", "exit_code": 0}, "chip lock", "Stopped"),
              "broke": ({"state": "exited", "exit_code": 137}, "chip due over", "Stopped (error 137)"), "odd": ({"state": "paused <b>"}, "chip lock", "paused &lt;b>")}
    rows = _rows(page([_app(name, **how) for name, (how, _, _) in states.items()]))
    assert rows.keys() == states.keys()
    for name, (_, look, said) in states.items():
        assert f'<span class="{look}">{said}</span>' in rows[name], name
        assert "Update</span>" not in rows[name]


def test_a_row_says_what_it_is_and_uses():
    html = page([_app("madeup-1", service="web", image="example/web@sha256:0123abc", up_seconds=30, restarts=1, cpu=1.25, mem="3.953MiB", update=True, ports=["8080→80", "53→53"]),
                 _app("big", up_seconds=7200, restarts=7, mem="1.5GiB", can_restart=False), _app("small", up_seconds=864000, mem="812KiB", cpu=0.0), _app("plain")])
    rows = _rows(html)
    web, big, small, plain = rows["web"], rows["big"], rows["small"], rows["plain"]
    assert '<div class="small muted ellip" title="example/web@sha256:0123abc">example/web</div>' in web
    assert '<span class="chip">Running</span> <span class="chip due soon" title="A newer image is published for this tag">Update</span>' in web
    assert "1 min" in web and '<div class="muted">1 restart</div>' in web and ">1.3%<" in web
    assert ">4 MB<" in web and ">1.5 GB<" in big and ">under 1 MB<" in small and ">0.0%<" in small
    assert "2 h" in big and '<div class="err">7 restarts</div>' in big and "10 days" in small
    links = re.findall(r'<a href="[^"]*:(\d+)" target="_blank" rel="noopener">(\d+)</a>', web)
    assert links == [("8080", "8080"), ("53", "53")] and "</a> <a " in web
    assert web.count("<button") == 2 and ">Restart</button>" in web and big.count("<button") == 1 and "Restart<" not in big
    assert "<a " not in plain and "restart" not in plain and "%" not in plain


def test_what_needs_a_look_is_said_above_the_lists():
    html = page([_app("one", project="first"), _app("two", project=""), _app("three", project="first")], problems=["two", "x<y"], updates=["one"],
                checked="2026-03-14T15:08:00Z", updates_checked="2026-03-14T04:00:00Z")
    assert '<h2 style="margin:0">Apps</h2><span class="muted small">3 containers on this NAS</span>' in html and '<span class="lword">Refresh</span>' in html
    assert '<div class="card small"><b class="err">Needs a look:</b> two, x&lt;y</div>' in html
    assert "<b>Newer images published:</b> one. Update them" in html and "Nasby updates itself in Settings → Updates." in html
    # by compose project, and what has none is Other
    assert re.findall(r'<div class="card"><b>([^<]*)</b><div class="tablewrap">', html) == ["first", "Other"]
    assert list(_rows(html)) == ["one", "three", "two"]
    foot = re.search(r'<p class="muted small">(.*?)</p>', html, re.S)[1]
    assert foot.startswith("Read ") and ". Image updates checked " in foot and "Refreshed every minute" in foot
    assert "updater service" not in html and "No containers reported yet" not in html and '<div id="applog"></div>' in html


def test_none_yet_and_no_updater():
    waiting = page([])
    assert "No containers reported yet. Give it a minute." in waiting and "updater service" not in waiting and "<table" not in waiting
    assert "Needs a look" not in waiting and "Newer images published:" not in waiting
    assert re.search(r'<p class="muted small">Refreshed every minute;', waiting)
    off = page([], online=False)
    assert "Nasby's updater service isn't running" in off.replace("&#39;", "'") and "No containers reported yet" not in off

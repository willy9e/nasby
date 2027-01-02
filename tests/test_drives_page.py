"""The page of one drive as it's drawn (app/web/src/pages/Drives.svelte). What its buttons do is in tests/browser/test_drives.py."""
import re
from datetime import date, timedelta

from web_render import render

READ = {"temp": 35, "hours": 8736, "reallocated": 64, "pending": 0, "uncorrectable": None, "crc": None, "wear": None, "media_errors": None, "written": 2048}


def _day(ago, **more):
    return {"day": (date.today() - timedelta(days=ago)).isoformat(), "temp": 30 + ago % 7, "hours": None, "reallocated": None, "pending": None, "uncorrectable": None, "wear": None,
            "written": None, **more}


def page(**more):
    d = {"name": "Made-up <b>Disk", "key": "MADEUP-1", "device": "/dev/sda", "type": "ATA", "serial": "UP-1", "size": 2048, "temp": 35, "hours": 8736, "usb": False, "status": "ok",
         "notes": [], "advice": "Nothing to do.", "facts": [{"label": "Model", "value": "Made-up <i>model"}], "readings": READ, "previous": None, "temp_min": 15, "temp_max": 52,
         "power_cycles": 1210, "unsafe_shutdowns": None, "errors_logged": None, "issues": [], "attributes": [], "nvme": [], "tests": [], "can_test": True, "history": [],
         "checked": "2026-03-14T15:00:00Z", "test_running": False, **more}
    return render("app/web/src/pages/Drives.svelte", {"params": {}, "rest": "MADEUP-1", "data": d}, {"owner": True, "admin": True})


def _words(html):
    return re.sub(r"<[^>]*>", " ", html)


def test_the_top_says_which_drive_and_how_it_is():
    html = page()
    assert '<a href="#/status" class="small">‹ Status</a>' in html
    assert '<h2 style="margin:0">Made-up &lt;b>Disk</h2><span class="chip ">Healthy</span><span class="muted">/dev/sda · 2.0 KB</span>' in html      # a drive's name is text
    assert "<b>" not in html.split("dnums")[0]                                  # nothing is wrong, so nothing is said in bold
    assert "Made-up &lt;i>model" in html and "<i>" not in html
    for status, chip in (("warn", '<span class="chip due soon">Needs attention</span>'), ("fail", '<span class="chip due over">Failing</span>'), ("unknown", '<span class="chip lock">No health data</span>')):
        bad = page(status=status, notes=["One", "Two"])
        assert chip in bad and "<b>One · Two</b><br" in bad and ('class="card note bad"' in bad) is (status == "fail")


def test_the_numbers_are_the_ones_there_are():
    html = page()
    assert [re.sub(r"\s+", " ", _words(x)).strip() for x in re.findall(r'<div class="card"><div class="muted small">(.*?</b>)</div>', html)] == [
        "Temperature 35°C (15–52°C over its life)", "Powered on 364 days", "Power cycles 1,210", "Written over its life 2.0 KB", "Errors it has logged 0"]
    html = page(readings={**READ, "temp": None, "hours": 24 * 365 * 2, "written": None, "wear": 7}, power_cycles=None, unsafe_shutdowns=2, errors_logged=1234)
    words = re.sub(r"\s+", " ", _words(html))
    for said in ("Temperature – ", "Powered on 2.0 years", "Power cycles – ", "Written over its life – ", "Rated life used 7%", "Power lost without shutting down 2", "Errors it has logged 1,234"):
        assert said in words, said
    assert "over its life)" not in html and "Rated life used" not in page()


def test_what_to_look_at_says_how_it_changed():
    issue = lambda name, value: {"name": name, "value": value, "what": f"What {value} means", "was": None}
    history = [_day(40, reallocated=1, pending=9), _day(20, reallocated=40, pending=2), _day(0, reallocated=1064, pending=2)]
    html = page(issues=[issue("Reallocated sectors", "1064"), issue("Sectors waiting to be reallocated", "2"), issue("Cable errors (CRC)", "7")], history=history)
    assert "Reallocated sectors: 1064" in html and "What 7 means" in html
    # of the last 30 days: the day 40 days ago doesn't count
    chips = re.findall(r'<span class="(chip due over|chip)">((?:up|no change) [^<]*?)since [^<]*</span>', html)
    assert chips == [("chip due over", "up 1,024 "), ("chip", "no change ")]
    one_day = page(issues=[issue("Reallocated sectors", "64")], history=[_day(0, reallocated=64)])
    assert "since" not in _words(one_day) and "What to look at" in one_day and "What to look at" not in page()


def test_a_chart_for_each_reading_that_ever_was_something():
    assert "Nasby starts keeping this drive" in page(history=[_day(1)]) and "<svg" not in page(history=[_day(1)])
    html = page(history=[_day(2, reallocated=0, pending=0), _day(1, reallocated=0, pending=3, wear=0), _day(0, reallocated=0, pending=3, wear=2)])
    assert "Nasby starts keeping" not in html
    assert re.findall(r'aria-label="([^"]*) over time"', html) == ["Temperature", "Sectors waiting to be reallocated", "Rated life used"]
    assert "– now · 30°C to 32°C" in html and "– now · 0% to 2%" in html
    assert '<polyline points="0.0,64.0 260.0,6.0 520.0,6.0"' in html


def test_the_self_tests():
    html = page()
    assert '<button class="sm">Run a short self-test</button>' in html and "No tests on record." in html
    running = page(test_running=True)
    assert re.search(r'<button class="sm" disabled(="")?>Testing…</button>', running)
    assert "<button" not in page(can_test=False)
    html = page(tests=[{"kind": "Short", "result": "Read <failure>", "passed": False, "hours": 48}, {"kind": "Long", "result": "Aborted", "passed": None, "hours": None}])
    assert '<td>Short</td><td class="err">Read &lt;failure></td><td class="num">2 days</td>' in html and "No tests on record." not in html
    assert re.search(r'<td>Long</td><td( class="")?>Aborted</td><td class="num"></td>', html)


def test_every_reading_in_the_form_the_drive_gives_it():
    assert "<details" not in page()
    a = {"id": 5, "name": "Made-up reading", "value": 100, "worst": 98, "thresh": None, "raw": "64", "failing": False, "watch": True}
    ata = page(attributes=[a, {**a, "id": None, "failing": True}])
    assert '<details class="card proprep">' in ata and 'class="small dattr"' in ata and " open" not in ata.split("<details")[1].split(">")[0]
    assert '<tr class="warnt"><td>5</td><td>Made-up reading</td><td class="num">100</td><td class="num">98</td><td class="num"></td><td class="num">64</td></tr>' in ata
    assert '<tr class="err"><td></td>' in ata
    nvme = page(nvme=[{"name": "Data units written", "raw": "2000"}])
    assert '<td class="muted" style="padding-right:16px">Data units written</td><td class="num">2000</td>' in nvme and "dattr" not in nvme


def test_when_it_was_read_and_reading_it_now():
    html = page()
    assert "Read Mar 14, 2026 3:00 PM. Read once an hour; <a href=\"javascript:void 0\" data-act=\"healthNow\">read it now</a>." in html
    assert '<p class="small muted">Read once an hour; <a' in page(checked=None)

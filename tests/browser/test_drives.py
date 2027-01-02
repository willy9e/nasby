"""One drive's page, used as somebody uses it."""
import contextlib

import pytest

from . import made_up_drive

KEY, OTHER = made_up_drive.KEY, "MADEUP-2"
TEST, CHECK = f"/api/drives/{KEY}/test", "/api/drives/check"


@pytest.fixture(autouse=True)
def _a_drive(nas):
    made_up_drive.put(nas)


def _button(page):
    return page.locator("#view .proprep button.sm")


def _answers(page, nas, path, status=200, body=None):
    """What's pressed on the page is answered here, and noted: the trial NAS has no health container to hand it to"""
    asked = []
    page.route(nas.base + path, lambda r: (asked.append(r.request.method), r.fulfill(status=status, json=body or {"ok": True})))
    return asked


def _saying(drive):
    return lambda r: r.fulfill(json=drive)


def _two_drives(page, nas):
    real = nas.call("GET", f"/api/drives/{KEY}", cookie=nas.cookies["owner"])[0]
    for key, name in ((KEY, "Made-up first"), (OTHER, "Made-up second")):
        page.route(nas.base + f"/api/drives/{key}", _saying({**real, "key": key, "name": name}))


def test_its_row_on_status_leads_to_it(sign_in):
    tab = sign_in("owner", "status")
    tab.page.locator("#view a.it.drive", has_text="Made-up Disk 1000").click()
    tab.page.locator("#view h2", has_text="Made-up Disk 1000").wait_for()
    tab.quiet()
    assert tab.at() == f"drives/{KEY}" and tab.page.title() == "Drive · Nasby" and "Reallocated sectors: 64" in tab.page.locator("#view").inner_text()


def test_without_a_drive_it_goes_to_the_list_of_them(sign_in):
    """And what was there stays to be seen until Status has its answers: nothing empty is drawn in between."""
    tab = sign_in("owner", "rules")
    with tab.hold("/api/stats") as held:
        tab.page.evaluate("() => { location.hash = '#/drives'; }")
        tab.page.wait_for_timeout(200)
        assert tab.at() == "status" and len(held) == 1
        assert tab.page.locator("#view h2", has_text="Rules").count() == 1
    tab.page.locator("#view a.it.drive").wait_for()
    tab.quiet()
    assert [r.url for r in tab.answers if "/api/drives/" in r.url] == []


def test_without_a_drive_from_a_drives_page(sign_in):
    tab = sign_in("owner", f"drives/{KEY}")
    tab.peek("drives")
    tab.page.locator("#view a.it.drive").wait_for()
    assert tab.at() == "status"


def test_a_self_test_is_asked_for_once(nas, sign_in):
    tab = sign_in("owner", f"drives/{KEY}")
    asked = _answers(tab.page, nas, TEST)
    _button(tab.page).click()
    tab.page.locator(".toast", has_text="Self-test started. The result shows here in a few minutes.").wait_for()
    assert asked == ["POST"] and _button(tab.page).inner_text() == "Testing…" and _button(tab.page).is_disabled()


def test_a_self_test_thats_refused_says_why_and_can_be_asked_for_again(nas, sign_in):
    tab = sign_in("owner", f"drives/{KEY}")
    asked = _answers(tab.page, nas, TEST, 409, {"detail": "Made-up refusal"})
    _button(tab.page).click()
    tab.page.locator(".toast", has_text="Made-up refusal").wait_for()
    tab.quiet()
    assert asked == ["POST"] and _button(tab.page).inner_text() == "Run a short self-test" and _button(tab.page).is_enabled()
    assert [w for w in tab.wrong if "409" not in w] == []
    tab.wrong.clear()


def test_a_late_answer_says_nothing_about_another_drive(nas, sign_in):
    """The same component draws the next drive: its button isn't the one that was pressed."""
    tab = sign_in("owner")
    _two_drives(tab.page, nas)
    tab.go(f"drives/{KEY}")
    held = []
    tab.page.route(nas.base + TEST, held.append)
    with contextlib.suppress(AssertionError):           # (the POST is still out: that's the point)
        _button(tab.page).click()
    tab.page.wait_for_timeout(100)
    tab.page.evaluate("hash => { location.hash = hash; }", f"#/drives/{OTHER}")
    tab.page.locator("#view h2", has_text="Made-up second").wait_for()
    held[0].fulfill(json={"ok": True})
    tab.page.locator(".toast", has_text="Self-test started").wait_for()
    tab.quiet()
    assert _button(tab.page).inner_text() == "Run a short self-test" and _button(tab.page).is_enabled()


def test_another_drive_starts_anew(nas, sign_in):
    """Its readings are folded, and its self-test wasn't asked for, whatever was done on the one before."""
    tab = sign_in("owner")
    _two_drives(tab.page, nas)
    tab.go(f"drives/{KEY}")
    _answers(tab.page, nas, TEST)
    _button(tab.page).click()
    tab.page.locator(".toast", has_text="Self-test started").wait_for()
    tab.page.locator("#view summary").click()
    assert tab.page.locator("#view details[open] .dattr").count() == 1 and _button(tab.page).is_disabled()
    tab.peek(f"drives/{OTHER}")
    tab.page.locator("#view h2", has_text="Made-up second").wait_for()
    assert tab.page.locator("#view details").count() == 1 and tab.page.locator("#view details[open]").count() == 0
    assert _button(tab.page).inner_text() == "Run a short self-test" and _button(tab.page).is_enabled()


def test_read_it_now_asks_for_the_drives_to_be_read_and_stays(nas, sign_in):
    tab = sign_in("owner", f"drives/{KEY}")
    asked = _answers(tab.page, nas, CHECK)
    tab.page.locator("#view a", has_text="read it now").click()
    tab.page.locator(".toast", has_text="Reading the drives. This takes up to a minute.").wait_for()
    assert asked == ["POST"] and tab.at() == f"drives/{KEY}"


def test_only_who_runs_nasby_opens_it(sign_in):
    tab = sign_in("editor", "rules")
    tab.peek(f"drives/{KEY}")
    assert tab.at() == "home" and [r.url for r in tab.answers if "/api/drives" in r.url] == []

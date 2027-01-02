"""Settings → Devices on the web page: what it asks the NAS for and what it says (the addresses themselves: test_tv_*.py)."""
import pathlib

SRC = pathlib.Path(__file__).resolve().parents[1] / "app/web/src"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_devices_asks_the_nas_for_tvs_and_approves_and_removes_them():
    page = _src("devices.ts")
    for address in ('"/api/tvs"', '"/api/tvs/approve"', '"/api/tvs/accounts/approve"', '`/api/tvs/${', '/accounts/${'):
        assert address in page, address
    assert 'parts.includes("devices")) loads.push(loadDevices())' in _src("settings.ts")
    assert 'part("devices", devicesHTML())' in _src("accounts-page.ts")          # whoever has no Settings finds it on their own page


def test_devices_says_what_the_design_says():
    page = _src("devices.ts")
    for said in ("No Apple TV yet. Open Nasby on an Apple TV to get a code.", "No such code. Codes work for 10 minutes.",
                 "Enter the code shown on the TV", "Add an Apple TV", "Add my account to an Apple TV",
                 "is approved. Add an account on the TV to start watching.", "Everyone watching on it is signed out."):
        assert said in page, said


def test_a_tv_just_approved_is_looked_for_until_it_is_listed():
    """The NAS lists a TV once the TV has fetched its key: read once, right after the approval, the list didn't have it."""
    assert "await appear(approved)" in _src("devices.ts")


def test_an_answer_with_nothing_in_it_isnt_read_as_a_failure():
    """Removing a TV answers 204: read as JSON, the page said it had failed when the TV was gone."""
    assert "if (r.status === 204) return undefined as T;" in _src("dom.ts")


def test_signing_everybody_else_out_says_that_the_tvs_are_emptied():
    assert "takes every account off every Apple TV" in _src("settings.ts")
    assert "Every account is also taken off every Apple TV." in _src("security.ts")


def test_making_an_account_offers_one_for_a_tv():
    page = _src("accounts-page.ts")
    assert 'data-act="acTv"' in page and "For a TV" in page
    chosen = page[page.index("  acTv: "):page.index("  acAll: ")]
    assert 'd.level = "viewer"' in chosen and "d.all = false" in chosen and "pickFolder" in chosen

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


def test_a_code_typed_under_the_wrong_choice_switches_the_choice_and_waits():
    page = _src("devices.ts")
    server = (SRC.parents[1] / "nasby/tv.py").read_text(encoding="utf-8")
    for said in ("That code adds an account to an Apple TV", "That code is for a new Apple TV"):
        assert f'"{said}"' in page and f'"{said}"' in server, said
    assert "Choose whose, then press Add." in page and "Give it a name, then press Add." in page
    assert page.count("add(f") == 2          # the function itself and the press of Add: a wrong choice sends nothing again


def test_a_refresh_leaves_whats_half_typed_and_says_what_to_do_next():
    page = _src("devices.ts")
    again = page[page.index("async function again"):page.index("async function appear")]
    assert "outerHTML" not in again and '$(".tvrows", box).innerHTML' in again
    assert "It's approved. It shows here once the TV has connected." in page
    assert "Ask whoever runs Nasby to approve it." in page
    assert "u.id !== S.cfg.me?.id" in page


def test_an_answer_with_nothing_in_it_isnt_read_as_a_failure():
    """Removing a TV answers 204: read as JSON, the page said it had failed when the TV was gone."""
    assert "if (r.status === 204) return undefined as T;" in _src("dom.ts")


def test_whatever_says_it_signs_out_says_that_it_reaches_apple_tvs():
    assert "takes every account off every Apple TV" in _src("settings.ts")
    security, accounts = _src("security.ts"), _src("accounts-page.ts")
    assert "Every account is also taken off every Apple TV." in security
    assert "Every browser is signed out and every account taken off Apple TVs after a reset" in security
    for said in ("Every other browser is signed out, other people's too, and all accounts come off Apple TVs.",
                 "Your other browsers are signed out, and your account comes off Apple TVs.",
                 "Password changed. Every other browser is signed out, and Apple TVs are emptied.",
                 "Password changed. Your other browsers are signed out, and you're off Apple TVs.",
                 "This also takes your account off Apple TVs.",
                 "They're signed out everywhere, Apple TVs too, and sign in with the new one.",
                 "That takes them off Apple TVs too. They can sign in again.",
                 "They're signed out and taken off Apple TVs, and links they made",
                 "They're signed out everywhere, Apple TVs too, and the links they made stop working."):
        assert said in accounts, said


def test_making_an_account_offers_one_for_a_tv():
    page = _src("accounts-page.ts")
    assert 'data-act="acTv"' in page and "For a TV" in page
    chosen = page[page.index("  acTv: "):page.index("  acAll: ")]
    assert 'd.level = "viewer"' in chosen and "d.all = false" in chosen and "chooseFolder()" in chosen
    assert "acPick: () => chooseFolder()," in page          # the top folder is explained the same for both

"""Scan, used as somebody uses it: photos go in, their corners are set, one PDF comes out."""
import io

import pytest

NO_ANSWER = "The NAS didn't answer. Check the connection and try again."


def _photo():
    """A made-up photo: a sheet on a dark table, 600 by 800"""
    from PIL import Image, ImageDraw
    sheet = Image.new("RGB", (600, 800), (52, 46, 40))
    ImageDraw.Draw(sheet).polygon([(60, 64), (540, 80), (528, 736), (72, 720)], fill=(236, 234, 228))
    jpg = io.BytesIO()
    sheet.save(jpg, "JPEG", quality=90)
    return jpg.getvalue()


def _files(n):
    return [{"name": f"photo-{i}.jpg", "mimeType": "image/jpeg", "buffer": _photo()} for i in range(1, n + 1)]


def _pick(page, files):
    page.locator("#scanPick").set_input_files(files)


def _thumbs(page):
    return page.locator("#view .scanstrip button")


def _button(page, name):
    return page.locator("#view button", has_text=name)


def _shown(page):
    """Which page of the scan is on the screen"""
    return page.locator("#view .scanstage img").get_attribute("alt")


def _empty(page):
    page.locator("#view .scanempty").wait_for()
    assert page.locator("#view .scanstrip, #scanName").count() == 0


@pytest.fixture
def options(nas):
    """options({...}) sets the owner's options for a test; what Scan's were is set again afterwards"""
    def put(which):
        nas.call("PUT", "/api/prefs", which, nas.cookies["owner"])
    yield put
    put({"scan.color": "color", "scan.multipage": True, "scan.name": ""})


def test_photos_become_pages_and_one_pdf(sign_in):
    tab = sign_in("owner", "scan")
    page = tab.page
    for name, box in (("Take a photo", "scanCam"), ("Choose photos", "scanPick")):
        with page.expect_file_chooser() as asked:
            _button(page, name).click()
        assert asked.value.element.get_attribute("id") == box
    _pick(page, _files(3))
    _thumbs(page).nth(2).wait_for()
    tab.quiet()
    assert [b.get_attribute("class") for b in _thumbs(page).all()][2] == "on" and _shown(page) == "Page 3"
    assert "3 pages" in page.locator("#view .scansave").inner_text()
    with page.expect_file_chooser() as asked:
        _button(page, "Add a page").click()
    assert asked.value.element.get_attribute("id") == "scanCam"
    photo = page.query_selector("#view .scanstage img")
    _thumbs(page).first.click()
    assert _shown(page) == "Page 1"
    assert not photo.evaluate("el => el.isConnected")                      # not the other page's photo under these corners while its own comes
    _button(page, "Turn").click()
    _button(page, "Turn").click()
    assert "rotate(180deg)" in _thumbs(page).first.locator("img").get_attribute("style")
    assert page.locator(".toast", has_text="Turned to 180°").count() == 1
    _button(page, "Remove page").click()
    assert _thumbs(page).count() == 2 and _shown(page) == "Page 1" and "2 pages" in page.locator("#view .scansave").inner_text()
    _thumbs(page).nth(1).click()
    _button(page, "Turn").click()
    page.locator("#scanName").fill("  Made-up lease  ")
    page.locator("#scanColor").select_option("bw")
    with page.expect_request("**/api/capture/save") as sent:
        _button(page, "Save PDF").click()
    body = sent.value.post_data_json
    assert (body["name"], body["look"], body["review"], "folder" in body) == ("Made-up lease", "bw", True, False)
    assert [p["rotate"] for p in body["pages"]] == [0, 90] and all(len(p["corners"]) == 4 for p in body["pages"])
    page.locator(".toast", has_text="Saved 2 pages to Inbox/Made-up lease").wait_for()
    _empty(page)
    # the next one starts with nothing typed and the look the options give
    _pick(page, _files(1))
    _thumbs(page).first.wait_for()
    assert page.locator("#scanName").input_value() == "" and page.locator("#scanColor").input_value() == "color"
    _button(page, "Remove page").click()
    _empty(page)


def test_corners_follow_the_pointer_and_the_arrow_keys(sign_in):
    """Only the outline and the corner move along: the photo isn't asked for again, and a press keeps its place"""
    tab = sign_in("owner", "scan")
    page = tab.page
    _pick(page, _files(1))
    circle = page.locator("#scansvg circle").first
    circle.wait_for()
    tab.quiet()
    points = lambda: [tuple(float(n) for n in p.split(",")) for p in page.locator("#scansvg polygon").get_attribute("points").split()]
    at = lambda: (float(circle.get_attribute("cx")), float(circle.get_attribute("cy")))
    photo, was, asked = page.query_selector("#view .scanstage img"), points(), len(tab.answers)
    assert len(was) == 4 and at() == was[0]
    box = circle.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 40, y + 30, steps=4)
    page.mouse.up()
    dragged = points()
    assert dragged[0][0] > was[0][0] and dragged[0][1] > was[0][1] and dragged[1:] == was[1:] and at() == dragged[0]
    page.mouse.move(x + 90, y + 90)                                       # let go: it stays where it is
    assert points() == dragged
    circle.focus()
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Shift+ArrowDown")
    assert at() == pytest.approx((dragged[0][0] + 0.005 * 600, dragged[0][1] + 0.02 * 800))
    for _ in range(40):
        page.keyboard.press("Shift+ArrowLeft")
    assert at()[0] == 0 and page.evaluate("() => document.activeElement.getAttribute('aria-label')") == "Corner 1"        # never off the photo
    assert photo.evaluate("el => el === document.querySelector('#view .scanstage img')") and len(tab.answers) == asked
    with page.expect_request("**/api/capture/save") as sent:
        _button(page, "Save PDF").click()
    first = sent.value.post_data_json["pages"][0]["corners"][0]
    assert first == pytest.approx([0, (dragged[0][1] + 16) / 800])                  # and that's what the PDF is cut by
    _empty(page)


def test_the_scan_stays_while_other_pages_are_open_and_the_look_follows_the_options(sign_in, options):
    tab = sign_in("owner", "scan")
    page, name, look = tab.page, tab.page.locator("#scanName"), tab.page.locator("#scanColor")

    def option(value):
        page.locator("#view .pdots").click()
        page.locator(".popmenu [role=menuitem]", has_text="Options").click()
        page.locator('.optpop [data-pref="scan.color"]').select_option(value)
        tab.quiet(800)
        page.locator(".optpop button.x").click()

    _pick(page, _files(2))
    _thumbs(page).nth(1).wait_for()
    _thumbs(page).first.click()
    name.fill("Kept name")
    tab.go("rules")
    tab.go("scan")
    assert _thumbs(page).count() == 2 and _shown(page) == "Page 1" and name.input_value() == "Kept name" and look.input_value() == "color"
    option("gray")
    assert look.input_value() == "gray" and name.input_value() == "Kept name"      # a look nobody chose is the options' one
    look.select_option("bw")
    option("color")
    assert look.input_value() == "bw"                                              # one chosen by hand stays
    tab.go("rules")
    tab.go("scan")
    assert look.input_value() == "bw" and _thumbs(page).count() == 2
    # kept as it's typed, before any `change`: Firefox and WebKit send none when the page is left with the box still in use
    name.evaluate("el => { el.value = 'Typed only'; el.dispatchEvent(new Event('input', { bubbles: true })); }")
    tab.go("rules")
    tab.go("scan")
    assert name.input_value() == "Typed only"


def test_a_name_with_the_date_has_the_day_its_box_is_drawn(sign_in, options):
    options({"scan.name": "{date} Made-up scan"})
    tab = sign_in("owner", "scan")
    page = tab.page
    page.clock.set_fixed_time("2026-03-14T15:09:00Z")
    _pick(page, _files(1))
    _thumbs(page).first.wait_for()
    assert page.locator("#scanName").input_value() == "2026-03-14 Made-up scan"
    page.clock.set_fixed_time("2026-03-20T15:09:00Z")
    tab.go("rules")
    tab.go("scan")
    assert page.locator("#scanName").input_value() == "2026-03-20 Made-up scan"
    with page.expect_request("**/api/capture/save") as sent:
        _button(page, "Save PDF").click()
    assert sent.value.post_data_json["name"] == "2026-03-20 Made-up scan"
    _empty(page)


def test_with_that_option_each_photo_is_saved_right_away(sign_in, options):
    options({"scan.multipage": False})
    tab = sign_in("owner", "scan")
    page = tab.page
    with page.expect_request("**/api/capture/save") as sent:
        _pick(page, _files(1))
    assert len(sent.value.post_data_json["pages"]) == 1
    page.locator(".toast", has_text="Saved 1 page to Inbox/").wait_for()
    _empty(page)


def test_what_was_read_before_the_connection_broke_is_shown(nas, sign_in):
    """Unseen, those photos would be picked again, and be in the PDF twice"""
    tab = sign_in("owner", "scan")
    page, sent = tab.page, []

    def second_one_breaks(route):
        sent.append(route)
        route.continue_() if len(sent) == 1 else route.abort()
    page.route(nas.base + "/api/capture/page", second_one_breaks)
    _pick(page, _files(3))
    page.locator(".toast", has_text=NO_ANSWER).wait_for()
    _thumbs(page).first.wait_for()
    tab.quiet()
    assert _thumbs(page).count() == 1 and len(sent) == 2
    assert tab.wrong and all("/api/capture/page" in w or "ERR_FAILED" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()
    page.unroute(nas.base + "/api/capture/page")
    _button(page, "Remove page").click()
    _empty(page)


def test_a_photo_that_cant_be_read_is_said_and_the_others_are_read(sign_in):
    tab = sign_in("owner", "scan")
    page = tab.page
    _pick(page, [{"name": "not-a-photo.jpg", "mimeType": "image/jpeg", "buffer": b"made up"}, *_files(1)])
    page.locator(".toast", has_text="That isn't a photo Nasby can read").wait_for()
    _thumbs(page).first.wait_for()
    tab.quiet()
    assert _thumbs(page).count() == 1
    assert tab.wrong and all("400" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()
    _button(page, "Remove page").click()
    _empty(page)


def test_photos_are_shown_once_all_are_read_also_in_a_page_opened_since(nas, sign_in):
    tab = sign_in("owner", "scan")
    page, sent = tab.page, []

    def second_one_waits(route):
        sent.append(route)
        if len(sent) == 1:
            route.continue_()
        else:
            tab.held.append(route)
    page.route(nas.base + "/api/capture/page", second_one_waits)
    _pick(page, _files(2))
    while len(sent) < 2:
        page.wait_for_timeout(25)
    page.wait_for_timeout(200)
    assert page.locator("#view .scanempty").count() == 1                   # the first is read: it's shown along with the second
    tab.go("rules")
    tab.go("scan")
    assert _thumbs(page).count() == 1                                      # a page opened anew shows what's read by then
    tab.held.pop().continue_()
    _thumbs(page).nth(1).wait_for()
    tab.quiet()
    page.unroute(nas.base + "/api/capture/page")
    for _ in range(2):
        _button(page, "Remove page").click()
    _empty(page)


def test_a_save_is_pressed_once_and_its_late_answer_leaves_the_open_page_alone(sign_in):
    tab = sign_in("owner", "scan")
    page = tab.page
    save = page.locator("#view .scansave button.primary")
    _pick(page, _files(1))
    save.wait_for()
    with tab.hold("/api/capture/save") as held:
        save.click()
        assert save.inner_text() == "Saving…" and save.is_disabled()
        save.click(force=True)
        tab.go("trash")
        assert len(held) == 1
    page.locator(".toast", has_text="Saved 1 page").wait_for()
    tab.quiet()
    assert tab.at() == "trash" and page.locator("#view h2").inner_text() == "Trash" and page.locator("#scanbody").count() == 0
    tab.go("scan")
    _empty(page)
    # left and opened again while it saved: the pages that were saved are gone from the one that's open
    _pick(page, _files(1))
    save.wait_for()
    with tab.hold("/api/capture/save"):
        save.click()
        tab.go("rules")
        tab.go("scan")
        assert _thumbs(page).count() == 1 and save.inner_text() == "Save PDF"
    _empty(page)


def test_a_refused_save_keeps_the_pages(nas, sign_in):
    tab = sign_in("owner", "scan")
    page = tab.page
    save = page.locator("#view .scansave button.primary")
    _pick(page, _files(1))
    save.wait_for()
    page.route(nas.base + "/api/capture/save", lambda r: r.fulfill(status=409, json={"detail": "That folder is away (made up)"}))
    save.click()
    page.locator(".toast", has_text="That folder is away (made up)").wait_for()
    assert save.inner_text() == "Save PDF" and save.is_enabled() and _thumbs(page).count() == 1
    assert tab.wrong and all("409" in w for w in tab.wrong), tab.wrong
    tab.wrong.clear()
    page.unroute(nas.base + "/api/capture/save")
    _button(page, "Remove page").click()
    _empty(page)


def test_the_three_dots_open_its_options_and_go_with_the_page(sign_in):
    tab = sign_in("owner", "scan")
    page = tab.page
    dots = page.locator("#view .pdots")
    assert dots.count() == 1
    dots.click()
    assert page.locator(".popmenu [role=menuitem]").all_inner_texts() == ["Options"]
    page.keyboard.press("Escape")
    assert page.locator(".popmenu").count() == 0 and page.evaluate("() => document.activeElement.className") == "pdots"
    dots.click()
    page.locator(".popmenu [role=menuitem]").click()
    assert page.locator(".optpop b").inner_text() == "Scan options"


def _second_read_waits(nas, tab, after):
    """From now on the first `after` photos are read, and the one after them waits in tab.held"""
    sent = []

    def told(route):
        sent.append(route)
        if len(sent) > after:
            tab.held.append(route)
        else:
            route.continue_()
    tab.page.route(nas.base + "/api/capture/page", told)
    return sent


def _outline(page):
    return page.locator("#scansvg polygon").get_attribute("points")


def _grab(page):
    """The pointer, pressed on corner 1"""
    box = page.locator("#scansvg circle").first.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    return x, y


def test_while_more_photos_are_read_a_corner_is_set_on_the_page_thats_shown(nas, sign_in):
    tab = sign_in("owner", "scan")
    page = tab.page
    _pick(page, _files(1))
    page.locator("#scansvg circle").first.wait_for()
    tab.quiet()
    sent = _second_read_waits(nas, tab, 1)
    _pick(page, _files(2))
    while len(sent) < 2:
        page.wait_for_timeout(25)
    page.wait_for_timeout(200)
    was = _outline(page)
    x, y = _grab(page)
    page.mouse.move(x + 40, y + 30, steps=4)
    page.mouse.up()
    dragged = _outline(page)
    assert dragged != was and _shown(page) == "Page 1"
    page.locator("#scansvg circle").first.focus()
    page.keyboard.press("Shift+ArrowRight")
    nudged = _outline(page)
    assert nudged != dragged
    tab.held.pop().continue_()
    _thumbs(page).nth(2).wait_for()
    tab.quiet()
    page.unroute(nas.base + "/api/capture/page")
    with page.expect_request("**/api/capture/save") as saved:
        _button(page, "Save PDF").click()
    one, two, three = [p["corners"] for p in saved.value.post_data_json["pages"]]
    x1, y1 = (float(n) for n in nudged.split()[0].split(","))
    assert one[0] == pytest.approx([x1 / 600, y1 / 800]) and two == three and one != two
    _empty(page)


def test_a_page_that_arrives_in_the_middle_of_a_drag_isnt_dragged_along(nas, sign_in):
    tab = sign_in("owner", "scan")
    page = tab.page
    _pick(page, _files(1))
    page.locator("#scansvg circle").first.wait_for()
    tab.quiet()
    was = _outline(page)
    sent = _second_read_waits(nas, tab, 0)
    _pick(page, _files(1))
    while not sent:
        page.wait_for_timeout(25)
    x, y = _grab(page)
    page.mouse.move(x + 40, y + 30, steps=4)
    assert _outline(page) != was
    tab.held.pop().continue_()
    _thumbs(page).nth(1).wait_for()
    tab.quiet()
    assert _shown(page) == "Page 2" and _outline(page) == was
    page.mouse.move(x + 70, y + 60, steps=4)
    assert _outline(page) == was
    page.mouse.up()
    page.mouse.move(x, y, steps=4)
    assert _outline(page) == was
    page.unroute(nas.base + "/api/capture/page")
    for _ in range(2):
        _button(page, "Remove page").click()
    _empty(page)

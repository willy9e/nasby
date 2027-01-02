"""The Apps page, used as somebody uses it: refresh, restart, and an app's log. The containers are made up: the trial NAS has no
Docker to ask."""
import json
import re

import pytest


def _app(name, project="nasby", **more):
    return {"name": name, "image": f"example/{name}:1", "state": "running", "health": None, "up_since": None, "up_seconds": 90_000, "restarts": 0, "exit_code": None,
            "project": project, "service": "", "ports": [], "cpu": 1.0, "mem": "10MiB", "mem_pct": 1.0, "update": False, "built_here": False, "can_restart": True, **more}


LINES = "\n".join(f"Made-up <line> {n} & on" for n in range(200))


class Docker:
    """What the NAS says about its containers, here. `asked`: every request, as "GET web/logs"; `logs`: what each log's next
    answers are, the last one goes on; `no`: what's refused"""

    def __init__(self, nas, page):
        self.apps = [_app("madeup-web"), _app("madeup-db"), _app("madeup-sync", "sync", state="exited", exit_code=1)]
        self.asked, self.logs, self.no, self.held, self.holding = [], {}, set(), [], set()
        page.route(re.compile(re.escape(nas.base) + r"/api/apps(/.*)?$"), self._answer)

    def _answer(self, route):
        path = route.request.url.split("/api/apps", 1)[1].strip("/")
        what = f"{route.request.method} {path}".strip()
        self.asked.append(what)
        if what in self.holding:
            self.held.append(route)
            return
        self.give(route, what)

    def give(self, route, what):
        if what in self.no:
            return route.fulfill(status=409, json={"detail": "Made-up refusal"})
        if what == "GET":
            body = {"online": True, "apps": self.apps, "checked": None, "updates_checked": None, "problems": [], "updates": []}
        elif what.startswith("GET "):
            answers = self.logs.get(what.split()[1].split("/")[0], [None])
            text = answers.pop(0) if len(answers) > 1 else answers[0]
            body = {"ready": text is not None, "text": text or "", "at": None}
        else:
            body = {"ok": True}
        route.fulfill(content_type="application/json", body=json.dumps(body))

    def times(self, what):
        return self.asked.count(what)


@pytest.fixture
def apps(nas, sign_in):
    """A tab of the owner's on the Apps page, and the made-up Docker behind it"""
    def open_(**options):
        if options:
            nas.call("PUT", "/api/prefs", {k.replace("__", "."): v for k, v in options.items()}, nas.cookies["owner"])
            changed.update(options)
        tab = sign_in("owner")
        docker = Docker(nas, tab.page)
        tab.go("apps")
        return tab, docker
    changed = {}
    yield open_
    back = {"ui.confirm": "deletes", "apps.pins": [], "apps.group": True, "apps.hide_stopped": False}
    if changed:
        nas.call("PUT", "/api/prefs", {k.replace("__", "."): back[k.replace("__", ".")] for k in changed}, nas.cookies["owner"])


def _row(page, name):
    return page.locator("#view tbody tr", has=page.locator("td:first-child > b", has_text=name))


def _log(page, name):
    _row(page, name).get_by_role("button", name="Log").click()


def test_refresh_asks_for_a_new_look_and_reads_the_list_a_moment_later(apps):
    tab, docker = apps()
    page = tab.page
    docker.logs["madeup-web"] = ["Made-up line"]
    _log(page, "madeup-web")
    page.locator("#applog pre", has_text="Made-up line").wait_for()
    docker.apps = docker.apps + [_app("madeup-new")]
    page.get_by_role("button", name="Refresh").click()
    page.locator(".toast", has_text="Refreshing…").wait_for()
    assert docker.times("POST refresh") == 1 and docker.times("GET") == 1 and _row(page, "madeup-new").count() == 0
    _row(page, "madeup-new").wait_for()                                              # four seconds later
    assert docker.times("GET") == 2 and page.locator("#view > .toolbar > span.muted").inner_text() == "4 containers on this NAS"
    # a list that's drawn anew has no log open
    assert page.locator("#applog .card").count() == 0


def test_a_page_thats_been_left_isnt_read_again(apps):
    tab, docker = apps()
    tab.page.get_by_role("button", name="Refresh").click()
    tab.page.locator(".toast", has_text="Refreshing…").wait_for()
    tab.go("rules")
    tab.page.wait_for_timeout(4500)
    assert docker.times("GET") == 1 and tab.page.locator("#view h2").inner_text() == "Rules"


def test_a_page_left_and_opened_again_isnt_read_by_the_one_before(apps):
    tab, docker = apps()
    page = tab.page
    page.get_by_role("button", name="Refresh").click()
    page.locator(".toast", has_text="Refreshing…").wait_for()
    _row(page, "madeup-web").locator("button").nth(1).click()
    page.locator(".toast", has_text="Restarting madeup-web…").wait_for()
    tab.go("rules")
    tab.go("apps")
    page.wait_for_timeout(6500)                                                     # past the four seconds, and the six
    assert docker.times("GET") == 2                                                 # one for each time it was opened


def test_restart_asks_first_and_says_that_its_asking(apps):
    tab, docker = apps(ui__confirm="always")
    page, asked, answers = tab.page, [], [False, True]
    page.on("dialog", lambda d: (asked.append(d.message), d.accept() if answers.pop(0) else d.dismiss()))
    button = _row(page, "madeup-web").locator("button").nth(1)
    button.click()
    tab.quiet()
    assert asked == ["Restart madeup-web? It stops for a few seconds."] and docker.times("POST madeup-web/restart") == 0 and button.inner_text() == "Restart"
    docker.holding.add("POST madeup-web/restart")
    button.click()
    page.locator("#view button", has_text="Asking…").wait_for()
    assert button.is_disabled() and _row(page, "madeup-db").locator("button").nth(1).is_enabled()
    docker.give(docker.held.pop(), "POST madeup-web/restart")
    page.locator(".toast", has_text="Restarting madeup-web…").wait_for()
    assert button.inner_text() == "Restart" and button.is_enabled() and docker.times("GET") == 1
    docker.apps = [_app("madeup-web", up_seconds=5)] + docker.apps[1:]
    _row(page, "madeup-web").locator("td", has_text="1 min").wait_for(timeout=8000)      # six seconds later
    assert docker.times("GET") == 2


def test_a_restart_thats_refused_is_said_and_the_button_comes_back(apps):
    tab, docker = apps()
    docker.no.add("POST madeup-web/restart")
    button = _row(tab.page, "madeup-web").locator("button").nth(1)
    button.click()
    tab.page.locator(".toast", has_text="Made-up refusal").wait_for()
    assert button.inner_text() == "Restart" and button.is_enabled() and tab.page.locator(".toast", has_text="Restarting").count() == 0
    assert [w for w in tab.wrong if "409" not in w] == []
    tab.wrong.clear()


def test_a_log_is_waited_for_and_then_shown_from_its_end(apps):
    tab, docker = apps()
    page = tab.page
    page.set_viewport_size({"width": 1440, "height": 500})
    docker.logs["madeup-web"] = [None, "\n" + LINES]
    _log(page, "madeup-web")
    assert page.locator("#applog .card .row > b.grow").inner_text() == "madeup-web: recent log"
    assert page.locator("#applog pre.applogpre > .sqwait[role=status]").count() == 1
    assert page.evaluate("() => scrollY") > 0                                          # brought into view
    page.locator("#applog pre", has_text="Made-up <line> 199").wait_for()
    assert docker.times("POST madeup-web/logs") == 1 and docker.times("GET madeup-web/logs") == 2
    # the very text, also an empty first line, and no markup made of it
    assert page.evaluate("() => { const p = document.querySelector('#applog pre'); return [p.textContent, p.children.length]; }") == ["\n" + LINES, 0]
    assert page.evaluate("() => { const p = document.querySelector('#applog pre'); return p.scrollHeight > p.clientHeight && p.scrollTop + p.clientHeight >= p.scrollHeight - 1; }")
    page.wait_for_timeout(2000)
    assert docker.times("GET madeup-web/logs") == 2                                    # it came: nothing more is asked
    page.locator("#applog button", has_text="Close").click()
    assert page.locator("#applog > *").count() == 0


def test_closing_it_or_leaving_the_page_ends_the_asking(apps):
    tab, docker = apps()
    page = tab.page
    for end in (lambda: page.locator("#applog button", has_text="Close").click(), lambda: tab.go("rules")):
        before = docker.times("GET madeup-web/logs")
        with page.expect_response("**/api/apps/madeup-web/logs"):
            _log(page, "madeup-web")
        page.wait_for_timeout(1800)
        assert docker.times("GET madeup-web/logs") > before
        end()
        page.wait_for_timeout(200)
        asked = docker.times("GET madeup-web/logs")
        page.wait_for_timeout(3500)
        assert docker.times("GET madeup-web/logs") == asked


def test_another_log_takes_its_place(apps):
    tab, docker = apps()
    page = tab.page
    _log(page, "madeup-web")
    page.wait_for_timeout(1800)
    docker.logs["madeup-db"] = [None, ""]
    _log(page, "madeup-db")
    asked = docker.times("GET madeup-web/logs")
    assert asked >= 1 and page.locator("#applog .card").count() == 1
    page.locator("#applog pre", has_text="(empty)").wait_for()
    assert page.locator("#applog b.grow").inner_text() == "madeup-db: recent log" and docker.times("GET madeup-web/logs") == asked


def test_a_log_that_cant_be_asked_for_is_closed_and_why_is_said(apps):
    tab, docker = apps()
    docker.no.add("POST madeup-web/logs")
    _log(tab.page, "madeup-web")
    tab.page.locator(".toast", has_text="Made-up refusal").wait_for()
    assert tab.page.locator("#applog > *").count() == 0 and docker.times("GET madeup-web/logs") == 0
    assert [w for w in tab.wrong if "409" not in w] == []
    tab.wrong.clear()


def test_a_log_that_never_comes_is_given_up_after_half_a_minute(apps):
    tab, docker = apps()
    page = tab.page
    page.clock.install()                       # from here on, time goes as it's told to
    _log(page, "madeup-web")
    tab.quiet()
    for n in range(1, 21):
        assert page.locator("#applog pre > .sqwait").count() == 1
        with page.expect_response("**/api/apps/madeup-web/logs"):
            page.clock.run_for(1600)
        page.wait_for_timeout(30)
        assert docker.times("GET madeup-web/logs") == n
    page.locator("#applog pre", has_text="The log didn't arrive. Is the updater service running?").wait_for()
    page.clock.run_for(10_000)
    assert docker.times("GET madeup-web/logs") == 20


def test_the_options_say_what_is_listed_and_where(apps):
    tab, _ = apps()
    assert tab.page.locator("#view .card > b").all_inner_texts() == ["nasby", "sync"]
    tab, _ = apps(apps__pins=["Madeup-Sync"], apps__group=False)
    assert tab.page.locator("#view .card > b").all_inner_texts() == ["Pinned", "All apps"]
    assert tab.page.locator("#view tbody tr td:first-child > b").all_inner_texts() == ["madeup-sync", "madeup-web", "madeup-db"]
    assert tab.page.locator("#view > .toolbar .pdots").count() == 1

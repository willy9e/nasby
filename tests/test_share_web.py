"""What the pages say about public addresses for shared links, read from the web app's own code."""
import glob
import os

from conftest import ROOT


def _page(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def _remote():
    """Remote access's page and its guide, with whatever of them is a component by now."""
    components = sorted(glob.glob(os.path.join(ROOT, "addons", "remote", "web", "**", "*.svelte"), recursive=True))
    return _page("addons", "remote", "web", "guide.ts") + _page("addons", "remote", "web", "remote.ts") + "".join(_page(p) for p in components)


def test_the_guide_sends_a_tunnel_to_the_port_for_shared_links():
    text = _remote()
    assert 'LINKS_ADDRESS = "http://web:8090"' in text
    assert "8080" not in text       # a tunnel there opens all of Nasby


def test_the_old_advice_about_sign_ins_is_gone():
    text = _remote()
    assert "under Access" not in text and "Leave that on" not in text
    assert "Turn that off for this one" in text


def test_links_are_not_judged_by_the_address_of_the_page():
    text = _page("app", "web", "src", "security.ts") + _page("app", "web", "src", "phone.ts")
    assert "location.hostname" not in text and "r.url)}/.test" not in text
    assert text.count("madeReach(") == 3 and text.count("void sayReach(") == 2


def test_both_guides_draw_with_the_same_pieces():
    tunnel, mail = _page("addons", "remote", "web", "guide.ts"), _page("app", "web", "src", "mail-guide.ts")
    assert 'from "@core/sketch"' in tunnel and 'from "./sketch"' in mail
    for piece in ("press", "plain", "box", "entry", "picture", "open"):
        assert f"export const {piece} = " in _page("app", "web", "src", "sketch.ts"), piece
        assert f"const {piece} = " not in tunnel + mail, piece
    assert " sketch, " in _page("app", "web", "src", "main.ts")          # what the add-on imports it from

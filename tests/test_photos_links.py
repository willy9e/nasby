"""What Photos' own pages send and say. They run only in a browser, so they're pinned by reading their source."""
import os

from conftest import ROOT


def _page(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _between(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at + len(start))]


def test_a_link_to_an_edited_photo_is_to_the_edit():
    """From the grid it was to the original, with all that had been cropped away. The viewer's was right."""
    photos, albums = _page("timeline.ts"), _page("albums.ts")
    assert "shareDialog({ item_id: Number(s.edit ?? s.id)" in _page("viewer.ts")
    assert "const linkTo = (s: Shot) => shareDialog({ item_id: Number(s.edit ?? s.id)" in photos and photos.count("shareDialog({") == 1
    assert "linkTo(list[0]!)" in _between(photos, "  function share() {", "\n  }\n")
    # The three dots on a picture, and one that's ticked in an album
    assert "share: () => linkTo(s)" in _between(photos, "  function tileMenu(", "\n  }\n")
    assert "share: () => shareDialog({ item_id: it.edit_id ?? it.id" in _between(albums, "function tileMenu(", "\n}\n")
    assert "shareDialog({ item_id: it?.edit_id ?? id" in _between(_page("security.ts"), "  shareSel: () => {", "\n  },")


def test_an_answer_to_the_filters_before_is_dropped():
    """Filters chosen while the months were asked again: the numbers and months of the ones before were put in."""
    again = _between(_page("timeline.ts"), "  async function refresh(", "\n  }\n")
    assert "const mine = round, got = await askMonths();" in again
    assert again.index("if (mine !== round)") < again.index("steady(")


def test_the_place_box_says_that_the_file_keeps_its_own():
    """A place that's removed in Nasby is still in the file, and so in what's shared."""
    assert "A file you share or download keeps the camera's." in _between(_page("details.ts"), "export async function placeBox(", "\n}\n")

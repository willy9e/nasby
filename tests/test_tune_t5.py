"""Movies & books with thousands of titles: every one is listed, and the page draws them a screenful at a time."""
import pathlib

from conftest import client, reset_db

SRC = pathlib.Path(__file__).resolve().parent.parent / "app" / "web" / "src"


def test_a_long_library_leaves_no_title_out():
    reset_db()
    cl = client(addons=())
    from nasby import db
    with db.connect() as c:
        c.execute("""INSERT INTO items (path, name, ext, size, mtime, status)
                     SELECT 'Movies/Film ' || n || '.mp4', 'Film ' || n || '.mp4', '.mp4', 1, now(), 'done' FROM generate_series(1, 5003) n""")
        c.execute("INSERT INTO library (item_id, kind, path, title, grp) SELECT id, 'movie', path, name, path FROM items")
    assert len(cl.get("/api/library/movies/list").json()["items"]) == 5003
    front = cl.get("/api/library").json()
    assert front["counts"]["movies"] == 5003 and len(front["recent"]["movies"]) == 14


def test_the_page_draws_the_cards_a_screenful_at_a_time():
    items, library = (SRC / "items.ts").read_text(), (SRC / "library.ts").read_text()
    assert "export function growingHTML<T>(" in items
    assert "growingHTML(d.items, cardHTML, back?.n)" in library and "d.items.map(cardHTML)" not in library
    # back from a card the list is drawn as far as it had got, and scrolled to where it was left
    assert 'n: grid.querySelectorAll(".libcard").length, y: scrollY' in library and "if (back) window.scrollTo(0, back.y);" in library
    # "Surprise me" still picks from every one of them, drawn or not
    assert "random = d.items.filter(x => x.seen < x.n).map(x => x.id);" in library

"""The words in photos Tesseract can't open itself (HEIC, RAW and the like), and faces in RAW photos."""
import io
import os
import shutil
import struct

import pytest
from PIL import Image, ImageDraw, ImageFont

from conftest import client, reset_db

WORDS = "HOME DEPOT RECEIPT"


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    reset_db()
    t = client(addons=())
    from nasby import config, memo
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    memo.forget()
    yield t
    memo.forget()


def _sign() -> Image.Image:
    """A wide white picture with words on it."""
    img = Image.new("RGB", (1400, 400), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 72)
    except OSError:
        font = ImageFont.load_default(72)
    d.text((40, 60), WORDS, fill="black", font=font)
    d.text((40, 220), "PLUMBING PARTS TOTAL 54.20", fill="black", font=font)
    return img


def _heic(turned=False) -> bytes:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    img, out, exif = _sign(), io.BytesIO(), Image.Exif()
    if turned:                          # as a phone held upright saves it: sideways, with a note to turn it
        img, exif[0x0112] = img.transpose(Image.Transpose.ROTATE_90), 6
    img.save(out, "HEIF", exif=exif.tobytes(), quality=90)
    return out.getvalue()


def _dng() -> bytes:
    """A RAW photo of the sign: the smallest DNG LibRaw opens (three colours per pixel, no preview inside)."""
    img = _sign()
    w, h = img.size
    pixels = b"".join(struct.pack("<H", v * 257) for v in img.tobytes())
    matrix = struct.pack("<18i", *(v for n in (32405, -15371, -4985, -9693, 18760, 416, 556, -2040, 10572) for v in (n, 10000)))
    tags = [(254, 4, [0]), (256, 4, [w]), (257, 4, [h]), (258, 3, [16] * 3), (259, 3, [1]), (262, 3, [34892]), (271, 2, b"Test\0"),
            (272, 2, b"Camera\0"), (273, 4, None), (274, 3, [1]), (277, 3, [3]), (278, 4, [h]), (279, 4, [len(pixels)]), (284, 3, [1]),
            (50706, 1, bytes((1, 4, 0, 0))), (50708, 2, b"Test Camera\0"), (50721, 10, matrix),
            (50728, 5, struct.pack("<6I", *([1, 1] * 3))), (50778, 3, [21])]
    extra_at = 8 + 2 + 12 * len(tags) + 4
    entries, extra = b"", b""
    pixels_at = 0
    for _ in range(2):                  # the second time the place of the pixels is known
        entries, extra = b"", b""
        for tag, kind, value in tags:
            if value is None:
                value = [pixels_at]
            data = value if isinstance(value, bytes) else struct.pack(f"<{len(value)}{'H' if kind == 3 else 'I'}", *value)
            count = len(data) // {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 10: 8}[kind]
            if len(data) > 4:
                field = struct.pack("<I", extra_at + len(extra))
                extra += data + b"\0" * (len(data) % 2)
            else:
                field = data.ljust(4, b"\0")
            entries += struct.pack("<HHI", tag, kind, count) + field
        pixels_at = extra_at + len(extra)
    return b"II*\0" + struct.pack("<IH", 8, len(tags)) + entries + b"\0\0\0\0" + extra + pixels


def _file(rel: str, body: bytes, **cols) -> int:
    """A file on disk and in the index, read already. Its id."""
    from nasby import config, db, scanner
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done' WHERE id = %s", (i,))
        for k, v in cols.items():
            c.execute(f"UPDATE items SET {k} = %s WHERE id = %s", (v, i))
    return i


def _row(i: int, column: str):
    from nasby import db
    with db.connect() as c:
        return c.execute(f"SELECT {column} AS v FROM items WHERE id = %s", (i,)).fetchone()["v"]


def _run(job) -> int:
    from nasby import db
    with db.connect() as c:
        return job(c, 10)


def _waiting(job: str) -> int:
    from nasby import db, tasks
    with db.connect() as c:
        return tasks._waiting(c).get(job, 0)


def _fake_tesseract(monkeypatch) -> list[tuple[int, int]]:
    """Stands in for Tesseract, which takes only some formats: it opens what it's given and "reads" a picture that has
    something dark on it. Tells the sizes of the pictures it was handed."""
    from nasby import photo_text
    handed: list[tuple[int, int]] = []

    def words(path, picture=None):
        with Image.open(io.BytesIO(picture) if picture else path) as im:
            assert im.format in ("PNG", "JPEG")
            handed.append(im.size)
            return (WORDS, 5) if im.convert("L").getextrema()[0] < 80 else ("", 0)
    monkeypatch.setattr(photo_text, "_words", words)
    return handed


@pytest.mark.parametrize("turned", [False, True])
def test_a_heic_photo_is_read_the_way_up_its_shown(cl, monkeypatch, turned):
    from nasby import photo_text
    handed = _fake_tesseract(monkeypatch)
    i = _file("Photos/IMG_0001.HEIC", _heic(turned))
    assert _waiting("photo_text") == 1
    assert _run(photo_text.next_batch) == 1
    assert handed == [(1400, 400)] and _row(i, "text_content") == WORDS
    assert _waiting("photo_text") == 0


def test_a_raw_photo_is_read_and_may_be_big(cl, monkeypatch):
    from nasby import photo_text
    handed = _fake_tesseract(monkeypatch)
    i = _file("Photos/IMG_0002.DNG", _dng(), size=60 * 1024 * 1024)        # over the limit for other pictures
    assert _waiting("photo_text") == 1
    assert _run(photo_text.next_batch) == 1
    assert len(handed) == 1 and handed[0][0] > handed[0][1] and _row(i, "text_content") == WORDS


def test_a_broken_heic_is_marked_and_doesnt_stop_the_others(cl, monkeypatch):
    from nasby import photo_text
    _fake_tesseract(monkeypatch)
    good = _file("Photos/good.heic", _heic())
    bad = _file("Photos/broken.heic", _heic()[:200])
    assert _run(photo_text.next_batch) == 2
    assert _row(bad, "photo_text_checked") and not _row(bad, "text_content") and _row(good, "text_content") == WORDS
    assert _run(photo_text.next_batch) == 0


def test_heic_photos_from_before_are_read(cl, monkeypatch):
    """An older version never took them up, so in its library they're still unchecked."""
    from nasby import db, photo_text
    _fake_tesseract(monkeypatch)
    i = _file("Photos/old.heic", _heic())
    assert _row(i, "photo_text_checked") is False
    db.init()
    assert _run(photo_text.next_batch) == 1 and _row(i, "text_content") == WORDS
    assert i in {r["id"] for r in cl.get("/api/search?q=depot").json()["results"]}


def test_a_raw_and_its_jpeg_are_read_once(cl, monkeypatch):
    from nasby import config, photo_text
    handed = _fake_tesseract(monkeypatch)
    jpg = io.BytesIO()
    _sign().save(jpg, "JPEG")
    j = _file("Photos/IMG_0003.JPG", jpg.getvalue())
    r = _file("Photos/IMG_0003.DNG", _dng())
    assert _waiting("photo_text") == 1
    assert _run(photo_text.next_batch) == 1 and len(handed) == 1
    assert _row(j, "text_content") == WORDS and not _row(r, "photo_text_checked") and _waiting("photo_text") == 0
    # the JPEG goes: the RAW is the photo now
    from nasby import db
    os.remove(os.path.join(config.DATA_ROOT, "Photos/IMG_0003.JPG"))
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE id = %s", (j,))
    assert _waiting("photo_text") == 1
    assert _run(photo_text.next_batch) == 1 and _row(r, "text_content") == WORDS


def test_faces_in_raw_photos(cl, monkeypatch):
    from nasby import db, faces
    looked: list[str] = []
    monkeypatch.setattr(faces, "available", lambda: True)
    monkeypatch.setattr(faces, "detect", lambda img: looked.append("x") or [])
    # alone, and one that an older version marked as looked at without having opened it
    old = _file("Photos/old.DNG", _dng(), faces_checked=True)
    assert _run(faces.next_batch) == 1 and len(looked) == 1 and _row(old, "faces_checked")
    assert _run(faces.next_batch) == 0
    # beside a JPEG it's the JPEG that's looked at
    jpg = io.BytesIO()
    _sign().save(jpg, "JPEG")
    _file("Photos/IMG_0004.JPG", jpg.getvalue())
    r = _file("Photos/IMG_0004.DNG", _dng())
    looked.clear()
    assert _waiting("faces") == 1 and cl.get("/api/people").json()["left"] == 1
    assert _run(faces.next_batch) == 1 and len(looked) == 1
    assert _row(r, "faces_checked") is False and _waiting("faces") == 0 and cl.get("/api/people").json()["left"] == 0
    with db.connect() as c:
        assert db.get_state(c, "faces_in_raw") == "1"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract isn't installed")
@pytest.mark.parametrize("name, body", [("a.heic", _heic), ("b.dng", _dng)])
def test_tesseract_reads_them(cl, tmp_path, name, body):
    from nasby import photo_text
    p = tmp_path / name
    p.write_bytes(body())
    assert "DEPOT" in photo_text.read(str(p)).upper()

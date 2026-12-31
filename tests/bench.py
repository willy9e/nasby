"""How long Nasby's busiest pages take with a big library.

Fills a throwaway database with N made-up files (photos, documents, music, videos across years
and folders), then times each main reply. Used by hand to find slow spots, and by CI (with a
smaller N and loose limits) so a later change can't quietly make a page slow.

  NASBY_TESTS=1 DATABASE_URL=... python tests/bench.py [N] [--explain] [--check]
"""
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

from conftest import client, reset_db  # noqa: E402

# No Immich: the made-up photos are on the NAS, and with Immich on, the map leaves those in Photos to it
os.environ["IMMICH_URL"] = ""

PAGES = [
    ("home counts", "/api/stats"),
    ("sidebar", "/api/sidebar"),
    ("search: word", "/api/search?q=invoice"),
    ("search: two words", "/api/search?q=duke%20energy"),
    ("search: everything, newest", "/api/search?sort=new"),
    ("search: photos", "/api/search?kind=image"),
    ("filters", "/api/facets?q=invoice"),
    ("suggestions while typing", "/api/suggest?q=ver"),
    ("browse: top", "/api/browse?path="),
    ("browse: big folder", "/api/browse?path=Photos/2021/06"),
    ("photos: NAS timeline", "/api/photos/nas"),
    ("photos: timeline page 5", "/api/photos/nas?page=5"),
    ("photos: months", "/api/photos/nas/months"),
    ("photos: one month", "/api/photos/nas?month={month}"),
    ("photos: favorites", "/api/photos/nas?favorites=1"),
    ("photos: favorites' months", "/api/photos/nas/months?favorites=1"),
    ("photos: archive", "/api/photos/nas?archived=1"),
    ("photos: archive's months", "/api/photos/nas/months?archived=1"),
    ("map pins", "/api/map/points"),
    ("deadlines", "/api/deadlines"),
    ("review", "/api/suggestions"),
    ("duplicates", "/api/duplicates"),
    ("analytics", "/api/analytics"),
    ("music: albums", "/api/music/albums"),
    ("changes this week", "/api/changes"),
    ("clean-up plan", "/api/cleanup"),
    ("tasks", "/api/tasks"),
    ("sidebar: running now", "/api/tasks/now"),
    ("library: front", "/api/library"),
    ("library: movies", "/api/library/movies/list"),
    ("photos that look like…", "/api/pictures/search?q=beach"),
    ("automations", "/api/automations"),
]

# Loose ceilings for CI (milliseconds, at CI's 20,000 files): catches a page that got 10× slower
CEILING_MS = 1500

# A page that comes back empty is quick and tells nothing. So each has to bring at least this much, counted in
# its reply, at 2,000 files as at 20,000...
LEAST = {
    "home counts": (1900, lambda r: sum(k["n"] for k in r["kinds"] if k["kind"])),        # files of a known kind
    "search: word": (100, lambda r: r["total"]),
    "search: two words": (50, lambda r: r["total"]),
    "search: everything, newest": (1900, lambda r: r["total"]),
    "search: photos": (500, lambda r: r["total"]),
    "filters": (100, lambda r: sum(k["n"] for k in r["kind"] if k["v"])),
    "suggestions while typing": (5, lambda r: len(r["files"])),
    "browse: top": (4, lambda r: len(r["folders"])),
    "browse: big folder": (3, lambda r: len(r["files"])),
    "photos: NAS timeline": (120, lambda r: len(r["items"])),
    "photos: timeline page 5": (120, lambda r: len(r["items"])),
    "photos: months": (100, lambda r: len(r["months"])),
    "photos: favorites": (20, lambda r: len(r["items"])),
    "photos: favorites' months": (10, lambda r: len(r["months"])),
    "photos: archive": (20, lambda r: len(r["items"])),
    "photos: archive's months": (10, lambda r: len(r["months"])),
    "photos: one month": (5, lambda r: len(r["items"])),
    "map pins": (200, lambda r: len(r["files"])),
    "deadlines": (5, len),
    "duplicates": (5, lambda r: len(r["groups"])),
    "analytics": (25, lambda r: len(r["index"]["largest"])),
    "music: albums": (50, lambda r: len(r["albums"])),
    "changes this week": (50, lambda r: r["total"]),
    "clean-up plan": (5, lambda r: sum(g["files"] for g in r["groups"])),
    "tasks": (10, lambda r: len(r["tasks"])),
    "library: front": (100, lambda r: r["counts"]["movies"]),
    "library: movies": (100, lambda r: len(r["items"])),
    "photos that look like…": (60, lambda r: len(r["items"])),
}
# ...but these, which have nothing to list in a made-up library
NOTHING_TO_LIST = {
    "sidebar": "one card: the drive's space and the backups, and there's neither here",
    "review": "no filing has been suggested: that's the worker's job, and none runs",
    "sidebar: running now": "no worker runs, so no job does",
    "automations": "nobody has made one",
}

SEED = """
INSERT INTO items (path, name, ext, size, mtime, hash, mime, summary, category, tags, status, text_content,
                   meta, doc_type, correspondent, amount, doc_date, expires, added_at, changed_at, phash, px)
SELECT p, split_part(p, '/', -1), '.' || e, (abs(hashtext(p)) %% 9000000) + 1000, d, md5(p), m,
       CASE WHEN e IN ('pdf', 'docx') THEN 'Statement from ' || c || ' for ' || to_char(d, 'Mon YYYY') END,
       CASE WHEN e IN ('pdf', 'docx') THEN (ARRAY['Bills','Taxes','Medical','Insurance','Receipts'])[1 + g %% 5]
            WHEN e IN ('jpg', 'heic') THEN 'Photos' END,
       CASE WHEN g %% 7 = 0 THEN ARRAY['family','beach'] WHEN g %% 11 = 0 THEN ARRAY['receipt'] ELSE '{}' END,
       'done',
       CASE WHEN e = 'pdf' THEN 'Invoice ' || g || ' ' || c || ' account balance due amount paid electricity water service' END,
       CASE WHEN e IN ('jpg', 'heic') AND g %% 3 = 0
            THEN jsonb_build_object('exif:DateTimeOriginal', to_char(d - interval '1 hour', 'YYYY-MM-DD"T"HH24:MI:SS'), 'tiff:ImageWidth', '4032', 'tiff:ImageLength', '3024', 'geo:lat', (35 + (g %% 100) / 50.0)::text, 'geo:long', (-79 + (g %% 90) / 45.0)::text, 'taken', d)
            WHEN e = 'mp3' THEN jsonb_build_object('Artist', 'Artist ' || (g %% 300), 'Album', 'Album ' || (g %% 900), 'Title', 'Track ' || g, 'Track', (1 + g %% 12)::text)
            ELSE '{}'::jsonb END,
       CASE WHEN e = 'pdf' THEN 'invoice' END,
       CASE WHEN e = 'pdf' THEN c END,
       CASE WHEN e = 'pdf' THEN (g %% 500) + 0.99 END,
       CASE WHEN e = 'pdf' THEN d::date END,
       CASE WHEN e = 'pdf' AND g %% 50 = 0 THEN (now() + ((g %% 120) || ' days')::interval)::date END,
       d, d,
       CASE WHEN e IN ('jpg', 'heic') THEN (hashtext(p)::bigint << 20) # g END,
       CASE WHEN e IN ('jpg', 'heic') THEN 12000000 END
FROM (
  SELECT g, d, c, e, m,
         CASE WHEN e IN ('jpg', 'heic') THEN 'Photos/' || to_char(d, 'YYYY/MM') || '/IMG_' || g || '.' || e
              WHEN e = 'mp4' THEN 'Videos/' || to_char(d, 'YYYY') || '/VID_' || g || '.mp4'
              WHEN e = 'mp3' THEN 'Music/Artist ' || (g %% 300) || '/Album ' || (g %% 900) || '/' || g || '.mp3'
              ELSE 'Documents/' || c || '/' || to_char(d, 'YYYY') || '/' || c || ' statement ' || g || '.' || e END AS p
  FROM (
    SELECT g, now() - ((g * 7919) %% 3650 || ' days')::interval - ((g %% 86400) || ' seconds')::interval AS d,
           (ARRAY['Duke Energy','Verizon','USAA','Chase','Amazon','City Water','Spectrum','Allstate'])[1 + (g / 12) %% 8] AS c,
           (ARRAY['jpg','jpg','jpg','heic','jpg','pdf','pdf','docx','mp3','mp4','jpg','xlsx'])[1 + g %% 12] AS e,
           (ARRAY['image/jpeg','image/jpeg','image/jpeg','image/heic','image/jpeg','application/pdf','application/pdf',
                  'application/vnd.openxmlformats-officedocument.wordprocessingml.document','audio/mpeg','video/mp4',
                  'image/jpeg','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'])[1 + g %% 12] AS m
    FROM generate_series(1, %s) g
  ) s
) t
ON CONFLICT (path) DO NOTHING
"""


def seed(n: int) -> None:
    from nasby import db
    with db.connect() as c:
        c.execute(SEED, (n,))
        c.execute("UPDATE items SET hash = md5('dup' || (id % 10)) WHERE id % 97 = 0")    # some exact copies
        # a library, and photos that have been learned (made-up numbers; at most 4,000, more take over a minute to add)
        c.execute("""UPDATE items SET path = 'Movies/' || name, name = name WHERE ext = 'mp4' OR ext = '.mp4'""")
        c.execute("""INSERT INTO library (item_id, kind, path, mtime, title, grp, year) SELECT id, 'movie', path, mtime, name, name, 2000 + id % 25
                     FROM items WHERE path LIKE 'Movies/%'""")
        c.execute("""INSERT INTO image_vectors (item_id, embedding, mtime)
                     SELECT g.id, array_agg(random() - .5)::vector, max(g.mtime)
                     FROM (SELECT id, mtime FROM items WHERE kind = 'image' ORDER BY id LIMIT 4000) g, generate_series(1, 512) GROUP BY g.id""")
        # One photo in fifty is a favorite, and one in ten in the archive
        c.execute("""INSERT INTO photo_marks (item_id, who, favorite, archived) SELECT id, 'owner', id % 50 = 0, id % 10 = 1 FROM items
                     WHERE kind IN ('image', 'video') AND (id % 50 = 0 OR id % 10 = 1)""")
        # and some arrivals in the last ten days: the files' own dates are spread over ten years
        c.execute("""INSERT INTO file_events (at, kind, path, size)
                     SELECT now() - (id % 240) * interval '1 hour', 'added', path, size FROM items WHERE id % 20 = 0""")
        c.execute("ANALYZE")


def run(n: int, explain: bool = False, check: bool = False) -> int:
    reset_db()
    cl = client(addons=())
    from nasby import config, pictures
    config.PICTURE_SEARCH = True
    pictures.ready = lambda: True                      # the searching is timed, not the model
    pictures.text_vector = lambda q: [1.0 if i % 7 == 0 else 0.01 for i in range(512)]
    pictures.BEST_MIN, pictures.NEAR_BEST = -1.0, 2.0  # made-up vectors are near to nothing: every one counts as a find
    t = time.perf_counter()
    seed(n)
    print(f"seeded {n:,} files in {time.perf_counter() - t:.1f}s")
    slow = []
    month = cl.get("/api/photos/nas/months").json()["months"][40]["month"]       # some three years back
    for label, url in PAGES:
        url = url.format(month=month)
        cl.get(url)                                    # warm (first query plans, caches)
        times = []
        for _ in range(3):
            t = time.perf_counter()
            r = cl.get(url)
            times.append((time.perf_counter() - t) * 1000)
        ms = statistics.median(times)
        flag = "" if r.status_code == 200 else f"  (HTTP {r.status_code})"
        print(f"{ms:8.0f} ms  {label:30} {url}{flag}")
        if r.status_code != 200 or ms > CEILING_MS:
            slow.append(f"{label}: {ms:.0f} ms, HTTP {r.status_code}")
        if r.status_code == 200 and label not in NOTHING_TO_LIST:
            least, count = LEAST[label]
            if (found := count(r.json())) < least:
                slow.append(f"{label}: brought {found}, needs at least {least}")
    if explain:
        from nasby import db
        with db.connect() as c:
            for row in c.execute("SELECT calls, round(mean_exec_time) ms, left(query, 160) FROM pg_stat_statements "
                                 "ORDER BY mean_exec_time DESC LIMIT 15").fetchall():
                print(row)
    if check and slow:
        print("TOO SLOW OR TOO EMPTY:\n  " + "\n  ".join(slow))
        return 1
    return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(run(int(args[0]) if args else 200_000, "--explain" in sys.argv, "--check" in sys.argv))

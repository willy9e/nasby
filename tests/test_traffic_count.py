"""The layer that counts every request and reply as it passes (api.Count)."""
import asyncio
import os
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

from conftest import client, reset_db

BIG = os.urandom(100_000)


@pytest.fixture(scope="module")
def nas():
    reset_db()
    cl = client()
    from nasby import config, db, scanner
    os.makedirs(os.path.join(config.DATA_ROOT, "Traffic"), exist_ok=True)
    for name, data in (("big.bin", BIG), ("song.mp3", b"ID3" + os.urandom(5000)), ("film.mp4", os.urandom(7000))):
        with open(os.path.join(config.DATA_ROOT, "Traffic", name), "wb") as f:
            f.write(data)
    with db.connect() as c:
        scanner.scan(c)
        cl.ids = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM items WHERE path LIKE 'Traffic/%'").fetchall()}
    cl.share = cl.post("/api/shares", json={"path": "Traffic"}).json()["url"].split("/s/")[1]
    return cl


@pytest.fixture(autouse=True)
def fresh():
    from nasby import traffic
    traffic.clear()
    yield
    traffic.clear()


def counted():
    """What's been counted and not yet written: {(reason, place): [sent, received]}."""
    from nasby import traffic
    out = {}
    for (_, why, where), (sent, received) in traffic._totals.items():
        v = out.setdefault((why, where), [0, 0])
        v[0] += sent
        v[1] += received
    return out


def test_counts_a_download(nas):
    assert nas.get(f"/api/file/{nas.ids['big.bin']}").content == BIG
    assert counted() == {("download", "home"): [100_000, 0]}
    from nasby import db, traffic
    assert traffic.flush() == 1
    with db.connect() as c:
        row = c.execute("SELECT sent FROM traffic_hours WHERE reason = 'download' AND place = 'home'").fetchone()
    assert row["sent"] == 100_000


def test_counts_compressed_size(nas):
    r = nas.get("/api/config", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip"
    sent = counted()[("page", "home")][0]
    assert sent == int(r.headers["content-length"]) and sent < len(r.content)


def test_counts_an_upload(nas):
    r = nas.post("/api/fs/upload", params={"path": "Traffic", "name": "up.bin"}, content=os.urandom(50_000))
    assert r.status_code == 200, r.text
    sent, received = counted()[("upload", "home")]
    assert received == 50_000 and sent == len(r.content)


def test_range_request(nas):
    r = nas.get(f"/api/file/{nas.ids['big.bin']}", headers={"Range": "bytes=0-999"})
    assert r.status_code == 206 and counted() == {("download", "home"): [1000, 0]}


def test_music_and_video_played_are_streaming(nas):
    """The players ask for the file itself: what kind of file it is says that it's played."""
    nas.get(f"/api/file/{nas.ids['song.mp3']}", headers={"Range": "bytes=0-"})
    nas.get(f"/api/file/{nas.ids['film.mp4']}?preview=1")
    assert set(counted()) == {("stream", "home")} and counted()[("stream", "home")][0] == 5003 + 7000


def test_music_and_video_saved_are_downloads(nas):
    nas.get(f"/api/file/{nas.ids['song.mp3']}?download=true")
    assert counted() == {("download", "home"): [5003, 0]}


def test_share_link_is_share(nas):
    r = TestClient(nas.app).get(f"/s/{nas.share}/f/{nas.ids['song.mp3']}")
    assert r.status_code == 200 and counted() == {("share", "home"): [5003, 0]}


def test_outside_directly_and_behind_a_proxy(nas, monkeypatch):
    from nasby import api, clients
    TestClient(api.app, client=("8.8.8.8", 1)).get("/api/health")
    assert set(counted()) == {("page", "outside")}
    # a header from a proxy Nasby doesn't know is anybody's to write
    TestClient(api.app, client=("192.168.1.9", 1)).get("/api/health", headers={"X-Forwarded-For": "8.8.4.4"})
    assert set(counted()) == {("page", "outside"), ("page", "home")}
    from nasby import traffic
    traffic.clear()
    monkeypatch.setattr(clients, "NETWORKS", clients.networks("10.9.9.9"))
    TestClient(api.app, client=("10.9.9.9", 1)).get("/api/health", headers={"X-Forwarded-For": "8.8.4.4"})
    assert set(counted()) == {("page", "outside")}


def test_what_comes_by_the_door_for_links_is_from_outside(nas, monkeypatch):
    """A tunnel points there. One that Nasby doesn't know as a proxy looks like a neighbour, and isn't one."""
    from nasby import api, clients
    door = TestClient(api.app, base_url="http://share.example.com:8090", client=("172.18.0.5", 1))
    door.get(f"/s/{nas.share}")
    assert set(counted()) == {("share", "outside")}
    from nasby import traffic
    traffic.clear()
    monkeypatch.setattr(clients, "NETWORKS", clients.networks("172.18.0.5"))
    door.get(f"/s/{nas.share}", headers={"X-Forwarded-For": "192.168.1.20"})       # it says who: somebody at home
    assert set(counted()) == {("share", "home")}


def test_what_stays_on_the_nas_is_not_counted(nas):
    nas.get("/docedit/file/1")
    assert counted() == {}


def test_what_a_page_asks_by_itself_is_no_part_of_now(nas):
    from nasby import traffic
    nas.get("/api/tasks/now")
    assert counted()[("page", "home")][0] > 0 and traffic.now()["reasons"] == []
    nas.get(f"/api/file/{nas.ids['big.bin']}")
    assert traffic.now()["reasons"] == ["download"]


# ---------------------------------------------------------------- the layer by itself
def scope(path="/api/file/1", method="GET"):
    return {"type": "http", "method": method, "path": path, "query_string": b"", "headers": [], "client": ("192.168.1.9", 1), "server": ("nas", 8080)}


async def no_body():
    return {"type": "http.request", "body": b"", "more_body": False}


async def two_pieces(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    for more in (True, False):
        await send({"type": "http.response.body", "body": b"x" * 1000, "more_body": more})


def test_cut_off_download():
    from nasby import api
    pieces = []

    async def send(msg):
        if msg["type"] == "http.response.body":
            if pieces:
                raise OSError("gone")
            pieces.append(msg)

    with pytest.raises(OSError):
        asyncio.run(api.Count(two_pieces)(scope(), no_body, send))
    assert counted() == {("download", "home"): [1000, 0]}


def test_counted_as_it_passes():
    """A film that plays for an hour shows in "now" from the start, not when it's over."""
    from nasby import api
    seen = []

    async def send(msg):
        seen.append(counted().get(("download", "home"), [0, 0])[0])

    asyncio.run(api.Count(two_pieces)(scope(), no_body, send))
    assert seen == [0, 0, 1000] and counted()[("download", "home")] == [2000, 0]


def test_a_head_request_sends_nothing():
    from nasby import api

    async def send(msg):
        pass

    asyncio.run(api.Count(two_pieces)(scope(method="HEAD"), no_body, send))
    assert counted() == {}


def test_nothing_counts_as_sent_once_the_client_is_gone():
    """The server takes what's sent then and throws it away, without an error."""
    from nasby import api

    async def hung_up():
        return {"type": "http.disconnect"}

    async def app(s, receive, send):
        await receive()
        await two_pieces(s, receive, send)

    async def send(msg):
        pass

    asyncio.run(api.Count(app)(scope(), hung_up, send))
    assert counted() == {}


def test_a_client_that_hangs_up_halfway(tmp_path):
    """With the real server: it takes what's sent after that and says nothing, so the counting has to notice by itself."""
    import uvicorn
    from starlette.responses import FileResponse

    from nasby import api
    big = tmp_path / "big"
    size = 200 << 20
    with open(big, "wb") as f:
        f.truncate(size)
    done = threading.Event()

    async def app(s, receive, send):
        try:
            await FileResponse(big)(s, receive, send)
        finally:
            done.set()

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()                           # now, so that a connection made before the server is up waits for it
    server = uvicorn.Server(uvicorn.Config(api.Count(app), lifespan="off", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        with socket.create_connection(sock.getsockname(), timeout=10) as c:
            c.sendall(b"GET /api/file/1 HTTP/1.1\r\nHost: nas\r\n\r\n")
            got = 0
            while got < 5 << 20:                # a few pieces of it, and then gone
                assert (piece := c.recv(1 << 20))
                got += len(piece)
        assert done.wait(20)
    finally:
        server.should_exit = True
        thread.join(10)
    assert 4 << 20 <= counted()[("download", "home")][0] < size // 2


def test_counting_never_breaks_a_request(nas, monkeypatch):
    from nasby import traffic

    def broken(*a, **kw):
        raise RuntimeError("no counting today")

    for name in ("add", "reason"):
        with monkeypatch.context() as m:
            m.setattr(traffic, name, broken)
            r = nas.get(f"/api/file/{nas.ids['big.bin']}")
            assert r.status_code == 200 and r.content == BIG, name


def test_written_when_the_server_stops(nas):
    from nasby import api, db
    with TestClient(api.app) as running:
        running.get("/api/health")
    with db.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM traffic_hours WHERE reason = 'page'").fetchone()["n"]


def test_the_writer_writes_and_goes_on(monkeypatch):
    from nasby import api, traffic
    times = []

    def flush():
        times.append(time.time())
        if len(times) == 1:
            raise RuntimeError("once")

    monkeypatch.setattr(traffic, "flush", flush)
    monkeypatch.setattr(api, "WRITE_EVERY", 0.01)

    async def run():
        task = asyncio.create_task(api._keep_counting())
        await asyncio.sleep(0.3)
        task.cancel()

    asyncio.run(run())
    assert len(times) > 1

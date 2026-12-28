"""Compressed files (archives.py): looking inside, saving one file out of one, unpacking, passwords, and what a hostile one may not do.

The RARs were made once with `rar` (the tests don't need it); their password is "secret". plain/pw/hidden hold top/a.txt
and top/sub/b.bin (hidden: the names need the password too), vol is 900 bytes in two parts."""
import base64
import io
import json
import logging
import os
import shutil
import stat
import subprocess
import tarfile
import threading
import time
import zipfile

import pytest
from conftest import client, reset_db

PW = "secret"
NEEDS, WRONG = "This one needs a password", "That password doesn't open it"
RARS = {
    "hidden.rar": """
UmFyIRoHAQChnXs8IQQAAAEPyctBRiE2ztni5nBbl3S/2r7jriV6XAjeRzKZ0s7xuAYJ+M24rBA5X5ld4P0qxmX92Gij3yQAeh4FMTlpiY86UgqlqTTUfOeU
5IRgzF6A2moZcBmA9kQJcoQg6/ECU01iPDJSOaqVcFlMhUwN+IE2AWtBU7MtdMwV9xKUsw2QZ1xC94cs6y8VWGlCLimdYnWx4dkuIoymKqHahv8jZDQUapYb
ufsiTBnC0ANStnZMoXsJ6oDvC3ERrT7EFmyIJXWqD4u270lXUJo4GkChQGFq5SgL32QRT7VpUZIfuEu3jgYD9vIBcHJqXGca6u7yeTEYAUHyLFrthLnjvhwi
xngnXV90WXYDCXUgGA+eB7Kdd4TttPnp+wQ+cskuAHdSV6u3W4B4GPSI/YZuSVCEWO67K3u9VE6KyKvrgxZF035OW4U9pNVRy+Ni7Y8xdQy71okoswbKPqHl
PpBFbpFBFhmE79KDYnL9thYqCe19tWyfeSS1dihkf9Nf/m8gw6x/QRso0fRx3Slp28Z4Uq+aTkwPJ6mXsgQJ2GFU8VFYHsJzcmLIMQLcc46PPvS/XX+lbjdW
GuCmeGBnuqRz/xpYDVEmNMUYuHY6ItjH+m5qmp/9CyhjgvbXk8K7Ux9hH8U+7Xn6EmeEXIMyso0p92T9zbWeAst6F6+s5t756u1MoIm1cWp7JZrlKoWKyBm8
1lP0Q0JK3jbOdGJefMn0b02Se9uoWG1HMeIPKJ+d7hWiMDtYZ39EpFFE+Rs3P0mdorUHAfQ93GQEPaDufXPM+hbpsZWsWdmgapdRd6+PQ4U8xJDLZpwEe/ch
VDCWlVkMl18Up1a1sWfJInEI50Ob7oogfccnlmCfPE9n2gPGj08il4B7pUexfVKXNvEk0lhDGuEZR8GXfN0VMbLX2zi72ucjdhjKZ1VrNra9FCh75WoSzWcW
NYT0JNVlzlKnxFwySEcUbfhF+dlQxOOEkzsp7kjyD8MdPUGljghKstKFpFiNWXv4D1VQkiTHOVqJAQRxMDcQ3+RC+5FkWO/NddhxzzcHShdAgBInVxg3Gq+N
Z5ugF4Yb5XpmC1hsEV25gFfu4qSaC8SEIEBJg8KSSS4DqSrZqy5CaYX2qEoY9VkKJJNN+cjJ2Dj8IJXJDjZZoVtxIZ8btDdYZDHAjXN8mOTYY9NWfyUJdoTi
v9wQ6p+obo4NP9UKu48CTwhVo7yYv5DEyy/Bu2QfkSX+p0g7R9K79/LC25bvN6irgvdL3Z7c5v4Dwd1vd11+VvGcWRT1pRaglXeyY3IaoLq/cyIQzIcWWht9
gkU109jOvj0C4ZgfIT1fNou4f9Vg52wD6euXjNMf1Gx0790vOXKApjqqD7VxGmiXOvBbiVAJAa1vBCOmoffE/A==
""",
    "plain.rar": """
UmFyIRoHAQDz4YLrCwEFBwAGAQGAgIAANlMZBSsCAwv0AwT0A6SDAuRqN0eAAAENdG9wL3N1Yi9iLmJpbgoDE62ZMWvV8aEoRCCCPP3m8cJrMPkOx90B5Ih1
NKIPCw0Ew27YDnHg/XewdnDrlAvVM1+XParYYZuR/8kR9XzO1Fi7vyzgN1PJvfoP8BadyVdWdAZmds+wtOuJAsRCadoc9rpm0/i21LEAqeoOdVpcLoIQJCoI
5wePf4k4XrCUI1VRglaLluik/vI6DJ/Fr9dghDeBa90KcwnLShJS5Npw5nIPyqTaHphAbBicJCeemFHVgUIEE2/rVxPBZrEyad1j/DXHl/8Ips2QCVBmp0Wt
222IMcKw+HghFCtEVlVtiaqCvK2uOpV4+kU1pBTQJcJLQK46wSdyKYi6lzrqjTcXlwYHLtM6FGB611I75lV7UTTewZaB9KEzaqIUDQWXo+bIoMwgIKLpOYBu
8LaEXWqdZX64KY8t5S6tdMedFadfopt9qzMvfXAKfM0liSQmCwWUt/zwTjOnJ1hbTEijnDaWQGlIEKFpW5ndUBh+gSDk3IDg6AXKrVeE+AzVCR+1RkBGhI3L
zVgtd/gDWqLgc3qg/fVz06yMcBgkvFFon5iZvlTtKz/BWk+A2m8a/cmyxFQULoIziCpHKeN7w93LVKbgQPlsPdzRPJeOf8ECYeAKD3yFaViRS2aLn4DkVrb7
1z5qxGiRNww8BpdFJr+f37alAD/i5rOczK38OcHDaAFdsaShJwIDC5EABJEApIMC4JyRtYAAAQl0b3AvYS50eHQKAxOtmTFrAIHTJ2hlbGxvIGZyb20gYSBy
YXIKWyN5Lh8CAwsAAQDtgwGAAAEHdG9wL3N1YgoDE62ZMWsAnIooppjgJRsCAwsAAQDtgwGAAAEDdG9wCgMTrZkxawCB0ycdd1ZRAwUEAA==
""",
    "pw.rar": """
UmFyIRoHAQDz4YLrCwEFBwAGAQGAgIAAxnwFcFwCAzywBAT0A6SDAm6gNKOAAwENdG9wL3N1Yi9iLmJpbjABAAMPyIlfBPd/aQ/p6wRxwenx3WCjoJeeYM3+
WYBoKr3c4bDNBzmTTjVqv6vLwVsKAxOtmTFr1fGhKMfHWfMhUqkzNTCP7u6DI65aFPZSKZuTt5SDTP1msmbjTIdKq363+/Qy5tx+VEarQ29s9vkcplD22rTs
3B3/A8PVEqjHHDxsmiZMhosZC3EtJywLBFdYzHe06YpZu7ZxUraCmSD+n6x0QegpMagfmUp0jjf3+rh0ctawaYsI5LaomFe7yH3mIskuk4p0tSbr05tSxvUo
zGUO6mR5Xv/Yg+VlErA8F2V88k4UeA48rraUr/jT/ykNhE93Cy982M+DIvL7PEm58K7gEDWn/DPone3Vf8tpGK7E/JvvMScmrVm1xXyKelvezF4ZwwakOyYz
qClbcxlPX6v4yUm16TdejJhnTo7W70y4KpVelb31FZFe+l2XTFwHGqBGMoyeXB4DrKbjR1wadEqmrxhIRM1cTLY2L7ppdvUOJbMcLI0qjLo5mr7hsTe+gVm9
q0GzI1BvWlIy127aKd9y8B+kyT6pqXuuAUtdSXTKAL7taUNEhC5Zl6OHxfcF5cepWH8g8oEw0esI9yW38nRlm8LW6lml+SX0MX8j97D/8OAfIxijvsHgYilD
Nd23X86l8Ka5kRiZAnnh1OxNgsRYUy7V1u6yTHFMZ7u4tDbiGGLbwuMxW+0QELsMmvh4fi4/nm9OJZmiw+gG4NCLHsTEa+NRbWisroHqXTlLCcYupCiJJ2kc
nXmw1dcziXJutmjx4Yw6p/mjW0YC+paD9urjfUtqH+DOQN+64SAYogLAv2p516639dZ+hkAuLFgCAzygAASRAKSDAu7nYiuAAwEJdG9wL2EudHh0MAEAAw/I
iV8E939pD+nrBHHB6fHdCQeAvhOAZ7AUUhloiDYNX80HOZNONWq/q8vBWwoDE62ZMWsAgdMnEX577dOGrwVyCXH6c3a3KkHXqpQds4FwzASKs/NY4jtbI3ku
HwIDCwABAO2DAYAAAQd0b3Avc3ViCgMTrZkxawCciiimmOAlGwIDCwABAO2DAYAAAQN0b3AKAxOtmTFrAIHTJx13VlEDBQQA
""",
    "vol.part1.rar": """
UmFyIRoHAQBt4SgnCwEFBwEGAQGAgIAAmUiOUCUCEwvPBgSEB6SDAvIJchqAAAEHYmlnLmJpbgoDE7qZMWsd5vowAAcOFRwjKjE4P0ZNVFtiaXB3foWMk5qh
qK+2vcTL0tng5+71AQgPFh0kKzI5QEdOVVxjanF4f4aNlJuiqbC3vsXM09rh6O/2AgkQFx4lLDM6QUhPVl1ka3J5gIeOlZyjqrG4v8bN1Nvi6fD3AwoRGB8m
LTQ7QklQV15lbHN6gYiPlp2kq7K5wMfO1dzj6vH4BAsSGSAnLjU8Q0pRWF9mbXR7gomQl56lrLO6wcjP1t3k6/L5BQwTGiEoLzY9REtSWWBnbnV8g4qRmJ+m
rbS7wsnQ197l7PP6Bg0UGyIpMDc+RUxTWmFob3Z9hIuSmaCnrrW8w8rR2N/m7fQABw4VHCMqMTg/Rk1UW2JpcHd+hYyTmqGor7a9xMvS2eDn7vUBCA8WHSQr
MjlAR05VXGNqcXh/ho2Um6KpsLe+xczT2uHo7/YCCRAXHiUsMzpBSE9WXWRrcnmAh46VnKOqsbi/xs3U2+Lp8PcDChEYHyYtNDtCSVBXXmVsc3qBiI+WnaSr
srnAx87V3OPq8fgECxIZICcuNTxDSlFYX2ZtdHuCiZCXnqWss7rByM/W3eTr8vkFDBMaISgvNj1ES1JZYGdudXyDipGYn6attLvCydDX3uXs8/oGDRQbIikw
Nz5FTFNaYWhvdn2Ei5KZoKeutbzDytHY3+bt9AAHDhUcIyoxOD9GTVRbYmlwd36FjJOaoaivtr3Ey9LZ4Ofu9QEIDxYdJCsyOUBHTlVcY2pxeH+GjZSboqmw
t77FzNPa4ejv9gIJEBceJSwzOkFIT1ZdZGtyeYCHjpWco6qxuL/GzdTb4unw9wMKERgfJi00O0JJUFdeZWxzeoGIj5adpKuyucDHztXc4+rx+AQLEhkgJy41
PENKUVhfZm10e4KJkJeepayzusHIz9bd5Ovy+QUMExohKC82PURLUllgZ251fIOKkZifpq20u8LJ0Nfe5ezz+gYNFBsiKTA3PkVMU1phaG92fYSLkpmgp661
vMPK0djf5u30AAcOFRwjKjE4P0ZNVFtiaXB3foWMk5qhqK+2vcTL0tng5+71AQgPFh0kKzI5QEdOVVxjanF4f4aNlJuiqbC3vsXM09rh6O/2AgkQFx4lLDM6
QUhPVl1ka3J5gIeOlYtHUSYDBQQB
""",
    "vol.part2.rar": """
UmFyIRoHAQCpwsTKDAEFBwMBBgEBgICAAFwYwh0lAgsLtQAEhAekgwKfi9hJgAABB2JpZy5iaW4KAxO6mTFrHeb6MJyjqrG4v8bN1Nvi6fD3AwoRGB8mLTQ7
QklQV15lbHN6gYiPlp2kq7K5wMfO1dzj6vH4BAsSHXdWUQMFBAA=
""",
}


def _rar(name):
    return base64.b64decode(RARS[name])


def _zip(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, body in entries:
            z.writestr(name, body)
    return out.getvalue()


def _link(name, target, sym=True):
    i = tarfile.TarInfo(name)
    i.type, i.linkname = (tarfile.SYMTYPE if sym else tarfile.LNKTYPE), target
    return i


def _tar(entries, mode="w"):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as t:
        for e in entries:
            if isinstance(e, tarfile.TarInfo):
                t.addfile(e)
            else:
                i = tarfile.TarInfo(e[0])
                i.size, i.mode, i.mtime = len(e[1]), 0o4755, 1_600_000_000
                t.addfile(i, io.BytesIO(e[1]))
    return out.getvalue()


@pytest.fixture
def make(tmp_path_factory):
    def made(kind, *switches, **k):
        src = tmp_path_factory.mktemp("made")
        files = k.get("files", (("top/a.txt", b"hello\n"), ("top/sub/b.bin", b"b" * 100)))
        for name, body in files:
            (src / "in" / name).parent.mkdir(parents=True, exist_ok=True)
            (src / "in" / name).write_bytes(body)
        out = src / "out.bin"
        subprocess.run(["7z", "a", f"-t{kind}", *switches, str(out), *sorted({f[0].split("/")[0] for f in files})],
                       cwd=src / "in", check=True, stdout=subprocess.DEVNULL)
        return out.read_bytes()
    return made


@pytest.fixture
def nas(monkeypatch, tmp_path):
    from onenas import archives, config, db, scanner
    reset_db()
    cl = client(())
    root = tmp_path / "nas"
    root.mkdir()
    monkeypatch.setattr(config, "DATA_ROOT", str(root))
    monkeypatch.setattr(archives, "WATCH", 0.05)
    monkeypatch.setattr(archives, "SPARE", 1 << 20)
    archives.JOBS.clear()

    class Nas:
        api = cl

        def __init__(self):
            self.root = root

        def put(self, path, data):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(data)
            with db.connect() as c:
                return scanner.index_one(c, path)

        def look(self, iid, password=None, as_=None):
            return (as_ or cl).post(f"/api/items/{iid}/archive", json={"password": password} if password else {})

        def unpack(self, iid, as_=None, **body):
            r = (as_ or cl).post(f"/api/items/{iid}/unpack", json=body)
            assert r.status_code == 200, r.text
            return self.wait(r.json()["id"], as_)

        def wait(self, job, as_=None):
            for _ in range(600):
                j = (as_ or cl).get(f"/api/unpack/{job}").json()
                if j["state"] not in ("waiting", "running"):
                    return j
                time.sleep(0.02)
            raise AssertionError("never ended")

        def tree(self):
            """Everything on the NAS: files with what's in them, folders with a slash."""
            out = {}
            for d, ds, fs in os.walk(root):
                for n in ds:
                    out[os.path.relpath(os.path.join(d, n), root) + "/"] = None
                for n in fs:
                    p = os.path.join(d, n)
                    assert stat.S_ISREG(os.lstat(p).st_mode), p
                    out[os.path.relpath(p, root)] = open(p, "rb").read()
            return out

        def rows(self, sql, *a):
            with db.connect() as c:
                return c.execute(sql, a).fetchall()
    yield Nas()
    for j in archives.JOBS.values():
        j.stop.set()


A, B = "top/a.txt", "top/sub/b.bin"


def test_config_and_listing(nas):
    assert {".zip", ".rar", ".7z", ".001"} <= set(nas.api.get("/api/config").json()["archive_exts"])
    iid = nas.put("d/x.zip", _zip([(A, b"hello\n"), ("__MACOSX/top/._a.txt", b"j"), ("top/.DS_Store", b"j"), ("top/sub/", b"")]))
    r = nas.look(iid).json()
    assert (r["format"], r["count"], r["size"], r["locked"], r["needs_password"], r["cut"]) == ("zip", 1, 6, False, False, False)
    assert [(f["path"], f["size"], f["locked"]) for f in r["files"]] == [(A, 6, False)] and r["files"][0]["modified"][4] == "-"
    for name, data in (("d/t.tar.gz", _tar([(A, b"hello\n")], "w:gz")), ("d/t.tar", _tar([(A, b"hello\n")]))):
        r = nas.look(nas.put(name, data)).json()
        assert [f["path"] for f in r["files"]] == [A] and r["format"] == "tar", r
    assert nas.look(nas.put("d/plain.rar", _rar("plain.rar"))).json()["count"] == 2
    bad = nas.look(nas.put("d/bad.zip", b"not a zip at all"))
    assert bad.status_code == 400 and "damaged" in bad.json()["detail"]
    assert nas.look(nas.put("d/a.txt", b"x")).status_code == 400


@pytest.mark.parametrize("kind", ["zip", "zip-aes", "7z", "rar", "rar-hidden"])
def test_passwords(nas, make, kind):
    data = {"zip": lambda: make("zip", "-psecret"), "zip-aes": lambda: make("zip", "-psecret", "-mem=AES256"),
            "7z": lambda: make("7z", "-psecret", "-mhe=on"), "rar": lambda: _rar("pw.rar"), "rar-hidden": lambda: _rar("hidden.rar")}[kind]()
    iid = nas.put(f"d/x.{kind.split('-')[0]}", data)
    hidden = kind in ("7z", "rar-hidden")
    r = nas.look(iid).json()
    assert r["locked"] and r["needs_password"] == hidden and (r["files"] == []) == hidden
    r = nas.look(iid, "nope")
    assert (r.status_code, r.json()["detail"]) == (400, WRONG)
    r = nas.look(iid, PW).json()
    assert sorted(f["path"] for f in r["files"]) == [A, B] and r["locked"] and not r["needs_password"]
    for body, said in (({"path": A}, NEEDS), ({"path": A, "password": "nope"}, WRONG)):
        got = nas.api.post(f"/api/items/{iid}/archive/file", json=body)
        assert got.status_code == 400 and got.json()["detail"] == (said), got.text
    got = nas.api.post(f"/api/items/{iid}/archive/file", json={"path": A, "password": PW})
    assert got.status_code == 200 and got.content.startswith(b"hello")
    before = nas.tree()
    for body, said in (({}, NEEDS), ({"password": "nope"}, WRONG)):
        j = nas.unpack(iid, **body)
        assert (j["state"], j["password"], j["error"]) == ("failed", True, said), j
        assert nas.tree() == before
    j = nas.unpack(iid, password=PW)
    assert (j["state"], j["path"], j["is_folder"], j["files"]) == ("done", "d/top", True, 2), j
    assert nas.tree()["d/top/a.txt"].startswith(b"hello") and nas.tree()[f"d/x.{kind.split('-')[0]}"] == data


def test_the_password_is_nowhere_but_on_stdin(nas, make, monkeypatch, caplog):
    from onenas import archives
    secret = "Zebra-9911-quartz"
    calls, real = [], subprocess.Popen

    def popen(argv, **k):
        calls.append((list(argv), dict(k.get("env") or {})))
        return real(argv, **k)
    monkeypatch.setattr(archives.subprocess, "Popen", popen)
    caplog.set_level(logging.DEBUG)
    iid = nas.put("x.7z", make("7z", f"-p{secret}", "-mhe=on"))
    calls.clear()
    said = [nas.look(iid, secret).text, json.dumps(nas.unpack(iid, password=secret)),
            json.dumps(nas.unpack(iid, password=secret + "x"))]
    assert nas.api.post(f"/api/items/{iid}/archive/file", json={"path": A, "password": secret}).status_code == 200
    assert len(calls) >= 6 and secret not in json.dumps(calls)
    jobs = [vars(j) for j in archives.JOBS.values()]
    rows = nas.rows("SELECT detail FROM activity")
    assert secret not in " ".join(said) + repr(jobs) + repr(rows) + caplog.text
    for bad in ("a\nb", "x" * 1025, 5):
        assert nas.api.post(f"/api/items/{iid}/unpack", json={"password": bad}).status_code == 400


def test_where_it_goes(nas):
    iid = nas.put("d/x.zip", _zip([(A, b"one"), (B, b"two"), ("top/c.txt", b"three")]))
    j = nas.unpack(iid, paths=[B])
    assert (j["state"], j["path"], j["total"], j["files"], j["written"]) == ("done", "d/top", 3, 1, 3), j
    assert [p for p in nas.tree() if p.startswith("d/top/")] == ["d/top/", "d/top/sub/", "d/top/sub/b.bin"]
    assert nas.unpack(iid)["path"] == "d/top (2)"                       # never into or over what's there
    assert nas.tree()["d/top (2)/c.txt"] == b"three" and "d/top/c.txt" not in nas.tree()
    assert nas.api.post(f"/api/items/{iid}/unpack", json={"paths": ["nope"]}).status_code == 400
    one = nas.put("d/one.zip", _zip([("letter.txt", b"new")]))
    nas.put("d/letter.txt", b"mine")
    j = nas.unpack(one)
    assert (j["path"], j["is_folder"]) == ("d/letter (2).txt", False) and nas.tree()["d/letter.txt"] == b"mine"
    many = nas.put("d/Papers.tar.gz", _tar([("a.txt", b"a"), ("b.txt", b"b"), ("we?rd:.txt", b"c"), (".onenas-upload-x", b"d")], "w:gz"))
    j = nas.unpack(many)
    assert (j["state"], j["path"], j["is_folder"]) == ("done", "d/Papers", True), j
    assert sorted(os.listdir(nas.root / "d/Papers")) == ["a.txt", "b.txt", "we_rd_.txt"]
    st = os.stat(nas.root / "d/Papers/a.txt")
    assert not st.st_mode & 0o7111 and st.st_mtime == 1_600_000_000     # no setuid, and its own date
    assert os.stat(nas.root / "d/Papers").st_mode == os.stat(nas.root / "d").st_mode
    paths = {r["path"] for r in nas.rows("SELECT path FROM items")}
    assert {"d/Papers/a.txt", "d/top/sub/b.bin", "d/letter (2).txt"} <= paths
    assert {"d/Papers/b.txt", "d/letter (2).txt"} <= {r["path"] for r in nas.rows("SELECT path FROM file_events WHERE kind = 'added'")}
    assert nas.rows("SELECT 1 FROM activity WHERE detail = %s", "Unpacked Papers.tar.gz into d/Papers")
    empty = nas.put("d/empty.zip", _zip([(".DS_Store", b"x")]))
    j = nas.unpack(empty)
    assert (j["state"], j["error"]) == ("failed", "There's nothing in it")
    assert not [p for p in nas.tree() if ".onenas-" in p]


@pytest.mark.parametrize("name", ["x.zip", "x.tar", "x.tar.gz"])
def test_nothing_gets_out(nas, tmp_path, name):
    out = tmp_path / "outside"
    out.mkdir()
    (out / "victim").write_bytes(b"theirs")
    names = ["../../up.txt", str(out / "abs.txt"), "a/../../../dd.txt"]
    if name == "x.zip":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for link, target in (("lnk", str(out)), ("rel", "../../outside")):
                i = zipfile.ZipInfo(link)
                i.create_system, i.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
                z.writestr(i, target)
                z.writestr(f"{link}/through.txt", "gotcha")
            for n in names:
                z.writestr(n, "x")
        data = buf.getvalue()
    else:
        entries = [_link("lnk", str(out)), _link("rel", "../../outside"), ("lnk/through.txt", b"gotcha"), ("rel/through.txt", b"gotcha"),
                   _link("hard", str(out / "victim"), sym=False), _link("hard2", "../../outside/victim", sym=False),
                   _link("alone", "/etc/passwd"), *((n, b"x") for n in names)]
        data = _tar([*entries, ("hard", b"written through it?"), ("hard2", b"and this?")], "w:gz" if name.endswith("gz") else "w")
    j = nas.unpack(nas.put(f"d/{name}", data))
    assert j["state"] == "done", j
    assert os.listdir(out) == ["victim"] and (out / "victim").read_bytes() == b"theirs" and os.stat(out / "victim").st_nlink == 1
    assert sorted(os.listdir(tmp_path)) == ["nas", "outside"] and os.listdir(nas.root) == ["d"]
    got = nas.tree()                                                    # (which fails on any link or other odd thing)
    assert not [p for p in got if ".onenas-" in p or "passwd" in p or p.endswith("alone")]
    assert all(p.startswith(("d/x/", f"d/{name}")) or p == "d/" for p in got), got


def _nothing_left(nas, j, before, said):
    assert j["state"] == "failed" and said in j["error"], j
    assert nas.tree() == before


def test_too_big_for_what_it_says_or_for_the_drive(nas, monkeypatch):
    from onenas import archives
    iid = nas.put("x.zip", _zip([("a", b"z" * 100_000), ("b", b"z")]))
    before = nas.tree()
    real = shutil.disk_usage
    monkeypatch.setattr(archives.shutil, "disk_usage", lambda p: real(p)._replace(free=50_000))
    monkeypatch.setattr(archives, "SPARE", 1)
    r = nas.api.post(f"/api/items/{iid}/unpack", json={})
    assert r.status_code == 507 and r.json()["detail"].startswith("There isn't room for it: it needs")
    left = iter([10**12])                                              # room when asked, gone while it's unpacked
    monkeypatch.setattr(archives.shutil, "disk_usage", lambda p: real(p)._replace(free=next(left, 0)))
    _nothing_left(nas, nas.unpack(iid), before, "room")
    monkeypatch.setattr(archives.shutil, "disk_usage", real)
    monkeypatch.setattr(archives, "OVER", 0)
    monkeypatch.setattr(archives, "_total", lambda shown: 10)          # an archive that lies about its size
    _nothing_left(nas, nas.unpack(iid), before, "bigger than it says")
    monkeypatch.setattr(archives, "MOST_ENTRIES", 1)
    assert "too many" in nas.api.post(f"/api/items/{iid}/unpack", json={}).json()["detail"]


def test_cancel_and_waiting(nas, monkeypatch):
    from onenas import archives
    iid = nas.put("x.zip", _zip([("a", b"a")]))
    before = nas.tree()
    slots = threading.Semaphore(0)
    monkeypatch.setattr(archives, "_slots", slots)
    j = nas.api.post(f"/api/items/{iid}/unpack", json={}).json()
    assert j["state"] == "waiting"
    assert nas.api.post(f"/api/unpack/{j['id']}/cancel").status_code == 200
    assert nas.wait(j["id"])["state"] == "cancelled" and nas.tree() == before
    real = archives._start

    def slow(command, *a, **k):                                        # a 7z that writes and never ends
        if command != "x":
            return real(command, *a, **k)
        errors = open(os.devnull, "w+b")
        return subprocess.Popen(["sh", "-c", "echo half > half; exec sleep 60"], cwd=k["cwd"], start_new_session=True), errors
    monkeypatch.setattr(archives, "_start", slow)
    slots.release()
    j = nas.api.post(f"/api/items/{iid}/unpack", json={}).json()
    for _ in range(300):
        if nas.api.get(f"/api/unpack/{j['id']}").json()["written"]:
            break
        time.sleep(0.02)
    now = nas.api.get(f"/api/unpack/{j['id']}").json()
    assert now["state"] == "running" and now["written"] == 5, now
    assert [p for p in os.listdir(nas.root) if p.startswith(".onenas-unpack-")]
    nas.api.post(f"/api/unpack/{j['id']}/cancel")
    assert nas.wait(j["id"])["state"] == "cancelled" and nas.tree() == before

    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(archives, "_start", real)
    monkeypatch.setattr(archives, "_tidy", broken)
    slots.release()
    _nothing_left(nas, nas.unpack(iid), before, "couldn't be unpacked")


def test_who_may(nas, make):
    from onenas import auth, db, rights
    from onenas import api
    from fastapi.testclient import TestClient

    def account(name, on=(), level="viewer", folders=()):
        role, disabled = rights.legacy(level, on, list(folders), None, False)
        v = {"name": name, "pw_hash": auth.hash_password("Probe-Horse-77-Long"), "level": level, "rights": list(on), "folders": list(folders), "role": role, "disabled": disabled}
        with db.connect() as c:
            c.execute(f"INSERT INTO users ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))})", list(v.values()))
        (nas.root / "Users" / name).mkdir(parents=True, exist_ok=True)
        auth.reset_limits()
        t = TestClient(api.app)
        assert t.post("/api/login", json={"name": name, "password": "Probe-Horse-77-Long"}).status_code == 200
        return t
    bob, ann = account("Bob"), account("Ann", ("add",), "editor")
    data = _zip([("a.txt", b"a")])
    shared, hers = nas.put("Shared/x.zip", data), nas.put("Users/Ann/x.zip", data)
    assert nas.look(shared, as_=bob).status_code == 200
    assert bob.post(f"/api/items/{shared}/archive/file", json={"path": "a.txt"}).content == b"a"
    before = nas.tree()
    r = bob.post(f"/api/items/{shared}/unpack", json={})
    assert r.status_code == 403 and "can't add" in r.json()["detail"] and nas.tree() == before
    for url in ("archive", "archive/file", "unpack"):
        assert bob.post(f"/api/items/{hers}/{url}", json={"path": "a.txt"}).status_code == 404
    j = nas.unpack(hers, as_=ann)
    assert (j["state"], j["path"]) == ("done", "Users/Ann/a.txt"), j
    for other in (bob, nas.api):
        assert other.get(f"/api/unpack/{j['id']}").status_code == 404
        assert other.post(f"/api/unpack/{j['id']}/cancel").status_code == 404
    # Kept to a folder, with every switch on: what's in there, and nothing beside it
    cat = account("Cat", rights.RIGHTS, "editor", ["Shared"])
    beside = nas.put("Other/x.zip", data)
    assert nas.look(shared, as_=cat).status_code == 200 and nas.unpack(shared, as_=cat)["path"] == "Shared/a.txt"
    for url in ("archive", "archive/file", "unpack"):
        assert cat.post(f"/api/items/{beside}/{url}", json={"path": "a.txt"}).status_code == 404
    assert "Other/a.txt" not in nas.tree()


def test_locked_folder(nas, monkeypatch):
    from onenas import archives, db
    iid = nas.put("Vault/x.zip", _zip([("a", b"a")]))

    def lock():
        with db.connect() as c:
            db.set_state(c, "locked_folders", json.dumps(["Vault"]))
    before = nas.tree()
    real = archives._tidy

    def meanwhile(*a):
        real(*a)
        lock()                                                        # locked while it was being unpacked
    monkeypatch.setattr(archives, "_tidy", meanwhile)
    j = nas.unpack(iid)
    assert j["state"] == "failed" and nas.tree() == before, j
    r = nas.api.post(f"/api/items/{iid}/unpack", json={})
    assert r.status_code in (400, 404) and nas.tree() == before


def test_one_file(nas, monkeypatch):
    from onenas import archives
    iid = nas.put("x.zip", _zip([("in/räk €.html", b"<script>"), ("@x", b"at"), ("*", b"star")]))
    r = nas.api.post(f"/api/items/{iid}/archive/file", json={"path": "in/räk €.html"})
    assert r.status_code == 200 and r.content == b"<script>"
    assert r.headers["content-type"] == "application/octet-stream" and r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"] == "attachment; filename*=utf-8''r%C3%A4k%20%E2%82%AC.html"
    for path, body in (("@x", b"at"), ("*", b"star")):                  # not a list file, not a wildcard
        assert nas.api.post(f"/api/items/{iid}/archive/file", json={"path": path}).content == body
    assert nas.api.post(f"/api/items/{iid}/archive/file", json={"path": "nope"}).status_code == 404
    gz = nas.put("t.tgz", _tar([(A, b"hello")], "w:gz"))
    assert nas.api.post(f"/api/items/{gz}/archive/file", json={"path": A}).content == b"hello"
    monkeypatch.setattr(archives, "MOST_ONE_FILE", 2)
    r = nas.api.post(f"/api/items/{iid}/archive/file", json={"path": "*"})
    assert r.status_code == 413 and "Unpack it instead" in r.json()["detail"]


def test_parts_and_no_7z(nas, monkeypatch):
    from onenas import archives
    first, later = nas.put("vol.part1.rar", _rar("vol.part1.rar")), nas.put("vol.part2.rar", _rar("vol.part2.rar"))
    assert nas.look(first).json()["count"] == 1
    r = nas.look(later)
    assert r.status_code == 400 and "vol.part1.rar" in r.json()["detail"]
    os.unlink(nas.root / "vol.part2.rar")
    before = nas.tree()
    j = nas.api.post(f"/api/items/{first}/unpack", json={})
    said = j.json()["detail"] if j.status_code != 200 else nas.wait(j.json()["id"])["error"]
    assert said == "A part of it is missing: vol.part2.rar" and nas.tree() == before
    monkeypatch.setattr(archives.shutil, "which", lambda name: None)
    r = nas.look(first)
    assert r.status_code == 501 and r.json()["detail"] == "This Nasby can't open compressed files yet: update it"


def test_a_tar_that_ends_before_its_file_does(nas):
    """The program that takes the compression off is cut short then (SIGPIPE), which is no failure: it was one now and then."""
    import gzip
    body = gzip.compress(_tar([("pad/a.txt", b"hello"), ("pad/b.txt", b"there")]) + b"\0" * (40 << 20), 1)
    iid = nas.put("Docs/Pad.tar.gz", body)
    assert [f["path"] for f in nas.look(iid).json()["files"]] == ["pad/a.txt", "pad/b.txt"]
    j = nas.unpack(iid)
    assert (j["state"], j["error"], j["path"]) == ("done", None, "Docs/pad")
    assert nas.tree()["Docs/pad/b.txt"] == b"there"
    r = nas.api.post(f"/api/items/{iid}/archive/file", json={"path": "pad/a.txt"})
    assert (r.status_code, r.content) == (200, b"hello")
    # One that's really cut off is said to be
    whole = gzip.compress(_tar([("a.bin", os.urandom(300_000)), ("b.txt", b"x")]))
    assert nas.unpack(nas.put("Docs/Cut.tar.gz", whole[:150_000]))["state"] == "failed"
    assert not [p for p in nas.tree() if ".onenas-" in p]


@pytest.mark.parametrize("mode,name", [("w", "Links.tar"), ("w:gz", "Links.tar.gz")])
def test_links_are_left_out_and_told_of(nas, mode, name):
    j = nas.unpack(nas.put(f"Docs/{name}", _tar([("t/a.txt", b"hello"), _link("t/there", "a.txt"), _link("t/same", "t/a.txt", sym=False)], mode)))
    assert (j["state"], j["left_out"]) == ("done", 1), j
    # A second name for a file in it is a file (tar writes the same file twice so)
    assert {p: b for p, b in nas.tree().items() if p.startswith("Docs/t/")} == {"Docs/t/": None, "Docs/t/a.txt": b"hello", "Docs/t/same": b"hello"}


def test_one_that_takes_long_to_look_into(nas, monkeypatch):
    """It says "You can still unpack it", so that has to work: without knowing its size, but with an eye on the drive."""
    from onenas import archives
    iid = nas.put("Docs/Slow.zip", _zip([("a.txt", b"a"), ("b.txt", b"b")]))

    def slow(*a):
        raise archives.Refused(archives.SLOW)
    monkeypatch.setattr(archives, "_listing", slow)
    r = nas.look(iid)
    assert (r.status_code, r.json()["detail"]) == (400, archives.SLOW)
    j = nas.unpack(iid)
    assert (j["state"], j["total"], j["path"]) == ("done", None, "Docs/Slow")


def test_a_password_that_takes_long_to_try(nas, make, monkeypatch):
    """Looking inside a big one shows the names without waiting for that. A wrong one is still told when it's quick."""
    from onenas import archives
    iid = nas.put("Docs/Big.7z", make("7z", f"-p{PW}"))
    real = archives._check_password

    def slow(*a):
        raise archives.Refused(archives.SLOW)
    monkeypatch.setattr(archives, "_check_password", slow)
    assert len(nas.look(iid, PW).json()["files"]) == 2
    monkeypatch.setattr(archives, "_check_password", real)
    assert nas.look(iid, "nope").json()["detail"] == WRONG


def test_a_file_nobody_waits_for_any_more(nas, monkeypatch):
    """A browser that went before the first byte: the program behind it doesn't stay for good."""
    from onenas import accounts, archives
    monkeypatch.setattr(archives, "SENDING_SECONDS", 0.3)
    iid = nas.put("Docs/One.zip", _zip([("big.bin", os.urandom(5 << 20))]))
    token = accounts.CURRENT.set(accounts.OWNER)
    try:
        run, first, name = archives._one(iid, {"path": "big.bin"})
    finally:
        accounts.CURRENT.reset(token)
    assert len(first) == 1 << 20 and name == "big.bin" and run.last.poll() is None
    assert run.last.wait(5) != 0
    run.close()


def test_many_files(nas):
    """A few thousand small ones: in the index at once up to a point, by a scan from there."""
    from onenas import archives
    n = archives.SHOWN + 50
    iid = nas.put("Docs/Many.zip", _zip([(f"d{i % 40}/{i}.txt", b"x%d" % i) for i in range(n)]))
    d = nas.look(iid).json()
    assert (d["count"], len(d["files"]), d["cut"]) == (n, archives.SHOWN, True)
    t = time.monotonic()
    j = nas.unpack(iid)
    assert time.monotonic() - t < 60
    assert (j["state"], j["files"]) == ("done", n)
    assert nas.rows("SELECT count(*) AS n FROM items WHERE path LIKE 'Docs/Many/%%'")[0]["n"] == archives.SHOWN
    assert nas.rows("SELECT value FROM state WHERE key = 'scan_requested'")


def test_one_file_out_of_it_has_its_line_and_a_locked_folders_name_stays_free(nas, monkeypatch):
    """Neither needs 7z: the line in the activity log for a file that's taken out, and that nothing unpacks into the place of a locked folder
    that has been deleted outside Nasby."""
    from types import SimpleNamespace

    from fastapi import HTTPException

    from onenas import api, archives, db
    opened = []
    monkeypatch.setattr(api, "_record_open", lambda iid, request, *a: opened.append(iid))
    api._to_record(SimpleNamespace(method="POST", headers={}), "/api/items/7/archive/file")()
    assert opened == [7]
    (nas.root / "d").mkdir()
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["d/Vault"]))
    with pytest.raises(HTTPException) as no:
        archives._checks("d", "Vault", True)
    assert "still locked" in no.value.detail

"""Run inside the built image (CI), with the 7-Zip a NAS gets, which isn't the version the tests have: does it unpack a RAR5
with a password (7zip-rar, from Debian's non-free), and does a tar made to do harm still come to nothing outside its folder?"""
import base64
import io
import os
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, "/app")
from onenas import archives  # noqa: E402

RAR = """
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
"""

with tempfile.TemporaryDirectory() as d:
    with open(f"{d}/pw.rar", "wb") as f:
        f.write(base64.b64decode(RAR))
    r = subprocess.run(["7z", "x", "-bd", "-y", f"-o{d}/out", f"{d}/pw.rar"], input=b"secret\n", capture_output=True)
    assert r.returncode == 0, r.stdout + r.stderr
    with open(f"{d}/out/top/a.txt", "rb") as f:
        assert f.read() == b"hello from a rar\n"
print("ok: a RAR with a password unpacks")

with tempfile.TemporaryDirectory() as d:
    theirs, out = f"{d}/theirs", f"{d}/a/b/out"
    os.makedirs(theirs)
    os.makedirs(out)
    with open(f"{theirs}/kept.txt", "w") as f:
        f.write("precious")
    with tarfile.open(f"{d}/x.tar", "w") as t:
        def link(name, to, kind):
            i = tarfile.TarInfo(name)
            i.type, i.linkname = kind, to
            t.addfile(i)

        def file(name, body):
            i = tarfile.TarInfo(name)
            i.size = len(body)
            t.addfile(i, io.BytesIO(body))
        link("sym", theirs, tarfile.SYMTYPE)
        file("sym/kept.txt", b"written through a link")
        for n, to in (("hard", f"{theirs}/kept.txt"), ("hard2", "../../../theirs/kept.txt")):
            link(n, to, tarfile.LNKTYPE)
            file(n, b"written through a second name")
        for n in ("../../../theirs/kept.txt", f"{theirs}/kept.txt", "../../../theirs/new.txt"):
            file(n, b"written by its path")
    archives.SPARE = 0
    archives._extract(archives.Job(1, "x.tar"), f"{d}/x.tar", out, [""], [], ["sym"], None)
    archives._tidy(out, d)
    assert os.listdir(theirs) == ["kept.txt"] and open(f"{theirs}/kept.txt").read() == "precious"
    assert os.stat(f"{theirs}/kept.txt").st_nlink == 1 and sorted(os.listdir(d)) == ["a", "theirs", "x.tar"]
    assert not [x for r, ds, fs in os.walk(out) for x in ds + fs if os.path.islink(os.path.join(r, x))]
print("ok: a tar made to do harm wrote nothing outside its folder")

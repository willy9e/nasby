"""Run inside the built image (CI): does its 7z unpack a RAR5 with a password? (7zip-rar, from Debian's non-free.)"""
import base64
import subprocess
import tempfile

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

"""Which country an internet address is in, from a list inside Nasby: nobody is asked.

The list is made when the image is built (get_countries.py) and is two sorted tables, one for each kind of
address: where a stretch of addresses begins, and the two letters of its country, or none. IPv6 is told apart by
its first half, which is as fine as countries get. This file imports nothing of Nasby's, as the build uses it alone."""
import array
import bisect
import ipaddress
import os
import struct
import sys
import threading
import time

FILE = os.environ.get("COUNTRY_LIST", "/app/models/countries.bin")
MAGIC = b"NCL1"
OWN = "-"                       # an address of your own network, or of Tailscale: it's in no country
_lock = threading.Lock()
_list: tuple[array.array, bytes, array.array, bytes] | None = None
_used = 0.0


def pack(v4, v6) -> bytes:
    """The list as a file, from (first address, last address, country) rows, the addresses as numbers."""
    def side(rows, shift, kind):
        starts, codes, after = array.array(kind), bytearray(), 0

        def add(at, code):
            if codes[-2:] != code or not starts:
                starts.append(at)
                codes.extend(code)
        for first, last, code in sorted(rows):
            first, last = max(first >> shift, after), last >> shift
            if last < first:
                continue                            # inside the stretch before it: the first one said stands
            if first > after:
                add(after, b"\0\0")
            add(first, code.upper().encode("ascii")[:2].ljust(2, b"\0"))
            after = last + 1
        if after < 1 << (8 * starts.itemsize):
            add(after, b"\0\0")
        if sys.byteorder == "little":
            starts.byteswap()
        return len(codes) // 2, starts.tobytes() + bytes(codes)
    (n4, b4), (n6, b6) = side(v4, 0, "I"), side(v6, 64, "Q")
    return MAGIC + struct.pack(">II", n4, n6) + b4 + b6


def read(data: bytes):
    if data[:4] != MAGIC:
        raise ValueError("not a list of countries")
    n4, n6 = struct.unpack(">II", data[4:12])
    out, at = [], 12
    for n, kind in ((n4, "I"), (n6, "Q")):
        starts = array.array(kind)
        starts.frombytes(data[at:at + n * starts.itemsize])
        if sys.byteorder == "little":
            starts.byteswap()
        at += n * starts.itemsize
        out += [starts, data[at:at + 2 * n]]
        at += 2 * n
    if at != len(data):
        raise ValueError("the list of countries is cut short")
    return tuple(out)


def _loaded():
    global _list, _used
    _used = time.time()
    if _list is None:
        with _lock:
            if _list is None:
                try:
                    with open(FILE, "rb") as f:
                        _list = read(f.read())
                except (OSError, ValueError, struct.error):
                    _list = (array.array("I"), b"", array.array("Q"), b"")      # no list here: no country is known
    return _list


def rest(idle=600) -> None:
    """Gives the list's memory back when nobody has opened a link for a while."""
    global _list
    if _list is not None and time.time() - _used > idle:
        with _lock:
            _list = None


def find(address: str | None, lists=None) -> str:
    """The country's two letters, OWN, or '' where the list doesn't say (or this isn't an address)."""
    try:
        a = ipaddress.ip_address((address or "").strip().split("%")[0])
    except ValueError:
        return ""
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    if not a.is_global:
        return OWN
    s4, c4, s6, c6 = lists or _loaded()
    starts, codes, n = (s4, c4, int(a)) if a.version == 4 else (s6, c6, int(a) >> 64)
    i = bisect.bisect_right(starts, n) - 1
    code = codes[2 * i:2 * i + 2] if i >= 0 else b""
    return code.decode("ascii") if len(code) == 2 and code != b"\0\0" else ""

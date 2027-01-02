"""Makes the list of countries for shared links' visitors and puts it into the image (run by the Dockerfile).

From sapics/ip-location-db's "user-country" lists (Public Domain Dedication and License; made from the address
registries' records by way of nro.net, routing archives and operators' own geofeeds), as they were at one commit.
Each file is checked against its size and git checksum there. A NAS builds this image itself at every update: if the
files can't be fetched, or aren't what they were, it says so and goes on without the list, and Nasby then knows no
countries, which is better than an update that fails. (CI asks the finished image for a country, so that's noticed.)
"""
import hashlib
import ipaddress
import os
import sys
import time
import urllib.request

import countries

BASE = "https://raw.githubusercontent.com/sapics/ip-location-db/052b6d8da182c4acf68d97f9f609967321cb55eb/user-country/"
FILES = (("user-country-ipv4.csv", 9709817, "d74d40e1fcbf7dfbcbd7c500ce073fb40a40aaa2"),
         ("user-country-ipv6.csv", 17789330, "fea4ae89b23f5907aed74bbb08fd6b192c66fe8f"))


def rows(name, size, want):
    data, until = b"", time.time() + 600                 # (a line that trickles doesn't hold the build up for ever)
    with urllib.request.urlopen(BASE + name, timeout=60) as r:
        while piece := r.read(1 << 20):
            data += piece
            if time.time() > until or len(data) > size:
                raise SystemExit(f"{name}: it took too long, or is longer than it was")
    got = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    if len(data) != size or got != want:
        raise SystemExit(f"{name}: {len(data):,} bytes with checksum {got}, expected {size:,} with {want}")
    print(f"{name}: {len(data):,} bytes, checksum ok")
    for line in data.decode("ascii").splitlines():
        first, last, code = line.split(",")[:3]
        if len(code) == 2:
            yield int(ipaddress.ip_address(first)), int(ipaddress.ip_address(last)), code


def make(out):
    packed = countries.pack(*(rows(*f) for f in FILES))
    lists = countries.read(packed)
    for address in ("8.8.8.8", "2001:4860:4860::8888"):
        if countries.find(address, lists) != "US":
            raise SystemExit(f"the list puts {address} in {countries.find(address, lists)!r}, not in the US")
    if min(len(lists[0]), len(lists[2])) < 50000:
        raise SystemExit("the list of countries came out far too short")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "countries.bin"), "wb") as f:
        f.write(packed)
    print(f"countries.bin: {len(packed):,} bytes, {len(lists[0]):,} and {len(lists[2]):,} stretches of addresses")


try:
    make(sys.argv[1] if len(sys.argv) > 1 else "models")
except (Exception, SystemExit) as e:
    print(f"NO LIST OF COUNTRIES in this image: {e}. Shared links will say that a visitor's country isn't known.")

"""Starts the web server, on two ports: OneNAS on 8080, and on 8090 only what somebody was sent a link to (door.py).

    python -m onenas.serve
"""
import logging
import socket
import sys

import uvicorn

from . import door

log = logging.getLogger("onenas.serve")


def _bind(host: str, port: int) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((host, port))
    except OSError:
        s.close()
        raise
    return s


def listen(host: str, port: int) -> list[socket.socket]:
    socks = [_bind(host, port)]
    try:
        socks.append(_bind(host, door.LINKS_PORT))
    except OSError as e:                 # only with the NAS's own network, where something else may have it. OneNAS itself still starts
        log.warning("Port %s is taken, so shared links have no door of their own: %s", door.LINKS_PORT, e)
    return socks


def main(host: str = "0.0.0.0", port: int = 8080) -> None:
    server = uvicorn.Server(uvicorn.Config("onenas.api:app", host=host, port=port, access_log=False))
    server.run(sockets=listen(host, port))
    if not server.started:
        sys.exit(3)                      # as uvicorn's own command does, so Docker starts it again


if __name__ == "__main__":
    main()

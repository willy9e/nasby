"""The Assistants extension (nasby.mcpb): the zip and its manifest, and the Node script run against a stand-in
for Nasby. The script runs with Node if there is one, else with VS Code's (ELECTRON_RUN_AS_NODE), else the test is skipped."""
import http.server
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import zipfile

import pytest

from conftest import ROOT  # noqa: F401  (conftest puts app/ on the path)

KEY = "nsb-test-key-7f3a"
VSCODE = "/Applications/Visual Studio Code.app/Contents/MacOS/Code"
URL = "https://nasby.example.test/mcp"

_spec = importlib.util.spec_from_file_location(
    "assistants_extension", os.path.join(ROOT, "addons", "assistants", "addon_assistants", "extension.py"))
ext = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ext)


# ---------------------------------------------------------------- the zip and its manifest
def test_zip_has_manifest_and_script():
    z = zipfile.ZipFile(io.BytesIO(ext.build(URL)))
    assert sorted(z.namelist()) == ["manifest.json", "server/index.js"]
    m = json.loads(z.read("manifest.json"))
    assert m["manifest_version"] == "0.3"
    assert m["name"] == "nasby" and m["display_name"] == "Nasby"
    from onenas import __version__
    assert m["version"] == __version__
    assert m["author"] == {"name": "Nasby"}
    assert m["server"]["type"] == "node" and m["server"]["entry_point"] == "server/index.js"
    cfg = m["server"]["mcp_config"]
    assert cfg["command"] == "node" and cfg["args"] == ["${__dirname}/server/index.js"]
    assert cfg["env"] == {"NASBY_URL": "${user_config.url}", "NASBY_KEY": "${user_config.key}"}
    assert m["tools_generated"] is True
    assert m["compatibility"] == {"platforms": ["darwin", "win32", "linux"], "runtimes": {"node": ">=18"}}


def test_user_config_url_default_and_key_is_sensitive():
    m = json.loads(zipfile.ZipFile(io.BytesIO(ext.build(URL))).read("manifest.json"))
    uc = m["user_config"]
    assert uc["url"]["default"] == URL and uc["url"]["required"] is True
    assert uc["url"]["title"] == "Address"
    assert uc["key"]["sensitive"] is True and uc["key"]["required"] is True
    assert uc["key"]["title"] == "Key"
    assert "default" not in uc["key"]


def test_key_is_never_in_the_file():
    raw = ext.build(URL)
    z = zipfile.ZipFile(io.BytesIO(raw))
    for name in z.namelist():
        assert KEY.encode() not in z.read(name)
    assert KEY.encode() not in raw


def test_same_url_same_bytes():
    assert ext.build(URL) == ext.build(URL)
    assert ext.build(URL) != ext.build("https://other.example.test/mcp")


# ---------------------------------------------------------------- the script, run for real
def _runner():
    """(argv prefix, extra env) for running index.js, or skip."""
    node = shutil.which("node")
    if node:
        return [node], {}
    if os.path.exists(VSCODE):
        return [VSCODE], {"ELECTRON_RUN_AS_NODE": "1"}
    pytest.skip("no node, and no VS Code to run it with")


VERSIONS = {"code": -32022, "message": "Unsupported protocol version", "data": {"supported": ["2025-11-25"], "requested": "2099-01-01"}}


class Stand(http.server.BaseHTTPRequestHandler):
    """Nasby's stand-in: answers /mcp as a server would, and records what came in."""
    seen = []

    def log_message(self, *a):
        pass

    def _body(self):
        return self.rfile.read(int(self.headers.get("content-length") or 0))

    def do_POST(self):
        raw = self._body()
        Stand.seen.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": raw})
        if self.path == "/off":
            return self._send(401, json.dumps({"error": "Turned off in Nasby"}).encode())
        if self.path == "/busy":
            return self._send(429, b"<html>slow down</html>")
        if self.path == "/old":
            return self._send(400, json.dumps({"jsonrpc": "2.0", "id": json.loads(raw)["id"], "error": VERSIONS}).encode())
        if self.path == "/broken":
            return self._send(500, b"oops")
        if self.headers.get("authorization") != "Bearer " + KEY:
            return self._send(401, b"")
        msg = json.loads(raw)
        if "id" not in msg:
            return self._send(202, b"")
        if msg["method"] == "initialize":
            result = {"protocolVersion": "2026-07-28", "capabilities": {}, "serverInfo": {"name": "nasby"}}
        else:
            result = {"tools": [], "echo": msg.get("params")}
        self._send(200, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode())

    def _send(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def nasby(tmp_path):
    Stand.seen = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stand)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    script = tmp_path / "server" / "index.js"
    script.parent.mkdir()
    script.write_bytes(zipfile.ZipFile(io.BytesIO(ext.build(URL))).read("server/index.js"))
    yield {"base": f"http://127.0.0.1:{srv.server_address[1]}", "script": str(script)}
    srv.shutdown()
    srv.server_close()


def run(nasby, chunks, url_path="/mcp", key=KEY, url=None):
    """Feeds the script the chunks, one write each with a pause between, then ends its input.
    Returns (stdout lines as dicts, stderr text)."""
    prefix, extra = _runner()
    env = {**os.environ, **extra, "NASBY_URL": url or (nasby["base"] + url_path), "NASBY_KEY": key}
    p = subprocess.Popen([*prefix, nasby["script"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=env)
    for c in chunks[:-1]:
        p.stdin.write(c)
        p.stdin.flush()
        time.sleep(0.1)
    out, err = p.communicate(chunks[-1], timeout=8)           # closes it too: Python 3.12 doesn't take one that's closed already
    assert p.returncode == 0, err.decode()
    lines = [json.loads(x) for x in out.decode().split("\n") if x]
    return lines, err.decode()


def line(obj):
    return (json.dumps(obj) + "\n").encode()


def test_request_gets_its_answer_and_headers_are_set(nasby):
    msg = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
           "params": {"name": "search files", "arguments": {}, "_meta": {"io.modelcontextprotocol/protocolVersion": "2025-11-25"}}}
    lines, _ = run(nasby, [line(msg)])
    assert len(lines) == 1 and lines[0]["id"] == 7 and lines[0]["result"]["tools"] == []
    h = Stand.seen[-1]["headers"]
    assert h["authorization"] == "Bearer " + KEY
    assert h["accept"] == "application/json, text/event-stream"
    assert h["content-type"] == "application/json"
    assert h["mcp-protocol-version"] == "2025-11-25"
    assert h["mcp-method"] == "tools/call"
    assert h["mcp-name"] == "=?base64?" + "c2VhcmNoIGZpbGVz" + "?="   # a name with a space is encoded
    assert json.loads(Stand.seen[-1]["body"]) == msg


def test_message_split_over_two_writes_is_answered_once(nasby):
    raw = line({"jsonrpc": "2.0", "id": "a", "method": "tools/list"})
    lines, _ = run(nasby, [raw[:9], raw[9:]])
    assert [x["id"] for x in lines] == ["a"]


def test_notification_gets_202_and_nothing_on_stdout(nasby):
    lines, _ = run(nasby, [line({"jsonrpc": "2.0", "method": "notifications/initialized"})])
    assert lines == []
    assert len(Stand.seen) == 1 and Stand.seen[0]["body"]


def test_401_gives_the_servers_own_text(nasby):
    lines, _ = run(nasby, [line({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})], url_path="/off")
    assert lines == [{"jsonrpc": "2.0", "id": 3, "error": {"code": -32000, "message": "Turned off in Nasby"}}]


def test_429_and_500_use_the_plain_sentences(nasby):
    lines, _ = run(nasby, [line({"jsonrpc": "2.0", "id": 1, "method": "x"}), line({"jsonrpc": "2.0", "id": 2, "method": "y"})],
                   url_path="/busy")
    assert {x["id"]: x["error"]["message"] for x in lines} == {1: "Too many requests. Wait a minute.", 2: "Too many requests. Wait a minute."}
    lines, _ = run(nasby, [line({"jsonrpc": "2.0", "id": 4, "method": "x"})], url_path="/broken")
    assert lines[0]["error"]["message"] == "Nasby answered with an error (500)."


def test_an_error_of_the_protocols_own_reaches_the_app_as_it_is(nasby):
    """The app goes by it: told which versions Nasby speaks, it asks again in one of those."""
    lines, _ = run(nasby, [line({"jsonrpc": "2.0", "id": 5, "method": "server/discover"})], url_path="/old")
    assert lines == [{"jsonrpc": "2.0", "id": 5, "error": VERSIONS}]


def _closed_port_url():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}/mcp"


def test_unreachable_gives_the_plain_sentence_and_notifications_stay_silent(nasby):
    lines, err = run(nasby, [line({"jsonrpc": "2.0", "method": "notifications/cancelled"}),
                             line({"jsonrpc": "2.0", "id": 9, "method": "tools/list"})], url=_closed_port_url())
    assert lines == [{"jsonrpc": "2.0", "id": 9, "error": {"code": -32000, "message":
                      "Nasby can't be reached. Is this computer at home or on your Tailscale?"}}]
    assert KEY not in err


def test_key_is_in_no_output(nasby):
    lines, err = run(nasby, [line({"jsonrpc": "2.0", "id": 5, "method": "tools/list"}),
                             line({"jsonrpc": "2.0", "id": 6, "method": "tools/list"})], url_path="/off")
    assert KEY not in json.dumps(lines) and KEY not in err
    lines, err = run(nasby, [line({"jsonrpc": "2.0", "id": 8, "method": "tools/list"})])
    assert KEY not in json.dumps(lines) and KEY not in err


def test_missing_scheme_gets_http(nasby):
    bare = nasby["base"].removeprefix("http://") + "/mcp"
    lines, _ = run(nasby, [line({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})], url=bare)
    assert lines[0]["id"] == 10 and "result" in lines[0]

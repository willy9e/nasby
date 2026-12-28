"""Nasby's desktop extension for the Claude app (nasby.mcpb): a zip with a manifest and a small Node script.

The Claude app talks to server/index.js over stdio, one JSON message per line. The script only passes each
message on: it POSTs it to the Assistants address with the key, and writes the answer back as one line.
Nothing is kept, and the key is never written anywhere but the request's Authorization header.

  build(url) -> the .mcpb bytes. The same url gives the same bytes (fixed timestamps).
"""
import io
import json
import zipfile

from onenas import __version__

# Plain Node, no packages: runs wherever the Claude app has Node 18 or later.
JS = r'''// Nasby's Claude extension: passes each MCP message from the Claude app on to Nasby, and each answer back.
const URL_BASE = (process.env.NASBY_URL || "").trim();
const KEY = process.env.NASBY_KEY || "";
const TIMEOUT_MS = 30000;
const CANT_REACH = "Nasby can't be reached. Is this computer at home or on your Tailscale?";

let protocolVersion = null;   // set by the answer to initialize
let buffer = "";

function base() {
  return /^https?:\/\//i.test(URL_BASE) ? URL_BASE : "http://" + URL_BASE;
}

function send(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

function fail(id, message) {
  if (id === undefined || id === null) {
    // A notification has no answer; say so on stderr only, without the key.
    process.stderr.write(message + "\n");
    return;
  }
  send({ jsonrpc: "2.0", id, error: { code: -32000, message } });
}

// Mcp-Name is plain ASCII when it can be; otherwise it is base64 in the sentinel form.
function mcpName(name) {
  const s = String(name);
  if (/^[\x21-\x7e]+$/.test(s) && !s.startsWith("=?base64?")) return s;
  return "=?base64?" + Buffer.from(s, "utf8").toString("base64") + "?=";
}

function headersFor(msg) {
  const h = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
    "Authorization": "Bearer " + KEY,
  };
  const meta = msg.params && msg.params._meta;
  const version = meta && meta["io.modelcontextprotocol/protocolVersion"];
  if (typeof version === "string" && version) {
    h["MCP-Protocol-Version"] = version;
    h["Mcp-Method"] = String(msg.method);
    if (msg.method === "tools/call" && msg.params && msg.params.name !== undefined) {
      h["Mcp-Name"] = mcpName(msg.params.name);
    }
  } else if (protocolVersion) {
    h["MCP-Protocol-Version"] = protocolVersion;
  }
  return h;
}

// Reads an answer that came as JSON or as server-sent events, and returns the messages in it.
function messagesIn(text, contentType) {
  if (contentType.includes("text/event-stream")) {
    const out = [];
    for (const event of text.split(/\r?\n\r?\n/)) {
      const data = event.split(/\r?\n/)
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5).replace(/^ /, ""))
        .join("\n");
      if (data.trim()) {
        try { out.push(JSON.parse(data)); } catch (e) { /* not a message: skip */ }
      }
    }
    return out;
  }
  return [JSON.parse(text)];
}

async function forward(line, msg) {
  const id = msg.id;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, TIMEOUT_MS);
  try {
    const res = await fetch(base(), {
      method: "POST",
      headers: headersFor(msg),
      body: line,
      signal: controller.signal,
    });
    const text = await res.text();
    if (res.status === 202 || text.trim() === "") return;   // accepted, nothing to answer

    if (!res.ok) {
      let message = null, body = null;
      try { body = JSON.parse(text); } catch (e) { /* not JSON: use the plain sentence */ }
      if (body && body.jsonrpc === "2.0" && body.error && typeof body.error === "object") {
        // The protocol's own no, such as which versions Nasby speaks: the app goes by it, so it gets it as it is
        if (id !== undefined && id !== null) send({ ...body, id });
        return;
      }
      if (res.status === 401 || res.status === 429) {
        if (body && typeof body.error === "string") message = body.error;
        if (message === null) {
          message = res.status === 401 ? "This assistant was turned off in Nasby" : "Too many requests. Wait a minute.";
        }
      } else {
        message = "Nasby answered with an error (" + res.status + ").";
      }
      fail(id, message);
      return;
    }

    let messages;
    try {
      messages = messagesIn(text, res.headers.get("content-type") || "");
    } catch (e) {
      fail(id, "Nasby answered with an error (" + res.status + ").");
      return;
    }
    for (const answer of messages) {
      if (msg.method === "initialize" && answer && answer.result && typeof answer.result.protocolVersion === "string") {
        protocolVersion = answer.result.protocolVersion;
      }
      send(answer);
    }
  } catch (e) {
    if (timedOut) fail(id, "Nasby didn't answer in time.");
    else fail(id, CANT_REACH);
  } finally {
    clearTimeout(timer);
  }
}

function handle(line) {
  let msg;
  try { msg = JSON.parse(line); } catch (e) { return; }   // not JSON: nothing to answer
  if (!msg || typeof msg !== "object") return;
  forward(line, msg);
}

process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  buffer += chunk;
  let at;
  while ((at = buffer.indexOf("\n")) >= 0) {
    const line = buffer.slice(0, at).replace(/\r$/, "");
    buffer = buffer.slice(at + 1);
    if (line.trim() !== "") handle(line);
  }
});
process.stdin.on("end", () => {
  if (buffer.trim() !== "") handle(buffer);
  buffer = "";
  // Open requests finish on their own; with nothing left, Node exits with 0.
  process.exitCode = 0;
});
'''


def build(url: str) -> bytes:
    """The nasby.mcpb file for a Nasby Assistants address: a zip with manifest.json and server/index.js."""
    manifest = {
        "manifest_version": "0.3",
        "name": "nasby",
        "display_name": "Nasby",
        "version": __version__,
        "description": "Search and read the files on your Nasby, and suggest where they belong.",
        "author": {"name": "Nasby"},
        "server": {
            "type": "node",
            "entry_point": "server/index.js",
            "mcp_config": {
                "command": "node",
                "args": ["${__dirname}/server/index.js"],
                "env": {"NASBY_URL": "${user_config.url}", "NASBY_KEY": "${user_config.key}"},
            },
        },
        "user_config": {
            "url": {
                "type": "string",
                "title": "Address",
                "description": "Where Nasby's Assistants page says to connect.",
                "default": url,
                "required": True,
            },
            "key": {
                "type": "string",
                "title": "Key",
                "description": "Nasby shows it once, when you connect an assistant.",
                "sensitive": True,
                "required": True,
            },
        },
        "tools_generated": True,
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"node": ">=18"}},
    }
    files = [
        ("manifest.json", json.dumps(manifest, indent=2).encode("utf-8")),
        ("server/index.js", JS.encode("utf-8")),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    return buf.getvalue()

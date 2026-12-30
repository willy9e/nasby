// Run with Node 20 or newer: node relay/test.mjs. Nothing leaves the computer: Apple is stood in for.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("./worker.js", import.meta.url), "utf8");
let copies = 0;
// A fresh copy each time, so one test's signature and counts can't help another. Loading the text works without a package.json.
const fresh = (more = "") => import("data:text/javascript," + encodeURIComponent(`${source}\n${more}\n// ${copies++}`));
const load = async () => (await fresh()).default;

async function makeKey() {
  const pair = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
  const der = Buffer.from(await crypto.subtle.exportKey("pkcs8", pair.privateKey)).toString("base64");
  const pem = `-----BEGIN PRIVATE KEY-----\n${der.match(/.{1,64}/g).join("\n")}\n-----END PRIVATE KEY-----\n`;
  return { pem, open: pair.publicKey };
}

const key = await makeKey();
const env = { APNS_KEY: key.pem, APNS_KEY_ID: "KEYID00000", APNS_TEAM_ID: "TEAMID0000" };
const token = "ab01".repeat(16);
const data = Buffer.from("made-up ciphertext, long enough to look real").toString("base64");
const good = { token, env: "production", data, high: true };

let calls = [];
let answers = [];
globalThis.fetch = async (url, init) => {
  calls.push({ url, ...init });
  const next = answers.shift() ?? [200];
  if (typeof next === "function") return next(init);
  const [status, reason] = next;
  return new Response(reason === undefined ? null : JSON.stringify({ reason }), { status });
};

const request = (body, path = "/v1/send", method = "POST", headers = {}) =>
  new Request("https://relay.test" + path, {
    method,
    headers,
    body: method === "GET" ? undefined : typeof body === "string" || body instanceof ReadableStream ? body : JSON.stringify(body),
    duplex: "half",
  });

async function send(worker, body, settings = env, ...rest) {
  const response = await worker.fetch(request(body, ...rest), settings);
  const text = await response.text();
  assert(!text.includes(token) && !text.includes(data), "a reply echoed what was sent");
  return { status: response.status, body: JSON.parse(text) };
}

const device = (n) => n.toString(16).padStart(64, "0");
const from = (ip) => ({ "cf-connecting-ip": ip });
const sendFrom = (worker, ip, body = good, settings = env) => send(worker, body, settings, "/v1/send", "POST", from(ip));

// Stands the clock still, and lets a test move it on.
async function clock(test) {
  const real = Date.now;
  let now = real();
  Date.now = () => now;
  try {
    await test((ms) => (now += ms));
  } finally {
    Date.now = real;
  }
}

// A refusal for coming too often: what the NAS and whoever called is told.
async function tooMany(worker, body, ip = "192.0.2.1", settings = env) {
  const sent = request(body, "/v1/send", "POST", from(ip));
  const response = await worker.fetch(sent, settings);
  const text = await response.text();
  assert.equal(response.status, 429);
  assert(!text.includes(body.token) && !text.includes(ip), "a refusal echoed the device or the address");
  assert.match(JSON.parse(text).error, /^Too many .+\.$/);
  assert(text.length <= 120, "the NAS shows only 120 letters of it");
  assert.equal(response.headers.get("cache-control"), "no-store");
  const wait = response.headers.get("retry-after");
  assert(/^\d+$/.test(wait) && wait >= 1 && wait <= 60, `retry-after: ${wait}`);
  return { sent, wait: Number(wait) };
}

const unpack = (jwt) => {
  const [head, claims, signature] = jwt.split(".");
  const json = (s) => JSON.parse(Buffer.from(s, "base64url"));
  return { head: json(head), claims: json(claims), signature: Buffer.from(signature, "base64url"), signed: `${head}.${claims}` };
};
const jwtOf = (call) => call.headers.authorization.replace(/^bearer /, "");
const verifies = (jwt, open) => {
  const { signature, signed } = unpack(jwt);
  return crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, open, signature, new TextEncoder().encode(signed));
};

const tests = {
  async "Apple gets the right address, headers, payload and a signature that verifies"() {
    const worker = await load();
    assert.deepEqual(await send(worker, good), { status: 200, body: { ok: true } });
    const [call] = calls;
    assert.equal(call.url, `https://api.push.apple.com/3/device/${token}`);
    assert.equal(call.method, "POST");
    assert.equal(call.headers["apns-topic"], "app.nasby.ios");
    assert.equal(call.headers["apns-push-type"], "alert");
    assert.equal(call.headers["apns-priority"], "10");
    assert.deepEqual(JSON.parse(call.body), {
      aps: { alert: { title: "Nasby", body: "Something new on your NAS" }, "mutable-content": 1, sound: "default" },
      n: data,
    });
    const jwt = unpack(jwtOf(call));
    assert.deepEqual(jwt.head, { alg: "ES256", kid: "KEYID00000" });
    assert.equal(jwt.claims.iss, "TEAMID0000");
    assert(Math.abs(jwt.claims.iat - Date.now() / 1000) < 5);
    assert.equal(jwt.signature.length, 64);
    assert.doesNotMatch(jwtOf(call), /[+/=]/);
    assert(await verifies(jwtOf(call), key.open));
  },

  async "sandbox, low priority and another topic"() {
    await send(await load(), { ...good, env: "sandbox", high: false }, { ...env, APNS_TOPIC: "test.topic" });
    assert.equal(calls[0].url, `https://api.sandbox.push.apple.com/3/device/${token}`);
    assert.equal(calls[0].headers["apns-priority"], "5");
    assert.equal(calls[0].headers["apns-topic"], "test.topic");
  },

  async "everything else is 404"() {
    const worker = await load();
    for (const [path, method] of [["/v1/send", "GET"], ["/v1/send", "PUT"], ["/", "POST"], ["/v1/send/", "POST"], ["/v2/send", "POST"]])
      assert.equal((await send(worker, good, env, path, method)).status, 404, `${method} ${path}`);
    assert.equal(calls.length, 0);
  },

  async "bad requests are 400 with a sentence and never reach Apple"() {
    const worker = await load();
    const bad = [
      "", "not json", "null", "[]", "7",
      { ...good, token: undefined }, { ...good, token: "a".repeat(63) }, { ...good, token: "a".repeat(201) },
      { ...good, token: "g".repeat(64) }, { ...good, token: token + "/x" }, { ...good, token: [token] },
      { ...good, env: "Production" }, { ...good, env: "toString" }, { ...good, env: ["sandbox"] },
      { ...good, data: "" }, { ...good, data: "abc" }, { ...good, data: "ab c" }, { ...good, data: 1234 },
      { ...good, data: "A".repeat(3504) },
      { ...good, high: undefined }, { ...good, high: "true" }, { ...good, high: 1 },
    ];
    for (const body of bad) {
      const answer = await send(worker, body);
      assert.equal(answer.status, 400, JSON.stringify(body).slice(0, 80));
      assert.match(answer.body.error, /\.$/);
    }
    assert.equal(calls.length, 0);
  },

  async "the longest token and data allowed go through"() {
    const answer = await send(await load(), { ...good, token: "F".repeat(200), data: "A".repeat(3500) });
    assert.equal(answer.status, 200);
  },

  async "the size limit counts bytes, whatever Content-Length says"() {
    const worker = await load();
    const big = JSON.stringify({ ...good, padding: "x".repeat(6000) });
    const lying = await send(worker, big, env, "/v1/send", "POST", { "content-length": "10" });
    assert.equal(lying.status, 400);
    assert.match(lying.body.error, /5 kB/);

    // No length at all, and no end: the worker has to stop reading by itself.
    let pulled = 0;
    let cancelled = false;
    const endless = new ReadableStream({
      pull(controller) {
        if (++pulled > 100) return controller.close();
        controller.enqueue(new Uint8Array(1024).fill(32));
      },
      cancel() {
        cancelled = true;
      },
    });
    assert.match((await send(worker, endless)).body.error, /5 kB/);
    assert(cancelled && pulled < 10, `read ${pulled} kB`);
    assert.equal(calls.length, 0);
  },

  async "missing or unusable secrets are 503 with a sentence"() {
    const worker = await load();
    for (const name of ["APNS_KEY", "APNS_KEY_ID", "APNS_TEAM_ID"]) {
      const answer = await send(worker, good, { ...env, [name]: undefined });
      assert.equal(answer.status, 503, name);
      assert.match(answer.body.error, /not set up/);
    }
    const answer = await send(worker, good, { ...env, APNS_KEY: "not a key" });
    assert.equal(answer.status, 503);
    assert.doesNotMatch(answer.body.error, /not a key/);
    assert.equal(calls.length, 0);
  },

  async "a key pasted on one line still works"() {
    const answer = await send(await load(), good, { ...env, APNS_KEY: key.pem.replace(/\n/g, " ") });
    assert.equal(answer.status, 200);
    assert(await verifies(jwtOf(calls[0]), key.open));
  },

  async "the signature is kept for 45 minutes and a changed key is noticed"() {
    const worker = await load();
    const real = Date.now;
    let now = real();
    Date.now = () => now;
    try {
      await send(worker, good);
      now += 44 * 60 * 1000;
      await send(worker, good);
      assert.equal(jwtOf(calls[1]), jwtOf(calls[0]));
      now += 2 * 60 * 1000;
      await send(worker, good);
      assert.notEqual(jwtOf(calls[2]), jwtOf(calls[0]));

      const other = await makeKey();
      await send(worker, good, { ...env, APNS_KEY: other.pem });
      assert(await verifies(jwtOf(calls[3]), other.open), "still signed with the old key");
      await send(worker, good, { ...env, APNS_KEY_ID: "KEYID11111" });
      assert.equal(unpack(jwtOf(calls[4])).head.kid, "KEYID11111");
      await send(worker, good, { ...env, APNS_TEAM_ID: "TEAMID1111" });
      assert.equal(unpack(jwtOf(calls[5])).claims.iss, "TEAMID1111");
    } finally {
      Date.now = real;
    }
  },

  async "a refused signature is made anew once"() {
    for (const reason of ["ExpiredProviderToken", "InvalidProviderToken"]) {
      const worker = await load();
      calls = [];
      answers = [[403, reason]];
      assert.deepEqual(await send(worker, good), { status: 200, body: { ok: true } });
      assert.equal(calls.length, 2);
      assert.notEqual(jwtOf(calls[1]), jwtOf(calls[0]));

      calls = [];
      answers = [[403, reason], [403, reason], [403, reason]];
      const answer = await send(worker, good);
      assert.equal(answer.status, 502);
      assert.match(answer.body.error, new RegExp(reason));
      assert.equal(calls.length, 2, "more than one retry");
    }
  },

  async "a device that is gone is said to be gone"() {
    const worker = await load();
    for (const [status, reason] of [[410, "Unregistered"], [410], [400, "BadDeviceToken"], [400, "Unregistered"], [400, "DeviceTokenNotForTopic"]]) {
      answers = [[status, reason]];
      assert.deepEqual(await send(worker, good), { status: 200, body: { gone: true } }, `${status} ${reason}`);
    }
  },

  async "any other refusal is 502 with Apple's reason"() {
    const worker = await load();
    for (const [status, reason] of [[400, "BadTopic"], [403, "BadCertificate"], [429, "TooManyRequests"], [500, "InternalServerError"]]) {
      calls = [];
      answers = [[status, reason]];
      const answer = await send(worker, good);
      assert.equal(answer.status, 502);
      assert.equal(answer.body.error, `Apple refused it: ${reason}`);
      assert.equal(calls.length, 1);
    }
    // Whatever else comes back is not passed on.
    for (const next of [[500], [500, `no such token ${token}`], () => new Response("<html>", { status: 503 })]) {
      answers = [next];
      assert.match((await send(worker, good)).body.error, /^Apple refused it: status 50\d$/);
    }
  },

  async "a silent or unreachable Apple ends in 502"() {
    const worker = await load();
    answers = [
      () => {
        throw new TypeError(`connect failed for ${token}`);
      },
    ];
    assert.deepEqual(await send(worker, good), { status: 502, body: { error: "Apple could not be reached." } });

    const real = AbortSignal.timeout;
    let limit;
    AbortSignal.timeout = (ms) => {
      limit = ms;
      const controller = new AbortController();
      setTimeout(() => controller.abort(), 5);
      return controller.signal;
    };
    try {
      answers = [
        (init) =>
          new Promise((_, reject) => {
            assert(init.signal, "no time limit on the call to Apple");
            init.signal.addEventListener("abort", () => reject(init.signal.reason));
          }),
      ];
      // Keeps Node alive and fails the test if the worker waits for ever.
      let guard;
      const hung = new Promise((_, reject) => (guard = setTimeout(() => reject(new Error("no time limit")), 1000)));
      const answer = await Promise.race([send(worker, good), hung]);
      clearTimeout(guard);
      assert.deepEqual(answer, { status: 502, body: { error: "Apple did not answer in time." } });
      assert(limit < 15000, "longer than the NAS waits");
    } finally {
      AbortSignal.timeout = real;
    }
  },

  async "one device gets 20 a minute, however its code is written"() {
    const worker = await load();
    for (let i = 0; i < 20; i++) assert.equal((await send(worker, good)).status, 200);
    await tooMany(worker, good);
    await tooMany(worker, { ...good, token: token.toUpperCase() });
    await tooMany(worker, { ...good, env: "sandbox" }, "192.0.2.2"); // whoever asks
    assert.equal(calls.length, 20, "Apple was asked");
    assert.equal((await send(worker, { ...good, token: device(1) })).status, 200);
  },

  async "one sender gets 120 a minute, and the rest is not even read"() {
    const worker = await load();
    for (let i = 0; i < 120; i++) assert.equal((await sendFrom(worker, "192.0.2.1", { ...good, token: device(i) })).status, 200);
    const { sent } = await tooMany(worker, { ...good, token: device(120) });
    assert.equal(sent.bodyUsed, false, "the body was read");
    assert.equal(calls.length, 120);
    assert.equal((await sendFrom(worker, "192.0.2.2")).status, 200);
  },

  async "a household's IPv6 addresses count as one"() {
    const worker = await load();
    const same = ["2001:db8:0:1::1", "2001:0DB8:0000:0001:ffff:ffff:ffff:ffff"];
    for (let i = 0; i < 120; i++) assert.equal((await sendFrom(worker, same[i % 2], "[]")).status, 400);
    await tooMany(worker, good, "2001:db8:0:1:2:3:4:5");
    for (const other of ["2001:db8:0:2::1", "2001:db8::1", "::ffff:192.0.2.9"])
      assert.equal((await sendFrom(worker, other)).status, 200, other);
  },

  async "it works again after the minute"() {
    await clock(async (later) => {
      const worker = await load();
      for (let i = 0; i < 20; i++) await send(worker, good);
      later(45 * 1000);
      assert.equal((await tooMany(worker, good)).wait, 15);
      later(15 * 1000);
      assert.equal((await send(worker, good)).status, 200);
    });
  },

  async "Cloudflare's own counters are asked when they are there"() {
    const asked = [];
    const counter = (name, success) => ({ limit: async ({ key }) => (asked.push([name, key]), { success }) });
    const yes = { ...env, SENDER_LIMIT: counter("sender", true), DEVICE_LIMIT: counter("device", true) };
    assert.equal((await sendFrom(await load(), "192.0.2.1", { ...good, token: token.toUpperCase() }, yes)).status, 200);
    assert.deepEqual(asked, [["sender", "from 192.0.2.1"], ["device", "to " + token]]);

    calls = [];
    await tooMany(await load(), good, "192.0.2.1", { ...env, DEVICE_LIMIT: counter("device", false) });
    const { sent } = await tooMany(await load(), good, "192.0.2.1", { ...env, SENDER_LIMIT: counter("sender", false) });
    assert.equal(sent.bodyUsed, false, "the body was read");
    assert.equal(calls.length, 0);
  },

  async "a counter that fails stops no message, and the own count still holds"() {
    const broken = {
      limit: async () => {
        throw new Error("no counter today");
      },
    };
    const settings = { ...env, SENDER_LIMIT: broken, DEVICE_LIMIT: broken };
    const worker = await load();
    for (let i = 0; i < 20; i++) assert.equal((await send(worker, good, settings)).status, 200);
    await tooMany(worker, good, "192.0.2.1", settings);
  },

  async "what is counted stays small and is forgotten"() {
    await clock(async (later) => {
      const { default: worker, counts } = await fresh("export { counts };");
      for (let i = 0; i < 5100; i++) await sendFrom(worker, `198.18.${i >> 8}.${i & 255}`, "[]");
      assert.equal(counts.size, 5000);
      later(60 * 1000);
      await sendFrom(worker, "192.0.2.1", "[]");
      assert.equal(counts.size, 1);
    });
  },

  async "nothing is written to a log"() {
    assert.doesNotMatch(source, /console\./);
  },
};

let failed = 0;
for (const [name, test] of Object.entries(tests)) {
  calls = [];
  answers = [];
  try {
    await test();
    console.log("ok   " + name);
  } catch (error) {
    failed++;
    console.log(`FAIL ${name}\n     ${String(error.message).split("\n")[0]}`);
  }
}
console.log(failed ? `${failed} failed` : `all ${Object.keys(tests).length} passed`);
process.exit(failed ? 1 : 0);

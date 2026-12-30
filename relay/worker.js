// The Nasby push relay: takes a message a NAS has already encrypted, signs the request and passes it to Apple.
// It writes nothing down and no logs; only who has just sent, and to which device, is counted in memory.

const MAX_BODY = 5 * 1024;
const MAX_DATA = 3500;
const TOKEN_AGE = 45 * 60 * 1000; // Apple refuses a signature older than an hour
const APPLE_TIME = 10 * 1000; // the NAS waits 15 s, so it still hears what happened
const HOSTS = { production: "api.push.apple.com", sandbox: "api.sandbox.push.apple.com" };
const GONE = ["BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"];
const RENEW = ["ExpiredProviderToken", "InvalidProviderToken"];

// Anyone may call, so both ends are limited. wrangler.toml has the same numbers.
const PER_SENDER = 120; // a minute: a NAS with many devices, or several NAS behind one address
const PER_DEVICE = 20; // a minute: far more than a person reads, too few to keep a phone ringing
const MINUTE = 60 * 1000;
const REMEMBERED = 5000; // counts held at once, so that a flood can't fill the memory

let cached = null; // { from, jwt, at }: lives only as long as Cloudflare keeps this copy of the Worker

const reply = (status, body, headers) => Response.json(body, { status, headers: { "cache-control": "no-store", ...headers } });
const refuse = (status, error, headers) => reply(status, { error }, headers);
const later = (wait, what) => refuse(429, `Too many ${what}. Try again in a minute.`, { "retry-after": String(wait) });

// Counted here so that it also holds where Cloudflare's own counters aren't set up, as in a Worker pasted into the dashboard.
const counts = new Map(); // key -> { n, until }, in the order their minutes began

// The seconds to wait if this is one too many, else 0.
function counted(key, limit) {
  const now = Date.now();
  // Oldest first, so the minutes that are over are all at the front.
  for (const [old, { until }] of counts) {
    if (until > now) break;
    counts.delete(old);
  }
  let count = counts.get(key);
  if (!count) {
    // Full: the oldest goes. Someone with dozens of addresses can push their own count out this way and start over;
    // one address can't, as its own limit lets it add only about 120 entries a minute.
    if (counts.size >= REMEMBERED) counts.delete(counts.keys().next().value);
    counts.set(key, (count = { n: 0, until: now + MINUTE }));
  }
  if (count.n >= limit) return Math.ceil((count.until - now) / 1000);
  count.n++;
  return 0;
}

// Cloudflare's counter, where there is one, also sees what the other copies of the Worker in the same place were sent.
async function over(binding, key, limit) {
  const wait = counted(key, limit);
  if (wait || !binding) return wait;
  try {
    return (await binding.limit({ key })).success ? 0 : MINUTE / 1000;
  } catch {
    return 0; // a counter that is away must not stop the messages
  }
}

// A household has a whole /64 of IPv6 addresses to pick from, so that is what is counted.
function sender(address) {
  if (!address) return "?";
  if (!address.includes(":") || address.includes(".")) return address; // IPv4, also written as IPv6
  const [front, back] = address.split("::").map((half) => (half ? half.split(":") : []));
  const groups = back ? [...front, ...Array(Math.max(0, 8 - front.length - back.length)).fill("0"), ...back] : front;
  return groups.slice(0, 4).map((group) => parseInt(group, 16).toString(16)).join(":") + "/64";
}

// Content-Length can be missing or wrong, so the bytes are counted as they arrive.
async function read(request) {
  if (!request.body) return "";
  const reader = request.body.getReader();
  const parts = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > MAX_BODY) {
      await reader.cancel();
      return null;
    }
    parts.push(value);
  }
  return new Blob(parts).text();
}

// Returns the message, or a sentence saying what is wrong with it. Never quotes what was sent.
function check(text) {
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    return "The request is not JSON.";
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) return "The request is not a JSON object.";
  const { token, env, data, high } = body;
  if (typeof token !== "string" || !/^[0-9a-fA-F]{64,200}$/.test(token)) return "The token must be 64 to 200 hex letters.";
  if (env !== "production" && env !== "sandbox") return "The env must be production or sandbox.";
  if (typeof data !== "string" || data.length > MAX_DATA || data.length % 4 !== 0 || !/^[A-Za-z0-9+/]+={0,2}$/.test(data))
    return "The data must be base64 of at most 3500 letters.";
  if (typeof high !== "boolean") return "The high flag must be true or false.";
  return { token, env, data, high };
}

const b64url = (bytes) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const part = (value) => b64url(new TextEncoder().encode(JSON.stringify(value)));

// `refused` is a signature Apple has just turned down: that one is not used again.
async function sign(env, refused) {
  const from = JSON.stringify([env.APNS_KEY, env.APNS_KEY_ID, env.APNS_TEAM_ID]);
  const now = Date.now();
  if (cached && cached.from === from && cached.jwt !== refused && now - cached.at < TOKEN_AGE) return cached.jwt;
  const pem = String(env.APNS_KEY).replace(/-----[^-]+-----/g, "").replace(/\s/g, "");
  const der = Uint8Array.from(atob(pem), (c) => c.charCodeAt(0));
  const key = await crypto.subtle.importKey("pkcs8", der, { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
  const head = part({ alg: "ES256", kid: env.APNS_KEY_ID }) + "." + part({ iss: env.APNS_TEAM_ID, iat: Math.floor(now / 1000) });
  // WebCrypto gives r and s side by side, which is the form a JWT wants.
  const signature = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, new TextEncoder().encode(head));
  cached = { from, jwt: head + "." + b64url(new Uint8Array(signature)), at: now };
  return cached.jwt;
}

async function push(env, message, jwt, signal) {
  const answer = await fetch(`https://${HOSTS[message.env]}/3/device/${message.token}`, {
    method: "POST",
    headers: {
      authorization: `bearer ${jwt}`,
      "apns-topic": env.APNS_TOPIC || "app.nasby.ios",
      "apns-push-type": "alert",
      "apns-priority": message.high ? "10" : "5",
      "content-type": "application/json",
    },
    body: JSON.stringify({
      aps: { alert: { title: "Nasby", body: "Something new on your NAS" }, "mutable-content": 1, sound: "default" },
      n: message.data,
    }),
    signal,
  });
  if (answer.status === 200) return { status: 200, reason: "" };
  let reason = "";
  try {
    reason = (await answer.json()).reason;
  } catch {
    // no readable reason: the status has to do
  }
  // Only a plain word goes on to the NAS, so a reply can never carry the token or the data.
  if (typeof reason !== "string" || !/^[A-Za-z]{1,40}$/.test(reason)) reason = "";
  return { status: answer.status, reason };
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST" || new URL(request.url).pathname !== "/v1/send") return refuse(404, "There is nothing here.");
    // Before anything is read, so that what is refused costs least.
    const from = "from " + sender(request.headers.get("cf-connecting-ip"));
    let wait = await over(env.SENDER_LIMIT, from, PER_SENDER);
    if (wait) return later(wait, "messages from this address");
    if (!env.APNS_KEY || !env.APNS_KEY_ID || !env.APNS_TEAM_ID)
      return refuse(503, "The relay is not set up: it needs APNS_KEY, APNS_KEY_ID and APNS_TEAM_ID.");

    let text;
    try {
      text = await read(request);
    } catch {
      return refuse(400, "The request did not arrive whole.");
    }
    if (text === null) return refuse(400, "The request is larger than 5 kB.");
    const message = check(text);
    if (typeof message === "string") return refuse(400, message);
    // Hex in other capitals is the same device.
    wait = await over(env.DEVICE_LIMIT, "to " + message.token.toLowerCase(), PER_DEVICE);
    if (wait) return later(wait, "messages to this device");

    let jwt;
    try {
      jwt = await sign(env);
    } catch {
      return refuse(503, "The relay cannot sign: APNS_KEY is not the text of a .p8 key file.");
    }

    // One limit for both tries together.
    const signal = AbortSignal.timeout(APPLE_TIME);
    let answer;
    try {
      answer = await push(env, message, jwt, signal);
      if (answer.status === 403 && RENEW.includes(answer.reason))
        answer = await push(env, message, await sign(env, jwt), signal);
    } catch {
      return refuse(502, signal.aborted ? "Apple did not answer in time." : "Apple could not be reached.");
    }

    if (answer.status === 200) return reply(200, { ok: true });
    if (answer.status === 410 || (answer.status === 400 && GONE.includes(answer.reason))) return reply(200, { gone: true });
    return refuse(502, `Apple refused it: ${answer.reason || "status " + answer.status}`);
  },
};

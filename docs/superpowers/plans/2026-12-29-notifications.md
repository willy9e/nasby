# Notifications in the browser and in the app: plan

Design: `docs/superpowers/specs/2026-12-29-notifications-design.md`. Read it first. Rules: the owner's `AGENTS.md` files (not in this
checkout). Server version this ships as: the next middle number.

Five tasks. A, C and D touch separate folders and can run side by side once the contract below is fixed; B needs A's routes to try the page
but can be written against the contract; E is last.

## The contract (all tasks build to this; change it only in this file first)

**Table**
```sql
CREATE TABLE IF NOT EXISTS push_devices (
    id BIGSERIAL PRIMARY KEY,
    who TEXT NOT NULL,                 -- 'owner' or 'user:<id>'
    kind TEXT NOT NULL,                -- 'web' or 'apns'
    name TEXT NOT NULL DEFAULT '',     -- "Safari on Mac", "iPhone": made by the server from the User-Agent, at most 80 letters
    endpoint TEXT NOT NULL UNIQUE,     -- web: the push service's URL; apns: the device token, hex
    p256dh TEXT, auth TEXT,            -- web: the browser's keys, base64url
    key TEXT,                          -- apns: 32 bytes, base64, AES-256-GCM
    env TEXT,                          -- apns: 'production' or 'sandbox'
    session TEXT NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_ok TIMESTAMPTZ, last_error TEXT
);
CREATE INDEX IF NOT EXISTS push_devices_who ON push_devices (who);
```
Registering an endpoint that exists replaces its row (new owner, new session): a browser handed on to another account must not keep the old one's alerts.

**Routes** (all `_ALL` in `rights.TABLE`: any signed-in account, for its own devices only; a foreign id answers 404 like a missing one)

| Call | Body | Reply |
|---|---|---|
| `GET /api/push` | | `{key: str, relay: bool, devices: [{id, kind, name, created_at, last_ok, last_error, here: bool}]}`; `key` is the VAPID public key (base64url, uncompressed point); `relay` says whether app push can work; `here` marks the device of this session |
| `POST /api/push` | web: `{kind:"web", endpoint, p256dh, auth}`; app: `{kind:"apns", token, key, env}` | `{id}`. 400 with a plain sentence for a bad endpoint host, a non-https endpoint, a key of the wrong length, an unknown kind. At most 20 devices per account: the oldest goes |
| `DELETE /api/push/{id}` | | `{ok: true}` |
| `POST /api/push/test` | | `{ok: bool, message: str}`: sends "Nasby test" to my devices and says for each how it went, as `/api/notify/test` does |

`/api/config` gains `push: true`. Both writes go into the activity log (`ACTIONS`).

**Allowed web push hosts** (exact, or the suffix after a dot): `fcm.googleapis.com`, `updates.push.services.mozilla.com`,
`push.services.mozilla.com`, `web.push.apple.com`, `notify.windows.com`. https only, no port, no user part.

**Settings** (`config.SETTINGS`): `push_relay` (`PUSH_RELAY`, default `https://push.nasby.app`, cleaned like the other URLs, blank = app push off).

**What the NAS sends**
- Web Push: RFC 8291 `aes128gcm`, RFC 8292 VAPID (`Authorization: vapid t=…, k=…`, `sub` = `mailto:` the recovery address or
  `https://nasby.app`), `TTL: 86400`, `Urgency: high` for priority high else `normal`. Plain text inside: JSON
  `{"title", "body", "path", "event"}`. 404 or 410 from the push service: delete the device. Other failures: keep it, write `last_error`.
- App: `POST {push_relay}/v1/send` JSON `{"token": hex, "env": "production"|"sandbox", "data": base64(nonce12 + ciphertext + tag16),
  "high": bool}`, 15 s timeout. Inside, the same JSON as for the web, AES-256-GCM with the device's key. Reply `{"ok": true}`, or
  `{"gone": true}` (delete the device), or an error with a status of 400 and up.
- The relay sends Apple: `apns-topic: app.nasby.ios`, `apns-push-type: alert`, `apns-priority` 10 or 5, payload
  `{"aps": {"alert": {"title": "Nasby", "body": "Something new on your NAS"}, "mutable-content": 1, "sound": "default"}, "n": data}`.
- `path` is the web's hash path as `notify` has it today (`#/status`, `#/search?open=12`), or `""`.

## Task A: the server (Sonnet; Opus reviews "who gets what")

Files: `app/nasby/push.py` (new), `notify.py`, `schema.sql`, `db.py`, `config.py`, `rights.py`, `schemas.py`, `api.py`, `routes/status.py`,
`uploads.py`, `connections.py`, `selfcheck.py`, generated `app/web/src/{api-types,settings-types}.ts`, `tests/test_push.py` (new).

1. `schema.sql`: the table above. `db.init()`: make the VAPID pair once (`vapid_private` as PEM in `settings`, like `secret_key`; it must
   never be in a reply of `/api/settings` nor in the settings file a person can download: check `configbackup.py` and test it).
2. `push.py`:
   - `webpush(device, payload: bytes, high)`: RFC 8291 with `cryptography` (ECDH P-256, HKDF-SHA256, AES-128-GCM, one record, padding
     delimiter `\x02`). A test must reproduce the worked example in RFC 8291 appendix A byte for byte (inject the sender key and the salt).
   - `relay(device, payload, high)` as in the contract.
   - `devices(conn, who)`: only rows whose session is alive (`expires_at > now()`) and whose account `accounts.by_key` still finds.
   - `to(conn, who, title, body, path, event, priority) -> list[(name, why)]`: sends to every device of `who`, deletes the gone ones, records
     `last_ok`/`last_error`. Never raises for one device.
   - `register`, `remove`, `mine` for the routes; the name comes from the User-Agent (`Nasby-iOS/… (iPad)` → "iPad", else browser and system).
   - The routes (router in `push.py`, included in `api.py`), `rights.TABLE`, `schemas.py` + `python app/web/tools/gen_api_types.py`,
     `python app/web/tools/gen_settings.py`.
3. `notify.py`:
   - The owner's devices count as a place: `channels()` gains `("push", "", "", "your devices")` when the owner has a live device; `_send_one`
     for it calls `push.to(conn, "owner", …)` and raises `NotifyError` only when no device took it. `NAMES["push"] = "your devices"`. So
     `enabled()`, `run()`, `tell()`, keeping, `/api/notify/test` and `selfcheck` work unchanged. `channels()` has no connection today: open
     one inside, and keep it cheap (one indexed query); `run()` calls it every five minutes.
   - `tell_account(who, title, body, path, event)`: for an account other than the owner. Sends to its devices only, nothing kept, nothing
     raised. It filters nothing: callers hand it only words that are the account's own. The folder in "Files arrived" is judged by\n     `in_scope` and `locked.is_locked`; words the account typed are never searched for locked names, which would answer a guess.
   - `signin_alerts`: besides the owner's message, one for the account concerned when it isn't the owner: "New sign-in to your account
     from {agent}" / "{n} wrong passwords were tried on your account", path `#/settings/security`. Same once-only bookkeeping, so it
     isn't sent twice.
   - `uploads.py` "Files arrived": also `tell_account` for the link's maker (`accounts.link_maker`) when that isn't the owner, and only if
     the folder is in their scope (`accounts.in_scope(folder, u=maker)`); otherwise the text names the link's title only.
4. Tests (`tests/test_push.py`), each failing without the change:
   - the RFC vector; AES-GCM round trip for the relay payload; the relay is posted the contract's body (fake server on 8777: add a
     `/push/*` and `/v1/send` path to `conftest.Fake` that records into `HOOKS`; point `push_relay` and allow `127.0.0.1:8777` as a push
     host **only** when `NASBY_TESTS=1`).
   - an endpoint on another host, on http, with a port: 400. A device is listed and removable only by its account; a foreign id is 404.
   - sign-out, `end_others`, admin "sign out everywhere", role change, account removed, account turned off, account past `ends_on`, session
     expired: the device gets nothing afterwards (one test each, or one table-driven test).
   - a second account registering the same endpoint takes it over.
   - with no ntfy and the like but an owner device, `notify.run` makes and sends alerts; with nothing at all it still returns 0.
   - an Editor, a folder-limited account and an Admin with a device get **none** of the owner's alerts (backup, watch, digest, integrity
     with a path); a folder-limited account's sign-in alert names no locked folder; with a locked folder present the "Files arrived" text
     for a maker who can't see the folder names only the link.
   - 410 from the push service deletes the device; 500 keeps it and says why in `last_error`.
   - `tests/test_accounts_table.py`, `test_schemas.py`, `test_web_settings_types.py`, `test_schema.py`, `test_old_name.py` pass.
5. `mypy` in `app/` is clean.

Ruled out: a new Python package; storing alert text per device; changing what the owner's existing places get.

## Task B: the web page (Sonnet)

Files: `app/nasby/static/sw.js`, `app/web/src/push.ts` (new), `settings.ts`, `connections.ts`, `settings-search.ts`, `main.ts`, `signed-out.ts`,
`router.ts`/`main.ts` (the bell's toast), `app/nasby/static/app.css` only if a rule is really missing.

1. `sw.js`: `push` → `showNotification(title, {body, data: {path}, icon})`; a push that can't be read shows "Nasby / Something
   new on your NAS". `notificationclick` → focus an open Nasby window and tell it to go to `path` (a `message` it handles in `main.ts`), or
   `clients.openWindow("/" + path)`. On the existing `"signed-out"` message: `registration.pushManager.getSubscription()` → `unsubscribe()`.
2. `push.ts`: `state()` → `"on" | "off" | "blocked" | "insecure" | "unsupported"`; `turnOn()` (ask permission, subscribe with the key from
   `GET /api/push`, `POST /api/push`); `turnOff()` (`DELETE`, unsubscribe); `askOnce()`.
3. `askOnce()` from the start-up block in `main.ts`: secure context and supported only. Permission `granted` and no subscription: subscribe
   quietly. Permission `default` and not put off (`localStorage "nasby.pushLater"`): one line in the existing tip bar: "Get notifications
   from Nasby in this browser?" with **Turn on** and **Not now**. Never a second line while another tip shows.
4. Settings: a group `["notifications", "Notifications", ["pushme", "alerts"], "You"]` right after Personalize; `alerts` leaves Connections.
   Go through every list the map names (`SET_GROUPS`, `OLD_GROUPS`, `OWNER_PARTS`, `GROUP_SUB`, `STEP_LABEL`, `SET_SUB`, `WZ`, `saves`,
   settings-search's `ALSO`). `pushme` is for everyone and acts at once; `alerts` stays owner/Admin and uses the page's Save. An account that
   sees only `pushme` gets no Save button. The setup wizard's Alerts step stays.
5. `pushme`, one card, following Browse's look: a line "This browser" with a switch and, when it can't, the reason in plain words
   ("Needs an https address: see Remote access", "Blocked in this browser's settings", "This browser can't"); under it "Your devices": name,
   kind, last alert, a small remove icon (44 px on touch); "Send a test" as a small button. Empty: "No device gets notifications yet."
6. Texts that point to the old place ("Turn on Alerts in Settings → Connections") say "Settings → Notifications".
7. Checks: type check compared with `main` (see AGENTS.md, no Node on this Mac), no `any`; build with `build_web.py`, run a trial server
   from this checkout (own database with "test" in its name, own port) and look at Settings → Notifications light and dark, desktop and
   phone width, as owner and as a folder-limited account. Over plain http the card must say "Needs an https address".

## Task C: the relay (Sonnet)

Files: `relay/worker.js`, `relay/wrangler.toml`, `relay/README.md`, `relay/test.mjs`.

- One Cloudflare Worker, no packages. `POST /v1/send` as in the contract; everything else 404. Body at most 5 kB, token 64 to 200 hex
  letters, `data` at most 3500 letters of base64: otherwise 400 with a sentence.
- Signs a JWT (ES256, WebCrypto, `kid` = `APNS_KEY_ID`, `iss` = `APNS_TEAM_ID`, made anew after 45 minutes) with the secret `APNS_KEY`
  (the `.p8` text). Host `api.push.apple.com` or `api.sandbox.push.apple.com` by `env`. Topic from `APNS_TOPIC` (`app.nasby.ios`).
- Apple's 410, or 400 with `BadDeviceToken`/`Unregistered`/`DeviceTokenNotForTopic`: `{"gone": true}` with 200. Other errors: 502 with
  Apple's reason. Stores nothing, logs nothing of the request.
- `test.mjs` runs under plain Node 20+ **and** under VS Code's Node on this Mac (`ELECTRON_RUN_AS_NODE=1 "/Applications/Visual Studio
  Code.app/Contents/MacOS/Code" relay/test.mjs`): a throwaway P-256 key, `fetch` stubbed, checks the JWT's signature, the headers, the
  payload, the size limits and the `gone` mapping.
- `README.md`: what it is and isn't given, and the steps to put it on Cloudflare (dashboard, paste the file, three secrets, the route
  `push.nasby.app/*`).
- Not verified here and said so in the README: that Cloudflare reaches Apple over HTTP/2. It shows at the first real push.

## Task D: the iPhone and iPad app (Sonnet)

Start from this branch. Files under `ios/` only. Devices: iPhone 18 Pro Max, iPhone Duo (folded, open), iPad Pro 13-inch, iPad mini.

1. `ios/dev/make_project.py`: a target `NotifyExtension` (bundle id suffix `.notify`, as `ShareExtension` is declared), its
   `Config/NotifyExtension-Info.plist` (`com.apple.usernotifications.service`) and entitlements (app group); `aps-environment` =
   `development` in `Config/Nasby.entitlements`. Regenerate the project.
2. `Shared/Push.swift`: the device's key (32 random bytes) in the app group's Keychain; `open(_ data: String) -> Alert?` (base64 → nonce,
   ciphertext, tag → `CryptoKit.AES.GCM` → `{title, body, path, event}`). `NotifyExtension/NotificationService.swift`: reads `n`, sets
   title and body, puts `path` in `userInfo`; on any failure leaves the fixed text.
3. The app: after sign-in, when `session.config` says `push` — ask iOS once (`.alert, .sound, .badge`), `registerForRemoteNotifications`,
   and in `didRegisterForRemoteNotificationsWithDeviceToken` call `POST /api/push` (`env`: sandbox in a debug build, else production).
   Again whenever the token or the session changes. `leave()`: `DELETE /api/push/{id}` before logging out and throw the key away.
   `NasbyClient+Push.swift`: `push()`, `registerPush`, `removePush`, `testPush`.
4. A tap: `UNUserNotificationCenterDelegate` → a small pure function `Route.from(path:)`: `#/settings/<part>` → `.setting(part)`;
   `#/search?open=<id>` → load the item, `.item`; anything else → `.web(route:title:)`; empty → nothing. Pushed on the selected tab's
   router; held until signed in when the app was closed.
5. Settings: a "Notifications" row for everyone in `SettingsView`, opening one screen: "This iPhone" / "This iPad" with a switch (off
   removes the device; when iOS refuses, "Turned off in iOS Settings" with a button there), "Your devices" with remove, "Send a test"; under
   it, for owner and Admins, the alerts part that sits under Connections today (`SettingPart.alerts`), which leaves Connections. A NAS
   without `push`: no row for others, and for owner and Admins the screen holds the alerts part only. Search keywords follow.
   Duo: no large title, the list in columns when open.
6. Tests in `NasbyTests` (no simulator-width built in): decrypting a payload made with the same scheme as the server's (fixed key and
   nonce, bytes written into the test), a tampered one leaves `nil`; `Route.from(path:)` for each kind; the settings groups with and
   without `push`; an old NAS isn't asked for `/api/push`.
7. Run `-only-testing:NasbyTests` on one simulator no other session uses (pick by id). Then on the 18 Pro Max and the Duo: build, sign
   in to a trial server from this branch (`ios/dev/test_server.py`, own database, `PORT`, `WORK`, `TIKA_PORT`, `IMMICH_PORT`), look at the
   Notifications screen light and dark, and send one encrypted push with `xcrun simctl push <id> <bundle id> payload.json` to see the
   extension put the real text in and the tap open the screen.

Ruled out: other iPhone sizes; uploading to Apple (the planner does that); the Team ID or the real bundle id in a committed file.

## Task E: words (Haiku, after A to D)

- `CHANGELOG.md` under `## Unreleased`, in the reader's words: notifications in the browser and the app, the Notifications tab, who gets
  what, that it needs https in the browser.
- `README.md`: the alerts section (around "email, alerts" and "what goes to the internet") and the iPhone app's part.
- `app/nasby/static/privacy.html`: the two new lines under "By itself", "In short" corrected, the date; the table "What the app asks your
  iPhone for" gains notifications.
- `.env.example` if it lists `NOTIFY_*`: `PUSH_RELAY`.

## Done means

Every test named above passes, `mypy` and the type check are clean, the page and the app's screen have been looked at as described, the
branch is pushed with one pull request whose title says what a person running a NAS gets, and a report says which parts were run and
which were only written.

# Notifications in the browser and in the app: design

Approved by the owner on 29 December 2026 ("proceed with full approval"), with the relay and a Notifications tab in Settings.

## Why

Nasby already makes alerts (backup overdue, disk full, sign-in, watched searches, the daily summary) and sends them to ntfy, Pushover,
Telegram, a webhook or email. All of that has to be set up first and reaches the owner only. A person who signs in with a browser or
the iPhone/iPad app should get alerts there without setting anything up.

## Goals

- Browser notifications that arrive with the tab closed, on an https address.
- Push notifications in the iPhone and iPad app.
- On by default: Nasby asks once (the browser and iOS insist on that), and then every kind is on.
- The existing places (ntfy, Pushover, Telegram, webhook, email) work as before.
- One **Notifications** tab in Settings, on the web and in the app, holding everything about alerts.
- Each person gets only what is theirs to see.

## Not in this piece

- Per-kind switches per device, quiet hours, an in-app list of past alerts.
- Scoped copies of watched searches, reminders or the daily summary for accounts other than the owner (they have no owner column today).
- Android, a Mac app, Discord or WhatsApp as places of their own (a webhook reaches them).

## Would make it a failure

- A name from a locked, private or out-of-scope folder reaching a device of somebody who may not see it.
- A device that still gets alerts after its session ended.
- Alert text readable by the relay, Apple, Google or Mozilla.
- A NAS that can be made to post to an address of an account's choosing (the push endpoint is checked against the known push services).

## Approaches for the app's push

1. **A relay at `push.nasby.app` (chosen).** Apple only takes pushes signed with the app maker's key, which a public code base can't carry.
   A small Cloudflare Worker holds it. A NAS sends it the device's token and a message encrypted for that device; the Worker signs and passes
   it to Apple, stores and logs nothing.
2. No relay: the app asks the NAS in the background when iOS lets it. Nothing leaves the network, but alerts are hours late.
3. The Apple key on the owner's own NAS. Works for one install only.

The relay's address is a setting (`push_relay`); blank turns app push off, and nothing then goes to it.

## How it works

**Devices.** A table `push_devices`: whose it is (`who`: `owner` or `user:<id>`), kind (`web` or `apns`), a name, the endpoint or token, its
keys, and the session that registered it (`session` → `sessions.token_hash`, `ON DELETE CASCADE`). A device gets alerts only while that
session is alive and its account is live (`accounts.by_key`). So sign-out, "sign out everywhere", a changed role, a removed account and an
expired session all end the alerts without a hook of their own.

**Browser.** Standard Web Push: a VAPID key pair made once per NAS, the message encrypted for the browser (RFC 8291, `aes128gcm`) with the
`cryptography` package already installed, posted to the browser maker's push service. The existing service worker (`static/sw.js`) gets
`push` and `notificationclick`. Endpoints are accepted only on https and on the known push hosts.

**App.** At registration the app makes a random 32-byte key, keeps it in the app group's Keychain and gives it to the NAS with its Apple
token. The NAS encrypts `{title, body, path, event}` with AES-256-GCM and posts `{token, env, data}` to the relay. The relay sends Apple a
push with the fixed text "Nasby / Something new on your NAS", `mutable-content`, and the ciphertext. A notification service extension
decrypts it and puts the real text in. A tap opens the screen for the alert's path.

**Who gets what.**
- The owner's devices are one more place for every alert, beside ntfy and the others: same kinds (`notify_events`), same once-only rules,
  same keeping when no place took it. Alerts are now made when the owner has a device even if no other place is set up.
- Another account's devices get only: a new sign-in or a run of wrong passwords on **their own** account, and "Files arrived" for an upload
  link **they** made. The texts are made for them: a folder is named only when it is in their reach and not locked. Words they typed\n  themselves (a link's title, a browser's name) are not searched for locked folders' names, which would answer a guess.
- Everybody can send a test to their own devices.

**Settings → Notifications** (web group `notifications`, under "You", after Personalize; the same in the app):
- *On this device* (everyone): whether this browser or phone gets notifications, a switch, why not when it can't ("Needs an https address"),
  the list of my devices with remove, and "Send a test".
- *Alerts* (owner and Admins): the part that is under Connections today, moved whole: which alerts, the daily summary's hour, the other
  places, Nasby's address for links, the weekly email. Old addresses (`#/settings/alerts`) still lead there.

**Asking once.** Web: after sign-in on an https address, a single line "Get notifications from Nasby here? Turn on · Not now" (a browser
only lets a page ask after a click). If the browser already allows it, Nasby subscribes by itself. App: iOS's own question once after
sign-in.

**Older and newer.** `/api/config` says `push: true`. The app offers push only then; an older app on a newer NAS just doesn't register.

**Privacy policy.** Two new lines under "By itself": browser notifications (through the browser maker, encrypted), app notifications
(through `push.nasby.app` and Apple, encrypted, nothing kept). "In short" no longer says no Nasby server is passed through at all.

## Calls made by the planner, not the owner

- Other accounts get only the two kinds above in this piece.
- No new Python package: Web Push is written with `cryptography`.
- The relay is a single-file Cloudflare Worker in `relay/`, deployed by the owner.
- A device follows its session, 30 days sliding: an app not opened for a month stops getting alerts until it is opened again.

# Signing in with another service: design and plan (approved 31 Dec 2026)

**Goal:** somebody who has an account here can also come in with Google or a service of their own (Authentik, Authelia, Pocket ID), by OpenID Connect. Password and passkeys stay.
Built after the phone backup.

## Decided in the drawing
- One service at a time. Only the owner sets it up; the button appears after a test that worked.
- Nobody gets an account by it. Everybody connects their own under "Your account", after their Nasby password. What counts is the service's own number for the account (`iss` + `sub`), never the email address: that can be given to somebody else.
- Two-step sign-in, where it's on, is asked for as well. (A passkey stands in for the code because the device itself checked the person; of a service that isn't known.)
- Turning it off, or disconnecting, ends the sessions that came in by it.

## How it works
Authorization code with PKCE, `state`, `nonce`. One new module `oidc.py`, shaped like `passkeys.py`: what was begun is kept for 5 minutes in `state`, bound to the browser by a cookie, and used once.
| Address | Who |
|---|---|
| `GET /api/signin/go` | anybody; to the service |
| `GET /api/signin/back` | anybody; from the service: signs in, connects, or finishes the owner's test, by what was begun |
| `POST /api/me/signin/start`, `DELETE /api/me/signin` | one's own; the first with the password |
| `GET/PUT/DELETE /api/signin/service`, `POST …/test` | the owner |

- Tables `signin_links (user_id, iss, sub, label, created_at)`; `sessions.via`, null for all others. The version before must still run with them.
- Checks: signature by the service's published keys (RS256/ES256 only, never `none`, never the client secret as a key for them), `iss`, `aud`, `azp`, `exp`, `nonce`. No new library if `cryptography` does (it's there); a ready-made one for tokens is the alternative, to be decided in task 1.
- The return address is the one that was set up, never the Host header. Where to go afterwards is only ever a page of Nasby.
- The service is reached by the NAS: time limit, size limit, https only, except for an address on the home network.
- The secret is kept like the other keys and never shown again.
- Apps: `ASWebAuthenticationSession`, back by the app's own address with a code that is good once, for a minute, and only with the app's PKCE proof. Never the session itself in an address.

## As built (task 1)
- No new library: `cryptography` checks the token, and `oidc.py` is small enough to read whole.
- Three more addresses: `POST /api/signin/code` (the two-step code, after the service said yes), `POST /api/signin/app` (an app hands in its code), `GET /api/me/signin` (whether one is connected).
- What's being set up or changed is a draft beside the service that's on. That one goes on until the draft was tested and turned on (`PUT` with `on: true`).
- Turning it off forgets the service, its secret and who was connected. Changing to another service does the last too; a new secret or name for the same one keeps everybody connected.
- Connecting and the test start only from the address that was set up: the cookie that binds them to the browser is kept there. Signing in may start at any address of the NAS, and goes on at that one.
- The way back leads by `/login`, because the browser holds the session's cookie back until a page of Nasby itself asks: `/login?signin=WORD` after signing in, `/login#/settings/accounts?signin=WORD` or `/login#/me?signin=WORD` after connecting and the test. Only ever a word, never a text.
- The apps' address is `nasby://signin`. Nothing had one before; `ASWebAuthenticationSession` needs none in the Info.plist. The app begins at `/api/signin/go?app=CHALLENGE` (base64url of the SHA-256 of its proof), and comes back with `?code=` or `?error=WORD`. Connecting is done on the web.
- After a restore from a backup nobody is connected, as nobody is signed in: a connection that ended since would be back otherwise. The service itself, with its secret, is gone as well: it may have been turned off since, and the owner sets it up again.

After the second reader:
- A new or reset password disconnects that person and ends what waits for them: two-step waits, questions, apps' codes. Whoever changes their own stays signed in where they do it. "Sign out everywhere" ends what waits and leaves the connection. The replies of `POST /api/settings/password`, `/api/me/password` and `/api/reset/finish` say it (`disconnected`: the service's name, or empty).
- Only a wrong two-step code counts as a wrong password. A service that's badly set up, and an account there that nobody connected, never do: another website could shut the household out with that. One address may set out for the service 30 times in five minutes, by a count that the password sign-in doesn't know.
- An app gets its code only after a yes on Nasby's own page, since any app on the device can begin and catch `nasby://`. After the service (and the two-step code) the browser is at `/login?signin=app`: `GET /api/signin/confirm` says who (`name`, `service`), and `POST` there with `{"allow": true}` or `false`, from a page of Nasby's only, says where to send the browser (`app`: `nasby://signin?code=…` or `?error=cancelled`). `POST /api/signin/code` answers `{"ok": true, "confirm": true}` when that comes next. `/api/signin/go?app=` is refused when another website leads there.
- The owner's two-step and recovery codes are used up one at a time, by what the database says (`twofa.use_up`), for the password, the reset and this alike. An account's already were.
- The service has 10 seconds for each answer, headers included, and 20 for all of them on the way back; then the line is cut. Nothing is borrowed from the database meanwhile.
- `plain` in the setup's reply: the service is on http at home, where anybody on that network could pretend to be it.
- What's in the lines above about `GET` and `POST /api/signin/confirm` has an `id` too: the question's, which goes along with the answer. Another app may have begun in the browser since.
- One order of locks, everywhere: the service, then the person (`auth.hold`), then their connection, what waits, their sessions. Looking at the question takes none, sweeping what ran out skips what somebody else has. So nobody who waits can make a new password, or turning an account off, fail.
- A connection has a print of the password it was made with (`signin_links.pw`, `accounts.connected_sql`). One that doesn't match counts as none: the version before changes passwords without knowing of connections.
- Nasby keeps a new password in mind only once the database has it, and signing in asks the database: a reset on the NAS counts at once.
- The sign-in page starts the browser clean when the NAS says that it has just come in (`arrived` in `/api/auth/state`, by a mark in a cookie that fits this one session), and never for the word `in` in the address.
- `/api/signin/go` is only for a page of its own (`Sec-Fetch-Mode`, `Sec-Fetch-Dest`): pictures and frames of another site don't count.
- Where the service's addresses lead is judged by the IP address, and that one is connected to. A service out on the internet can't name one at home, by no spelling and by no name. One at a name that leads home is at home.
- An Admin's Activity doesn't say that the owner connected or disconnected, nor that a new password did.
- The keys with which phones send files outlive all of this, as they outlive a new password. That stays.

## Tasks
1. Server and tests (Opus). Then a second reader (Opus): it's the front door.
2. Web: sign-in page, Your account, Settings (Sonnet).
3. Apps: iPhone, iPad, Mac (Sonnet).
4. README: Google and Authentik step by step (Haiku). Changelog, release.

## To try to break
An unknown Google account; the same email with another number; a changed, old or second-hand answer; another browser finishing what this one began (being signed in to somebody else's account); connecting to an account without its password; an account that's off or ended; the service away, slow, or answering nonsense; the button after it was turned off; a phone's code caught by another app; whether the page tells who has an account.

## Needs from the owner
For Google: an https address with a domain, and registering Nasby in Google's console (they do it, with steps from me). For trying it out here, a made-up service in the tests is enough.

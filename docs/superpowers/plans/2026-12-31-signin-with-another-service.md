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
- After a restore from a backup nobody is connected, as nobody is signed in: a connection that ended since would be back otherwise.

## Tasks
1. Server and tests (Opus). Then a second reader (Opus): it's the front door.
2. Web: sign-in page, Your account, Settings (Sonnet).
3. Apps: iPhone, iPad, Mac (Sonnet).
4. README: Google and Authentik step by step (Haiku). Changelog, release.

## To try to break
An unknown Google account; the same email with another number; a changed, old or second-hand answer; another browser finishing what this one began (being signed in to somebody else's account); connecting to an account without its password; an account that's off or ended; the service away, slow, or answering nonsense; the button after it was turned off; a phone's code caught by another app; whether the page tells who has an account.

## Needs from the owner
For Google: an https address with a domain, and registering Nasby in Google's console (they do it, with steps from me). For trying it out here, a made-up service in the tests is enough.

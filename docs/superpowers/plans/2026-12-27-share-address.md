# Shared links on a public address: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Shared links use a public address that opens shared links and nothing else, and setting one up is easy.

**Architecture:** The web container listens on a second port, 8090, that serves only shared links and upload pages. A small
module decides which address links get and tests it from outside. The Remote access add-on reports its public addresses to it.

**Tech Stack:** Python 3.14, FastAPI, uvicorn 0.58, Postgres; TypeScript without a framework, built by esbuild.

**Spec:** `docs/superpowers/specs/2026-12-27-share-address-design.md`

## Global Constraints

- The port is `8090`; what a tunnel is pointed at is `http://web:8090`. It is never published in a compose file.
- Everything on 8080 stays exactly as it is. No new packages. Nothing is installed on this Mac.
- What people read is plain, short US English in OneNAS's own voice, no jargon; code comments say why, as those around them do.
- Tests: `DATABASE_URL=postgresql://localhost:5432/onenas_share_test ONENAS_TESTS=1 nice ~/.venvs/onenas/bin/pytest -q <files>`;
  only the files a task touches. Never the whole suite in a task.
- Web, from `app/web`: `ELECTRON_RUN_AS_NODE=1 "/Applications/Visual Studio Code.app/Contents/MacOS/Code" build.mjs`, then
  `python3 scripts/build_addons.py` from the top.
- Commits by path, author as in `git log -1 origin/main`, ending with the `Co-Authored-By` line of the commit before.

## Review Focus

- `/s/../api/items`, `//api/items`, `/static/../api`, `/s/x/../../api/me` on 8090: 404, never the app. (Task 1)
- A WebSocket or a signed-in owner's cookie on 8090: refused all the same. (Task 1)
- The public address answers with somebody's sign-in page, status 200: said as "signin", not "ok". (Task 2)
- Alerts used the Cloudflare address before it was narrowed to links: they move to an address that opens OneNAS. (Task 2)
- An Editor without a public address opens the Share box: "ask the owner", no button to a page they can't open. (Task 3)

---

### Task 1: The door on 8090 (strongest model: it decides what the internet can reach)

**Files:** Create `app/onenas/door.py`, `app/onenas/serve.py`, `tests/test_share_door.py`. Modify `app/onenas/api.py` (`Guard.__call__`),
`app/Dockerfile` (`CMD`).

**Interfaces, produces:** `door.LINKS_PORT = 8090`; `door.links_only(scope) -> bool`; `door.may(method: str, path: str) -> bool`;
`GET /s/check/{code}` → `{"code": code, "links_only": bool}` when `code` is the one in state `share_check`, else 404.

- [ ] Tests: on 8090 a live share, its file, its thumbnail, an upload page, a PUT to it and `/static/drop.js` answer as on 8080;
  every other route the app has answers 404 with the same page, also with the owner's cookie; the odd paths above; a WebSocket is closed.
- [ ] `may` matches whole paths by pattern, one per route, never by prefix. The Guard asks it before anything else.
- [ ] `serve.main()` binds 8080 and 8090 and hands both sockets to one `uvicorn.Server`; a test starts it and asks both.
- [ ] Run, commit.

### Task 2: Which address, and does it work (Sonnet)

**Files:** Create `app/onenas/public.py`, `tests/test_share_address.py`. Modify `app/onenas/shares.py`, `uploads.py`, `config.py`,
`setup.py` (`ADDRESSES`), `api.py` (router), `accounts.py` (who may ask), `addons/remote/addon_remote/{__init__,remote}.py`,
`tests/test_remote.py`, `tests/test_accounts_admin.py` (its list of settings).

**Interfaces, consumes:** Task 1's `GET /s/check/{code}`, `door.LINKS_PORT`. **Produces:**
- setting `share_url` / `SHARE_URL` (as `onenas_url`), in `ADDRESSES` as `("The address for shared links", "https://share.example.com")`
- `public.reach(url: str) -> str`: `"private"` for an IP in a private, loopback, link-local or 100.64.0.0/10 range, `*.ts.net`,
  `*.local`, `*.lan`, `*.home.arpa`, `localhost` or a name without a dot; else `"public"`
- `public.address(conn) -> dict` `{"url": str, "by": "typed" | "cloudflare" | "pangolin" | ""}`; `public.base(request) -> str`:
  that url, else `shares._base(request)`. Share and upload links use `public.base`; phones and the calendar stay on `_base`.
- `public.check(conn, url) -> dict` `{"state": "links" | "all" | "signin" | "other" | "away", "said": str, "at": iso}`: a new
  `secrets.token_urlsafe(16)` in state `share_check`, a GET of `<url>/s/check/<code>` without following redirects, 10 s.
  Right JSON → `links`/`all` by `links_only`; a redirect, 401, 403, or an HTML 200 → `signin`; another answer → `other`; none → `away`.
- `GET /api/shares/address` (whoever may share) → `{"url", "by", "reach", "can_set": bool, "check": dict | None}`; an account that
  isn't the owner's gets no `check`. `POST /api/shares/address/check` (owner) → the check, run now.
- `/api/shares` and `/api/upload-links` answers gain `"reach"`.
- add-on hook `share_address(conn) -> dict | None`; `POST /api/remote/share {"kind"}` picks between two; each public way in
  `/api/remote` gains `"opens": "links" | "all" | ""`, `"check"`, `"shares": bool`.

- [ ] Tests for each line above, with a stand-in web server for the five check states; the order typed > picked > the one that's on
  > as before; a way turned off falls back; `seen` keeps the address while the tunnel is briefly away.
- [ ] Cloudflare's ingress is accepted with `http://web:8080` and `http://web:8090`; when both exist, shared links take 8090's.
- [ ] A public way whose `opens` becomes `links` while `ONENAS_URL` is its address: `ONENAS_URL` goes back to `before`, else
  Tailscale's address, else empty. `POST /api/remote/links` for a links-only way answers 409.
- [ ] The add-on's worker checks a public way when its address is new, and once a day. The System check says `all` as a warning,
  `signin`, `other` and `away` as failures, with what to do.
- [ ] Run with `tests/test_remote.py`, commit.

### Task 3: What people see (Sonnet)

**Files:** Modify `app/web/src/security.ts`, `phone.ts`, `settings.ts`, `settings-types.ts`, `types.ts`, `addons/remote/web/remote.ts`.
Create `addons/remote/web/guide.ts` (steps and pictures). Build. Test: `tests/test_share_web.py` (as the other tests that read the page's code).

**Interfaces, consumes:** Task 2's answers. **Produces:** `guide.steps(kind, stage: "connect" | "route"): string`.

- [ ] Share box and "Get files from someone": one line on who can open the link, from `/api/shares/address`; private and
  `can_set` → button "Set up a public address" to `#/remote` (`#/addons` when the add-on isn't there); private and not → "Ask the
  owner for a public address". The hint after making goes by the link's `reach`, not by the page's own address.
- [ ] Settings → Sharing: "Address for shared links", what it is now and why, a field for one's own, "Test it" with the answer.
- [ ] Remote access: the guide in two stages, so only what's needed now shows. Pictures are inline HTML in the page's own colors,
  light and dark, with alt text, no text under 11 px, fine at 375 px wide. Words for Cloudflare:
  1. "Open **Networking → Tunnels** at Cloudflare" (link `https://dash.cloudflare.com/?to=/:account/tunnels`), "press **Create a tunnel** and name it `onenas`."
  2. "Choose **Docker** and copy the command. Don't run it: paste it here and OneNAS does the rest."
  then, once connected: 3. "Open the tunnel, then **Routes → Add route → Published application**." 4. "Type a name such as
  `share`, choose your domain, and set **Service URL** to `http://web:8090`" (Copy). "Press **Add route**." "OneNAS notices by itself and tests it."
  Before 1: "You need a free Cloudflare account and a domain that's on it." The advice to put Access in front goes.
  Pangolin: target `http`, `web`, port `8090`; "Pangolin puts its own sign-in in front of each address. Turn that off for this one:
  only shared links open here."
- [ ] A card for a way with `opens: "all"`: "This address opens all of OneNAS, with its sign-in page. To open only shared links,
  change **Service URL** to `http://web:8090`." With `links`: chip "Only shared links", and no "Use it in alerts and links".
- [ ] Type check, build, commit with the built files.

### Task 4: Words around it (Haiku)

**Files:** Modify `CHANGELOG.md` (Unreleased), `README.md` (remote access and sharing), `addons/remote/about.json`; run `scripts/build_addons.py`.

- [ ] Say what's new in the changelog's voice, and what somebody with a tunnel to 8080 changes. Commit.

### Last: look and check (this session)

- [ ] A trial server with made-up files: Share box, Sharing, Remote access in each state, light and dark, 375 px and wide.
- [ ] `test_share_*`, `test_remote`, `test_addons`, `test_accounts_*`, `test_connections`; then GitHub's own checks for the rest.
- [ ] The guide's words against Cloudflare's live pages, once the owner has signed in there.

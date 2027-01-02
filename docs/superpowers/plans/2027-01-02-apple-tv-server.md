# Apple TV, part 1: how a TV gets in (server) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a NAS can approve an Apple TV and accounts onto it with short codes, guard them with an optional PIN, and give the TV a sign-in that can only watch.

**Architecture:** one new module, `app/nasby/tv.py`, with four tables of its own that an older Nasby doesn't know. A TV proves itself with a key in a header; a person watching is a cookie of its own, `nasby_tv`, never a row in `sessions`. The Guard in `api.py` turns that cookie into the account with `"tv": <tv id>` set, and `accounts.allowed` then lets through only what `rights.TABLE` marks as open to TVs.

**Tech Stack:** Python 3.12, FastAPI, psycopg 3, Postgres; the web page in TypeScript as Settings is written on the day (Svelte if Settings has moved by then).

**Spec:** `docs/superpowers/specs/2027-01-02-apple-tv-design.md`. Read it first, and "What must never break" in `AGENTS.md`.

**This is plan 1 of 5.** The others are written when their turn comes, because they lean on what this one ships and on the trial: (0) a half-day trial of the iPhone handing the NAS's address to the TV, independent of this plan; (2) the iPhone's Settings › Devices; (3) the TV app: approve, who's watching, PIN, Home, Movies, player; (4) Photos, Music, Search; (5) the Apple TV home-screen row.

## Global Constraints

- Codes: six characters from `ABCDEFGHJKMNPQRSTUVWXYZ23456789`, good for 600 seconds, one use, kept only as a SHA-256 hash.
- PIN: `^\d{4,6}$`, kept with `auth.hash_password`, five wrong tries shut the TV account until it is approved again; approval clears the PIN.
- Wrong codes are limited like wrong passwords: `auth.FAIL_LIMIT` (5) per address in `auth.FAIL_WINDOW` (15 minutes), through `auth.one_try`.
- Keys and sign-in tokens: `secrets.token_urlsafe(32)`, kept only as hashes (`auth._digest`).
- Nothing about TVs is ever written to `sessions`. `auth.session_user` must answer `None` for a TV token.
- Every statement added to `schema.sql` can be repeated (`CREATE TABLE IF NOT EXISTS`, `ADD COLUMN IF NOT EXISTS`).
- Every new address gets exactly one line in `rights.TABLE` (`tests/test_accounts_table.py` fails otherwise).
- A refused TV call answers 403 with `"An Apple TV can only watch"`. Nothing refused may say whether the thing exists.
- Locked folders and sensitive photos are off every TV sign-in, the owner's included.
- Replies go through `schemas.py`, then `python app/web/tools/gen_api_types.py`.
- The name is Nasby only. No real names, addresses or tokens in code, tests or commits. Commit as the author of the last commit on `origin/main`.
- Server tests run only through the queue: `CI_LIKE=1 ~/.venvs/nasby/bin/python -I ~/VSCode/nasby/.claude/worktrees/.keep/sp/fixes/nas_pytest.py <checkout> -q tests/<file>`. Below, `RUN <file>` means that line.
- Work in a worktree of its own from `origin/main`; fetch first.

## Review Focus

1. **A new address added later.** Expected: closed to TVs. Pinned in Task 4 by a test that holds the literal list of TV-open addresses and fails when the table opens one more.
2. **A movie is playing when the account is removed.** Expected: the next piece of the stream is refused (401), not served to the end. Task 5.
3. **Two phones approve the same code in the same second.** Expected: one approval, the other told the code was used. Task 1.
4. **The NAS restarts between code and approval.** Expected: the code still works, as it is in the database, not in memory. Task 1.
5. **The account was renamed, turned off or deleted while "who's watching" is on screen.** Expected: opening it answers 410 with `"This account was turned off"` or the list simply no longer has it; never a sign-in. Task 3.

---

## File structure

| File | What it holds |
|---|---|
| `app/nasby/tv.py` (new) | Tables' reads and writes, codes, keys, PIN, sign-ins, and the router for `/api/tv/*` and `/api/tvs*` |
| `app/nasby/schema.sql` | `tvs`, `tv_codes`, `tv_accounts`, `tv_sessions` |
| `app/nasby/rights.py` | `Need.tv`, the lines for the new addresses, the mark on what a TV may call |
| `app/nasby/accounts.py` | `allowed()` goes by `user["tv"]` |
| `app/nasby/api.py` | The Guard reads `nasby_tv` and the open addresses `/api/tv/hello`, `/api/tv/wait` |
| `app/nasby/locked.py`, `sensitive.py` | Shut and hidden for a TV sign-in |
| `app/nasby/auth.py`, `accounts.py` | Ending TV accounts where sessions end |
| `app/nasby/schemas.py`, `app/web/src/api-types.ts` | Replies |
| `app/web/src/devices.ts` (new), `settings.ts`, `accounts-page.ts` | Settings › Devices; "For a TV" when making an account |
| `tests/test_tv_pairing.py`, `test_tv_accounts.py`, `test_tv_open.py`, `test_tv_watch_only.py`, `test_tv_ends.py`, `test_tv_page.py` (new) | One per task |
| `CHANGELOG.md`, `README.md`, `tests/web_ledger.json` | What people notice |

## Addresses (the whole interface, for every task)

| Address | Who | In | Out |
|---|---|---|---|
| `POST /api/tv/hello` | anyone | `{}` | `{"code","wait","expires_in":600}` |
| `GET /api/tv/wait` | header `X-Nasby-TV-Wait: <wait>` | | 202 `{"waiting":true}`; 200 `{"key","name"}` once; 410 `{"detail":"This code has ended"}` |
| `POST /api/tvs/approve` | owner, Admin | `{"code","name"}` | `{"id","name"}` |
| `POST /api/tv/accounts/code` | header `X-Nasby-TV-Key` | `{}` | `{"code","expires_in":600}` |
| `POST /api/tvs/accounts/approve` | every account | `{"code","account"?}` | `{"tv":{"id","name"},"account":{"display"}}` |
| `GET /api/tv/accounts` | TV key | | `[{"id","display","color","pin":bool,"shut":bool}]` |
| `POST /api/tv/open` | TV key | `{"id","pin"?}` | 200 + cookie `nasby_tv`; 401 `{"needs_pin":true}`; 403 `{"detail":"Wrong PIN","left":n}`; 423 shut; 410 gone |
| `POST /api/tv/close` | TV sign-in | | 204, cookie dropped |
| `PUT /api/tv/pin`, `DELETE /api/tv/pin` | TV sign-in | `{"pin"}` | 204 |
| `DELETE /api/tv/me` | TV sign-in | | 204: this account leaves this TV |
| `GET /api/tvs` | every account | | `[{"id","name","last_seen","accounts":[{"id","display","mine":bool}]}]` |
| `DELETE /api/tvs/{id}` | owner, Admin | | 204 |
| `DELETE /api/tvs/{id}/accounts/{ta}` | owner, Admin, or the account itself | | 204 |

`id` of a TV account is the row's own number in `tv_accounts`, never an account's number. `account` in approve is an account's number or `"owner"`; only the owner may send it, or an Admin for anyone but the owner. `GET /api/tvs`: the owner sees all; an Admin sees all TVs without the owner's account among `accounts`; everyone else sees only TVs their own account is on, and only themselves in `accounts`.

---

### Task 1: Tables, codes, approving a TV

**Files:** Create `app/nasby/tv.py`, `tests/test_tv_pairing.py`. Modify `app/nasby/schema.sql`, `rights.py` (lines for `hello`, `wait`, `tvs/approve`), `api.py` (include the router; `hello` and `wait` need no sign-in), `schemas.py`.

**Interfaces — produces:**
- Tables: `tvs(id, name, key_hash UNIQUE, approved_by BIGINT NULL, created_at, last_seen)`; `tv_codes(code_hash PRIMARY KEY, kind 'tv'|'account', tv_id NULL, wait_hash NULL, key_once TEXT NULL, expires_at, used_at NULL, ip)`; `tv_accounts(id, tv_id REFERENCES tvs ON DELETE CASCADE, user_id BIGINT NULL, pin_hash NULL, pin_fails INT DEFAULT 0, shut BOOL DEFAULT false, pw_mark TEXT, added_at)` with a unique index on `(tv_id, COALESCE(user_id, 0))`; `tv_sessions(token_hash PRIMARY KEY, ta_id REFERENCES tv_accounts ON DELETE CASCADE, created_at, last_seen, expires_at)`.
- `tv.new_code(conn, kind: str, ip: str | None, tv_id: int | None = None) -> tuple[str, str | None]` (the code, and for `'tv'` the wait token).
- `tv.use_code(conn, code: str, kind: str) -> dict | None`: marks it used in the same statement that finds it (`UPDATE … WHERE used_at IS NULL AND expires_at > now() RETURNING`), so two callers can't both win.
- `tv.tv_by_key(conn, key: str) -> dict | None`: the TV row, touching `last_seen` at most every 5 minutes.
- `tv.router`.

- [ ] **Step 1: Write the failing tests** in `tests/test_tv_pairing.py` (module fixture: `reset_db()`, `client()`, as `tests/test_accounts_table.py` does; sign in as Admin and Editor as `tests/test_accounts_rights.py` does):
  - `test_hello_gives_a_code_and_nothing_else`: reply keys are exactly `{"code","wait","expires_in"}`; code matches `^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{6}$`; `expires_in == 600`.
  - `test_wait_is_202_until_approved_then_gives_the_key_once`: 202, approve as owner with name `"Living room"`, 200 with `key`, then 410.
  - `test_only_hashes_are_kept`: no row of `tv_codes` or `tvs` contains the code, the wait token or the key.
  - `test_an_editor_cant_approve` (403) and `test_an_admin_can`.
  - `test_a_code_ends_after_ten_minutes` (set `expires_at` back; approve answers 404 `"No such code"`), `test_a_code_works_once`.
  - `test_two_approvals_at_once_make_one_tv`: two threads approve the same code; exactly one 200, one row in `tvs`.
  - `test_five_wrong_codes_lock_the_address`: sixth try answers 429.
  - `test_a_code_survives_a_restart`: `hello`, build a fresh app client, approve: 200.
  - `test_at_most_five_open_codes_from_one_address`: sixth `hello` answers 429.
  - `test_a_tv_token_is_no_session`: `auth.session_user(conn, key)` is `None`; `sessions` has no new row.
- [ ] **Step 2:** `RUN tests/test_tv_pairing.py`. Expected: all fail, `nasby.tv` missing.
- [ ] **Step 3:** Add the four tables to `schema.sql` under a comment naming the version. Implement the three functions and the three addresses. A wrong or ended code and a used one answer the same 404 `"No such code"`, inside `auth.one_try`. Approving notes `activity` kind `security`: `Apple TV "Living room" approved`.
- [ ] **Step 4:** `RUN tests/test_tv_pairing.py tests/test_accounts_table.py`. Expected: pass.
- [ ] **Step 5:** Commit: "An Apple TV can be approved with a code".

### Task 2: Accounts on a TV

**Files:** Modify `app/nasby/tv.py`, `rights.py`, `schemas.py`. Create `tests/test_tv_accounts.py`.

**Interfaces — consumes:** `new_code`, `use_code`, `tv_by_key`. **Produces:**
- `tv.add_account(conn, tv_id: int, user_id: int | None) -> int`: the TV account's id; on one that exists it clears `pin_hash`, `pin_fails`, `shut` and renews `pw_mark`.
- `tv.pw_mark(conn, user_id: int | None) -> str`: SHA-256 of the account's password hash (`auth.owners_hash` for the owner).
- `tv.live(conn, ta: dict) -> bool`: the account exists, passes `accounts`' own live check (turned off, `ends_on`), and `pw_mark` still matches. A TV account that isn't live is deleted there and then.
- `tv.accounts_on(conn, tv_id: int) -> list[dict]`: only live ones.

- [ ] **Step 1: Failing tests:**
  - `test_without_a_key_nothing_is_listed`: `GET /api/tv/accounts` with no key, a wrong key and a removed TV's key: 401 each, same body.
  - `test_an_account_adds_itself`: Editor approves the code; the list has one entry with keys exactly `{"id","display","color","pin","shut"}`.
  - `test_the_list_names_no_one_else`: with three accounts on the NAS and one on the TV, the reply's text contains neither of the other two names.
  - `test_the_owner_adds_streaming_for_it`: owner sends `account: <viewer's number>`; `test_an_editor_cant_add_somebody_else` (403); `test_an_admin_cant_add_the_owner` (403).
  - `test_adding_again_clears_the_pin_and_opens_a_shut_one`.
  - `test_what_each_sees_in_tvs`: owner all; Admin no owner entry; Editor only the TV it is on and only itself; a Viewer on no TV gets `[]`.
  - `test_removing`: Admin removes a TV (its key then answers 401); an account removes itself; an Editor can't remove another's (403, and 404 for a TV it isn't on, the same as for one that doesn't exist).
- [ ] **Step 2:** `RUN tests/test_tv_accounts.py`. Expected: fail.
- [ ] **Step 3:** Implement. `GET /api/tvs` filters in SQL by who asks, never after the fact.
- [ ] **Step 4:** Run, expect pass. **Step 5:** Commit: "Accounts are approved onto an Apple TV one by one".

### Task 3: Opening an account, and the PIN

**Files:** Modify `app/nasby/tv.py`, `api.py` (Guard), `rights.py`, `schemas.py`. Create `tests/test_tv_open.py`.

**Interfaces — produces:**
- Cookie `nasby_tv`: HttpOnly, SameSite=Lax, 30 days sliding like `auth.SESSION_DAYS`.
- `tv.watcher(conn, token: str) -> dict | None`: the account as `accounts.as_account` gives it, plus `"tv": <tv id>` and `"ta": <tv account id>`; `None` and the row deleted when `tv.live` says no or the TV is gone.
- In `api.py`'s Guard: when `nasby_tv` is present it decides alone; `nasby_session` beside it is ignored for that request.

- [ ] **Step 1: Failing tests:**
  - `test_open_without_a_pin_signs_in`: 200, `Set-Cookie: nasby_tv`; `GET /api/library` then answers 200.
  - `test_pin_rules`: `"123"`, `"1234567"`, `"12a4"` refused with 422 `"A PIN is 4 to 6 digits"`; `"1234"` and `"123456"` taken.
  - `test_with_a_pin_open_needs_it`: no pin → 401 `{"needs_pin": true}`; wrong → 403 with `left == 4`; right → 200 and `pin_fails` back to 0.
  - `test_five_wrong_pins_shut_it`: fifth wrong → 423 `"Approve this account from your iPhone or the web page"`; the right PIN afterwards is 423 too; the list shows `shut: true`; `activity` has a `security` line naming the TV.
  - `test_the_pin_is_kept_only_hashed`.
  - `test_a_turned_off_account_cant_be_opened`: 410 `"This account was turned off"`, and the list no longer has it.
  - `test_a_renamed_account_opens_under_its_new_name`.
  - `test_close_ends_the_sign_in`: after `POST /api/tv/close`, the old cookie answers 401.
  - `test_the_cookie_of_one_tv_is_nothing_on_another`.
- [ ] **Step 2:** Run, expect fail. **Step 3:** Implement. Wrong PINs count in one statement (`UPDATE … SET pin_fails = pin_fails + 1 … RETURNING`). **Step 4:** Run, expect pass. **Step 5:** Commit: "An account on an Apple TV opens with its PIN, if it has one".

### Task 4: A TV sign-in can only watch

**Files:** Modify `app/nasby/rights.py`, `accounts.py`, `locked.py`, `sensitive.py`. Create `tests/test_tv_watch_only.py`.

**Interfaces — produces:**
- `rights.Need` gains `tv: bool = False`. A line that a TV may call is written with `rights.tv(need)`, which returns the same `Need` with `tv=True`.
- `accounts.allowed(user, method, path)`: first line, before the owner's shortcut: `if user.get("tv") and not ((n := rights.need_for(method, path)) and n.tv): return False`.
- `accounts.on_tv(u: dict | None = None) -> bool`.

**Open to TVs, and nothing else** (the test holds this list word for word): the Library's lists, one item and its progress and seen marks; albums and one album; people and one person; places; the photo timeline, its months, filters and Immich's pictures; Music's lists and position; search; an item's details, thumbnail, file and stream, with starting a stream; the account's own name and preferences (read); `/api/tv/close`, `/api/tv/pin`, `/api/tv/me`. Write them as the exact patterns `rights.TABLE` already has for each; where one pattern mixes reading with something else, split the line.

- [ ] **Step 1: Failing tests:**
  - `test_exactly_these_are_open_to_a_tv`: `{(m, p) for m, p, need in rights.TABLE if need.tv} == OPEN`, with `OPEN` written out in the test.
  - `test_everything_else_is_refused_for_the_owner_too`: for every route of the app not in `OPEN`, a TV sign-in of the owner gets 403 `"An Apple TV can only watch"` (walk the routes as `tests/test_accounts_table.py::_routes` does).
  - `test_a_tv_cant_trash_move_share_upload_or_change_settings`: five named calls, each 403, and nothing changed on disk or in the database.
  - `test_locked_folders_arent_there`: with a locked folder holding a movie, the owner's TV sign-in finds it in no Library list, no search, no count; its file and thumbnail by number answer exactly what a number that doesn't exist answers; `/api/locked/unlock` is 403.
  - `test_sensitive_photos_arent_there`: with the owner's own preference set to "shown", a marked photo is in no timeline, album, person, place or search reply of the TV sign-in; its thumbnail, file and details by number answer as for one that doesn't exist.
  - `test_a_viewer_kept_to_one_folder`: sees its folder's movie; searching a file name outside it finds nothing; the timeline and Music answer what they answer that account elsewhere (403).
  - `test_saving_its_place_is_the_accounts_own`: progress put by the TV sign-in is read back by the same account's ordinary session.
  - `test_two_tvs_play_the_same_movie`: starting the stream on a second TV sign-in of the same account doesn't stop the first (`player.py` stops an earlier stream of the same item per account today; key it by sign-in for TVs).
- [ ] **Step 2:** Run, expect fail. **Step 3:** Implement. In `locked.py` a TV sign-in counts as somebody who isn't the owner and has nothing unlocked. In `sensitive.py` a TV sign-in counts as "hidden, locked by the owner" in `sql`, `check_item` and `check_details`. **Step 4:** `RUN tests/test_tv_watch_only.py tests/test_accounts_table.py tests/test_accounts_rights.py`, expect pass; then the test files for `locked` and `sensitive`, which must pass unchanged. **Step 5:** Commit: "An Apple TV can only watch, and never sees locked or sensitive things".

### Task 5: When access ends

**Files:** Modify `app/nasby/tv.py`, `auth.py` (`end_all_sessions`), `accounts.py` (turning off, deleting, changing a password, "sign out all others"). Create `tests/test_tv_ends.py`.

**Interfaces — produces:** `tv.end_account(conn, user_id: int | None) -> None` (off every TV), called from each of those places in the same transaction.

- [ ] **Step 1: Failing tests,** each with a TV sign-in that was answering 200 a moment before:
  - `test_removing_the_tv`, `test_removing_the_account_from_the_tv`, `test_turning_the_account_off`, `test_the_account_ran_out` (`ends_on` yesterday, nothing else called), `test_deleting_the_account`, `test_changing_its_password`, `test_sign_out_everywhere`, `test_sign_out_all_others`: the next request is 401; for the last six the account is also gone from `GET /api/tv/accounts`.
  - `test_a_playing_movie_stops_at_the_next_piece`: a ranged `GET` of the stream is 206, the account is removed, the next range is 401.
  - `test_a_password_changed_behind_its_back`: set the account's password hash directly in the database, as an older version would have; the next request is 401 and the TV account is gone.
  - `test_the_log_says_so`: `activity` has lines for the TV removed and the account removed, naming the TV, with no account name that the reader may not see.
- [ ] **Step 2:** Run, expect fail. **Step 3:** Implement. **Step 4:** Run with `tests/test_auth.py`, expect pass. **Step 5:** Commit: "Access on an Apple TV ends when it ends anywhere else".

### Task 6: Settings › Devices on the web, and "For a TV"

**Files:** Create `app/web/src/devices.ts`, `tests/test_tv_page.py`. Modify `app/web/src/settings.ts`, `accounts-page.ts`, `app/nasby/static/app.css` only if a rule is truly missing, `tests/web_ledger.json`, `CHANGELOG.md`, `README.md`.

Look first: if Settings has moved to Svelte on `origin/main`, write this the way the moved Settings is written, and follow `docs/superpowers/plans/2027-01-01-svelte.md`.

What the person sees, in Settings beside Security: a card **Devices**. One row per Apple TV: its name, "Last used 2 hours ago", the accounts on it as small chips, and a small bin icon (44 px on touch) that asks "Remove Living room? Everyone watching on it is signed out." Below, one field and button: **Add an Apple TV** — "Enter the code shown on the TV", then a name (default "Apple TV"). For an account that isn't the owner or an Admin the field reads **Add my account to an Apple TV**. The owner sees a menu beside it, "Add … to this TV", listing accounts. Empty: "No Apple TV yet. Open Nasby on an Apple TV to get a code." A wrong code says "No such code. Codes work for 10 minutes." In Accounts, making an account gains the choice **For a TV**, which sets Viewer and opens the folder picker; the password field stays.

- [ ] **Step 1: Failing tests** in `tests/test_tv_page.py`: the page's source calls each of `/api/tvs`, `/api/tvs/approve`, `/api/tvs/accounts/approve`; the three texts above are present word for word; add the line `tests/web_ledger.json` asks for.
- [ ] **Step 2:** Run, expect fail. **Step 3:** Implement; `python app/web/tools/gen_api_types.py`; type check as `AGENTS.md` says, compared with the same run on `main`.
- [ ] **Step 4:** Build the page (`python3 -I ~/VSCode/nasby/.claude/webbuild/build_web.py <checkout>`), start `ios/dev/test_server.py` on ports and a database of its own, and look at Devices as the owner, an Admin, an Editor and a Viewer kept to one folder, light and dark, desktop and phone width. Approve a TV by calling `/api/tv/hello` with `curl`. Stop the server and drop its database afterwards.
- [ ] **Step 5:** `CHANGELOG.md` under `## Unreleased`: "Settings has Devices: approve an Apple TV with a code, choose which accounts may be used on it, and remove it again. (The Apple TV app itself follows.)" README: one line where it describes Settings. Commit: "Settings lists Apple TVs, and approves and removes them".

### Task 7: Going back, and the release

- [ ] **Step 1:** With the branch's server and two TVs set up in a test database, check out the last release tag in a second worktree and start it against the same database. Expected: it starts; a TV key and a TV cookie both answer 401; no account can do more than before. Start the branch's server again: the TVs are still listed. Write down what was run and seen in the pull request.
- [ ] **Step 2:** `mypy` in `app/`; `RUN` for the six new test files and `tests/test_accounts_*.py`, split in two runs.
- [ ] **Step 3:** Fetch, pick the next middle number, `bash scripts/release.sh X.Y.0 "Apple TVs can be approved in Settings"`, then Shipping in `AGENTS.md`: all checks green on a branch that has today's `main`, `gh pr merge <n> --squash --admin`, wait for the tag.
- [ ] **Step 4:** Note the version in the spec's "Order of work" as the one the TV app needs.

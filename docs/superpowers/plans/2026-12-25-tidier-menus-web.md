# Tidier menus, web app: implementation plan

**Goal:** the side menu, the phone's More and Settings in the approved layout, without disturbing menus people have arranged.
**Architecture:** new defaults and display names over the existing groups, merges and per-account options. Stored group names don't change.
**Spec:** [2026-12-25-tidier-menus-design.md](../specs/2026-12-25-tidier-menus-design.md). Branch `tidy-menus`, from `origin/main` (v0.26.0). Executed in one session.

## Global constraints
- Stored names stay `Main`, `Library`, `Organize`, `System`, `Add-ons`; routes and old settings addresses keep working.
- No `any`, `@ts-ignore`. Built `web.js` of a changed add-on is committed, with new hashes in `addons/index.json`.
- Merging and releasing need the owner's yes.

## Review focus
1. An account with "One plain list" saved must not gain an Add-ons heading: tested in `tests/test_round17.py`.
2. An account that had folded "Main" or "System" must still see those items, which have no heading to unfold them.
3. The owner editing another account's menu must not change that account from the Everywhere fields on the same page.
4. A page whose merge is off, or whose siblings are hidden, still has a way in.
5. An account limited to folders, a viewer and an editor get no owner pages (Recycle bin, What changed, Free up space).

## Task 1: side menu and More
Files: `router.ts`, `events.ts`, `palette.ts`, `menu-settings.ts`, `library.ts`, `app.css`, `prefs.py`, `prefs-types.ts` (generated), `tests/test_round17.py`.
- [ ] Test: `addons.group` is true by default; false when only `menu.groups: false` is saved; a saved value wins.
- [ ] `prefs.effective` does that. `GROUP_LABEL: Record<string,string>` and `menuGroups(items): {id, label, items}[]` in `router.ts`, used by the side menu and More.
- [ ] `SETUP_PAGES = ["ai", "remote"]` leave the menu; Search leaves it but stays a tab choice.
- [ ] More lists every visible page not on the tab bar.

## Task 2: Settings
Files: `settings.ts`, `settings-search.ts`, `menu-settings.ts`, `app.css`.
- [ ] `SET_GROUPS` gets a heading and the ten sections; `OLD_GROUPS` maps `general` and `rules`.
- [ ] `organize`, `ai` and `immich` give up fields to `scanning`, `trashdays`, `photoset`; the first-time setup still shows them all.
- [ ] Every `data-k` field that was on a Settings page before is on exactly one now.

## Task 3: wording, README, changelog; the AI and Shipping add-ons' links and rebuilt files

## Task 4: checks
Type check, build, `mypy`, the prefs, add-on, schema and settings tests; then the real page in a browser for owner, editor, viewer and limited accounts, on desktop and phone widths.

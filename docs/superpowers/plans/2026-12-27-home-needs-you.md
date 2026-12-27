# Home "Needs you" card Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Home shows the hold warning, what waits in Review and the PDFs that need a password as rows of one gold "Needs you" card.

**Architecture:** `home.ts` builds the card from the three answers it already asks for; `changes.ts` gives the hold as a row beside its full banner (same words, same buttons). Styles in `app.css`; the hero's styles go.

**Tech Stack:** TypeScript (esbuild), plain CSS, pytest reading the source (the web app has no tests of its own).

**Spec:** `docs/superpowers/specs/2026-12-27-home-needs-you-design.md`

## Global Constraints

- The card keeps the hero's gold (`background:var(--fill)`, `color:var(--accent-ink)`): the owner asked for that after reading the spec, and it goes before the spec's "the gold hero goes away".
- The hold row is first, is never inside `<details>`, and reads in the warning color on a panel of its own.
- Order: hold, review, PDFs. The card is absent with no rows.
- The review row shows under the hero's rule (`order[0] === "review" && g.total > 0`).
- No server change. No `any`, no `@ts-ignore` (CI greps for them).

## Review Focus

- One file waiting / one PDF: the words are singular ("is waiting", "Review it", "Skip it").
- 200 or more locked PDFs: "200 or more", and "and N more" under the first five.
- A hold from an unfinished move: one button, "Finish the move", no "carry on".
- An account that may not open Review or organize: its rows aren't there, and the card isn't when nothing is left.
- A narrow screen: a row's button wraps under its words.

---

### Task 1: The card

**Files:**
- Modify: `app/web/src/changes.ts` (add `holdRowHTML`, sharing words and buttons with `holdHTML`)
- Modify: `app/web/src/home.ts` (`needsHTML` replaces `heroHTML` and `lockedHTML`)
- Modify: `app/onenas/static/app.css` (`.hneed*` in, `.hhero*` out)
- Test: `tests/test_home_needs_you.py`

**Interfaces:**
- Produces: `holdRowHTML(h: Changes["hold"]): string` in `changes.ts`; `needsHTML(hold, g | null, locked): string` in `home.ts`.

- [ ] Step 1: write `tests/test_home_needs_you.py` (one card, the order, the hold never folds, singular words, gold kept, hero gone, the Changes page's banner unchanged); run it, see it fail.
- [ ] Step 2: write the code and styles; run the test, `npx tsc --noEmit -p .`, `node build.mjs`.
- [ ] Step 3: look at it in a browser, wide and narrow, light and dark, with all three rows, one row, and none.
- [ ] Step 4: CHANGELOG line; commit.

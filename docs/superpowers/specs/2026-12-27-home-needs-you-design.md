# Home: one "Needs you" card

## Why

Home opens with up to three unrelated boxes stacked on top of each other: the hold warning, the PDFs that need a password, and the gold review hero. Each has its own look and its own buttons, and together they push the rest of Home far down. The owner wants one streamlined spot that says what is waiting for them.

## Goals

- One card at the top of Home, one row per thing that needs the person.
- About a quarter of today's height when all three are present.
- Every row's main action stays one click away.
- Room for other things to join later without a redesign.

## Non-goals

- No new kinds of row now (drives needing attention, a failed restore check, bit-rot findings stay in "Storage & backups").
- No change to the "What changed" page: it keeps its own full hold banner.
- No server change; the same three requests feed the card.
- The iPhone app is not touched.

## Anti-goal

The hold warning must never get quieter. It is the one row where waiting can cost files: it stays red, stays first, and never collapses.

## Approaches

- **A. One "Needs you" card with a row per thing (chosen by the owner).** Smallest change in meaning, big saving in height, extensible.
- B. Fold everything into the gold hero. Keeps today's look, but a red warning inside a gold block reads badly and the hero vanishes when nothing waits for review.
- C. A one-line strip of chips. Smallest, but shrinks a possible ransomware warning to a chip and puts every action a click further away.

## Design

```
Needs you · 3
🛡  Off-site copies and clean-ups are on hold. 53,993 files changed…   [These changes were mine: carry on] [See what changed]
    So good copies aren't replaced by damaged ones. …
📁  2,142 files are waiting for your yes                               [Review them]   ⌄
🔒  7 PDFs need a password                                             [Skip all]      ⌄
```

- **The card** shows when at least one row exists and is absent otherwise. Its heading is "Needs you" with the number of rows.
- **Order** is fixed: hold, review, PDFs.
- **Hold row**: red tint, both lines of text as today, the same buttons as today for each cause (changes: "These changes were mine: carry on" + "See what changed"; emptied main folder: "I took them out: carry on" + "See what changed"; unfinished move: "Finish the move"). No ⌄.
- **Review row**: the count sentence as today, the button "Review them/it", ⌄ opens the top four destination folders with their counts, each leading to Review on that folder as today. It appears under the rule the hero has today (Review is first in the person's card order and something waits); otherwise the Review card stays in the grid as today.
- **PDF row**: the count sentence, "Skip all/it", ⌄ opens the first five names (each opens the file to type its password) and "and N more".
- **Opening a row** uses the browser's own disclosure (`<details>`), closed at first; nothing is remembered between visits.
- **Narrow screens**: a row's buttons wrap under its text.
- **Who sees what** is unchanged: each row keeps today's rule (hold: when the server reports one; review: accounts that may open Review; PDFs: accounts that may organize).

## Calls made by the builder (not decided by the owner)

- ~~The gold hero block goes away.~~ Overruled by the owner on reading this: "keep the gold hero look to it so it stands out". The whole card is in the hero's color, and the hold is a panel of its own inside it, in the warning's color. The hero's sentence and folders live on in the review row.
- The explanatory line "OneNAS worked out where they belong. Nothing moves until you approve it." moves into the opened part of the review row.
- Rows are closed at first, including when there is only one row.

## Left to the builder

- Class names and exact spacing in `app/onenas/static/app.css`, reusing the existing card, row and list styles.
- Whether `holdHTML` in `changes.ts` gains a compact form or Home builds its own row from the same data.
- Removing the hero's styles once nothing uses them.

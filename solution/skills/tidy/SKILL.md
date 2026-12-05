---
name: tidy
description: Clean up the project's instructions with lore. Use when the user asks to tidy, shorten or de-duplicate CLAUDE.md or the project memory, or when lore reports the CLAUDE.md block is over budget.
---

1. Run `lore audit`.
2. For each finding, propose one fix in one line:
   - **overlap**: merge with `lore add --supersedes`, using one combined sentence that keeps every reason.
   - **stale**: run the printed `lore replace-line` command, or ask what replaced the missing thing.
   - **place**: run the printed `lore move-line`.
   - **check**: ask the user, then `lore update ID` or `lore retire ID --reason …`.
   - **budget**: suggest ending notes that no longer matter.
3. Apply only what the user accepts, then run `lore check`.

Never edit `.claude/lore/` or `.claude/rules/lore/` by hand.

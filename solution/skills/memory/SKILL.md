---
name: memory
description: Show this project's memory kept by lore. Use when the user asks what was agreed, why a rule exists, which rules apply to a file, or wants an audit of stale, misplaced or duplicate instructions.
argument-hint: "[list | why <path> | audit]"
---

Run the matching lore command and summarise the result in plain words:

- no argument or `list`: `lore list`
- `why <path>`: `lore why <path>` (each note with who, when, why and where it came from)
- `audit`: `lore audit`, then offer to apply each suggested fix (`lore replace-line`, `lore move-line`, `lore retire`, `lore update`). Apply only the ones the user accepts.

The full record with history is `.claude/lore/LORE.md`. Arguments: $ARGUMENTS

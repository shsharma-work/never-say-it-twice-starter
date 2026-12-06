---
name: unblock
description: Lift a lore block on a project rule (you only; Claude cannot run this). Usage /lore:unblock L-0003
disable-model-invocation: true
argument-hint: "<rule id, e.g. L-0003>"
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/bin/lore" unblock *)
---

The user lifted a lore block. lore's answer:

!`"${CLAUDE_PLUGIN_ROOT}/bin/lore" unblock "$0"`

Tell the user in one line what changed: the rule is back to reminders only (it still exists; it can block again if it keeps being broken). Do not run any other lore command.

**Their words:**
Unblock from terminal

**What I did:**
I checked the Claude Code skills docs. A skill can be marked so Claude can't invoke it (disable-model-invocation), and its `!` shell lines run while the skill loads, without PreToolUse hooks.
I added a /lore:unblock <id> skill built that way, so only the user can lift a block. For auto mode, where Claude Code may ask Claude to run the command instead, I added a UserPromptExpansion hook: when the user types /lore:unblock, lore allows that one unblock for that one rule for five minutes. Every other `lore unblock` from Claude is still refused, and the deny message now tells the user about /lore:unblock.
I added hook tests and an interactive test (eval/interactive.py --unblock) in the real terminal UI. Claude could not lift the block when asked; the user's /lore:unblock did (2/2). Unit tests pass and the plugin validates. I updated README.md, EVAL.md and GAPS.md.

**Files changed:**
- solution/skills/unblock/SKILL.md, solution/hooks/hooks.json, solution/lore/hook.py, solution/lore/enforce.py
- tests/test_hooks.py, eval/interactive.py
- README.md, EVAL.md, GAPS.md (one folder above this repo)
- .worklog/ (this entry)

**Where it stands:**
Done and committed locally; nothing is pushed, by their choice. Still open: ledger conflicts across branches, the demo video and submission.

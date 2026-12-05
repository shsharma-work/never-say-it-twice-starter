**Their words:**
(no new message; I kept working on the active goal while waiting for them to push)

**What I did:**
I fixed three low-cost gaps from GAPS.md that need no extra Claude sessions:
- lines lore adopts or moves now take their reason from the line itself, or say plainly that none was written and who added it, and the briefing asks for a reason;
- folder rules are shown again after a conversation is compacted;
- a "you did it again" complaint only counts against a clearly matching rule.

I added a test. 68 unit tests pass, and S6, S7 and LONG passed one regression try each. The fork is still at the starter commit.

**Files changed:**
- solution/lore/ops.py, solution/lore/enforce.py, solution/lore/hook.py, tests/test_ops.py
- GAPS.md (one folder above this repo)
- .worklog/ (this entry)

**Where it stands:**
Committed locally. Waiting for them to push, and to say go for the gaps that need Claude usage (blind cue set, LLM judge, held-out fixture).

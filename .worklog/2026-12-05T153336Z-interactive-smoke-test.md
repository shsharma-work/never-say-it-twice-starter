**Their words:**
Automatic smoke test

**What I did:**
I wrote eval/interactive.py. It drives the real interactive Claude Code UI through ./try-plugin in a pseudo-terminal: it types prompts, answers the folder-trust dialog, accepts permission prompts, and checks the files and saved transcripts afterwards.
The first runs failed because of the driver: it picked "No" on the trust dialog, treated the auto-mode footer as "busy", and passed on environment variables from this session that turned transcript saving off. I fixed all three.
Two of my checks were too strict, and I fixed them: a lore note mentioning "pip install" counted as running it, and reading files counted as a test attempt. I re-graded the kept run without new sessions.
Result: 6 of 6 checks passed in the real UI. The decision was kept and used, the tests ran the project way, pip install never ran, and the second test session started with ./dev test. lore caused no permission prompts. I added the results to EVAL.md.

**Files changed:**
- eval/interactive.py
- EVAL.md
- .worklog/ (this entry)

**Where it stands:**
Done and committed locally; nothing is pushed, by their choice. Still open: big-repo timing, unblocking from their own terminal, ledger conflicts across branches, the demo video and submission.

**Their words:**
Yes, run it all

**What I did:**
I re-measured everything on the final code, with the strict judge that sees only what Claude sees:
- our scenario set and the blind held-out set, 3 tries each;
- the real-UI regression: interactive smoke test 6/6, unblock 2/2.

I dry-ran the demo's lore steps directly on the hooks. This found a false "misplaced instruction" warning ("Settings live in `config/settings.yaml`"), which I fixed and tested. I updated DEMO.md to match what lore shows today.

The full run's misses were all "why" verdicts, so I made reason requests ask for the consequence, fixed the remember skill's weak example, and made lessons explain generic failures with what each package script runs (plus a quoting fix). I re-ran every affected scenario 3 times.

Final: blind held-out 48/48 (16/16 variants), our set 79/84 (24/28). The remaining misses are "why" verdicts on fixture rules written without any reason. I wrote this into EVAL.md and the README and published trimmed results. The final rules audit passes: ./check, plugin and marketplace validation, tests, work-log block identical, history intact. Nothing is pushed: they asked me not to push until they say so.

**Files changed:**
- solution/lore/ops.py, hook.py, failures.py, solution/skills/remember/SKILL.md
- tests/test_anchors.py, tests/test_hooks.py
- EVAL.md, README.md, eval/published/final-*-strict-judge.json
- DEMO.md (one folder above this repo)
- .worklog/ (this entry)

**Where it stands:**
Done and committed locally. Waiting for them: the commit author confirmation, the video, the Slack questions, and the push and submission when they ask.

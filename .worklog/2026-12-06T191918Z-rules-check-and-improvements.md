**Their words:**
Sure, but before doing that always also check against the Rules of the hackathon that this work is need to be submitted for hackathon and completes all the required action points. to achieve the success

**What I did:**
I saved their instruction as a standing memory. I audited the work against the hackathon rules and submission checklist:
- the work-log block is identical to the starter's;
- the first commit came after kick-off;
- the history is intact;
- there are no network or model calls;
- `./check`, the plugin and the marketplace all validate (I added a marketplace description to remove a warning);
- a fresh clone works end to end.

The results are in SUBMISSION_CHECKLIST.md. Open items are theirs (push, video, submit), plus two unclear points to ask the organisers.

Then the improvements, each re-checked against the rules:
- Soft hints skip chatter: blind false alarms 38% → 28%, recall unchanged.
- Every rendered line now states why, who/when, source, scope and end. Rules adopted from CLAUDE.md are rewritten in place in that format.
- The judge can grade only what Claude sees.
- Version 1.0.0, an MIT license, and a README that leads with results.
- Subagents get a briefing of scoped notes, lessons and blocks. Scoped rules re-show after compaction.
- The notebook heals after a conflicted branch merge.
- The harness gained a `--model` option.

The strict judge showed reasonless adopted rules fail "why" in every scenario, so I reversed my own change and restored the once-per-rule reason request. Held-out runs on Haiku and Sonnet found missing end-condition wordings, which I fixed; H2 now passes on Haiku. Results: Sonnet 15/16, Haiku 12/16 before the fix, original set 25/28 under the strict judge. 79 tests pass on Python 3.9 and 3.13, and ./check is green.

**Files changed:**
- solution/lore/cues.py, render.py, enforce.py, ops.py, hook.py, store.py, solution/hooks/hooks.json, solution/.claude-plugin/plugin.json, .claude-plugin/marketplace.json
- tests/test_hooks.py, tests/test_ops.py, eval/judge.py, eval/run.py
- README.md, EVAL.md, LICENSE
- SUBMISSION_CHECKLIST.md (one folder above this repo)
- .worklog/ (this entry)

**Where it stands:**
Done and committed locally. Waiting for them: the commit author name, the push, the video and the submission.

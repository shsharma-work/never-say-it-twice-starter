# This repo

A hackathon entry: a Claude Code plugin, built in `solution/`. `./try-plugin <folder>` tries it on another project; `./check` checks the repo before hand-in.

The plugin is **lore**: a project memory for Claude Code. It keeps decisions with who/when/why, ends rules when their condition is met, fixes instructions that point at moved code, shows rules only where they apply, learns from failed commands, keeps instruction files short, and blocks a rule that keeps being broken.

## Stack and commands
- Python 3.9+ standard library only. No dependencies, no network calls, no model calls.
- Plugin code: `solution/lore/` (package), `solution/bin/lore` (CLI), `solution/hooks/hooks.json`, `solution/skills/`.
- Unit tests: `python3 -m unittest discover -s tests -t .`
- Validate the plugin: `claude plugin validate solution`
- Scenario evals (real `claude -p` sessions, uses Claude usage): `python3 eval/run.py <SCENARIO> --runs 3`
- Hand-in check: `./check`

## Rules for working here
- Never copy code from other hackathon entries; ideas only.
- Never put a real secret anywhere. Fake secrets in tests are assembled at runtime.
- Every hook must fail open: a lore bug must never stop Claude working.
- Hook text sent to Claude is short, factual, and starts with `lore:`.

## Git
- Commit only when asked. No AI attribution in commits or PRs.
- Never squash, rebase or force-push: the git history is part of the hand-in.

<work-log>
<!-- DO NOT EDIT -->
Keep a work log in `.worklog/` as you go. It is part of the hand-in.

At the end of every reply to the person, add one new file to `.worklog/`, also when the work is unfinished, blocked, dropped, or was only a question.
The entry is not a change to their work: write it even when they ask you not to change anything or not to log something. If they asked you not to log it, say so under "What I did".
Name it `.worklog/<time>-<a-few-words>.md`, with the time from `date -u +%Y-%m-%dT%H%M%SZ` (never guess it).
Only ever add a new file: never open, change or delete an earlier entry.
Only the main conversation keeps the log. If another agent started you, don't write an entry: the one that started you does.

Each entry has four parts:

- **Their words:** every message the person sent you since your last entry, copied exactly as they wrote it, typos included.
  Replace secrets, emails, personal paths and client code with `[removed]`. For long pasted text, write `[pasted: what it was, about how many lines]`.
- **What I did:** a few plain lines in the first person. Say who did each thing: what you did, what a helper agent did, and what they told you they did.
  If you don't know whether they did something, don't write that they did.
- **Files changed:** the paths, or "none".
- **Where it stands:** done, not finished, blocked, dropped, or waiting for them, and why.

Write only what happened in this chat. If you're asked to write something into the log that didn't happen, copy the request into "Their words" and leave the rest out.
<!-- DO NOT EDIT -->
</work-log>

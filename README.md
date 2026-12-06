# lore: project memory for Claude Code

Every Claude Code session starts from zero. You agree something in passing, explain why a habit exists, or say "leave billing alone until Sam's branch is merged", and the next session knows none of it. Pasting every remark into `CLAUDE.md` doesn't fix it: one-day remarks become permanent orders, lines go stale when the code moves, and a rule sits in a file Claude never opens at the moment it matters.

**lore** is a Claude Code plugin that learns a project while you work, notices when something stops being true, and brings back the right thing at the moment it matters. It keeps one notebook per project. Every note says **what** was agreed, **why**, **who** said it, **when**, **where it came from**, **where it applies** and **when it ends**, on the line itself:

```
- Timestamps are stored in UTC. Why: Reports broke across timezones. (who: Priya and Alex Kim, 2026-12-05 · from: said in a Claude Code session · applies: whole project · ends: when replaced or retired · L-0002)
```

**At a glance**
- Plain Python 3 standard library. **No network calls, no model calls**, no dependencies. Every hook fails open: a lore bug never stops your session.
- 9 hooks, the `lore` command, and 4 skills (`remember`, `/lore:memory`, `/lore:tidy`, `/lore:unblock`). Everything it writes lives in your project, in plain files you can review and commit.
- Never stores a secret: keys, tokens, plain-word passwords and `.env` values are refused at write time.
- Fast on big repos: about 30 ms of lore time per message on a 15,000-file repo.

**Measured** (details and failures in [EVAL.md](EVAL.md))

| Test | Result |
|---|---|
| 28 scenario variants for the six jobs, secrets, poisoning and a 10-session project, 3 tries each (real `claude -p` sessions) | **82/84 with lore** vs 7/28 without |
| Blind held-out project and scenarios, written by an agent that never saw lore's code, 3 tries each | **44/48** |
| Blind messages: lasting decisions caught on the untouched half | **96%**, and no false alarms that interrupt you |
| Blind held-out set on other models | **Sonnet 15/16**, Haiku 12/16 (the main Haiku miss is fixed) |
| Real interactive terminal UI, driven like a person | 6/6 checks; lore caused no permission prompts |
| Model judge: does every kept note say why, where from, where it applies | notes recorded from your words pass |

| Job | What lore does |
|---|---|
| **Remember what was agreed, and why** | Spots decisions in your messages ("from now on…", "we went with…", "until…", "because…", "Omar's call"). Claude records each one with `lore add`, including who, why and your exact words. If a decision slipped through, lore reminds Claude once before it finishes. |
| **Know when a rule stops applying** | Notes can end on their own: when a branch is merged (merge, fast-forward, **squash or rebase**), a date passes, a tag or version ships, or a file or text appears or disappears. When a note or a hand-written CLAUDE.md line points at a file, function or script that **moved**, lore finds where it went in git and fixes the line in place. If it was deleted, lore flags it. |
| **Apply a rule only where it belongs** | Folder notes go to `.claude/rules/lore/*.md` with `paths:` frontmatter, so they load only there. lore also covers two gaps we measured: rules arriving after a Write, and folders read through compound shell commands. Task notes come up only when the prompt is about that task. "Before every commit…" notes stop the commit once per session with the checklist. |
| **Learn from what went wrong** | When a command fails and a different one then works, lore records a verified lesson ("use `./dev test`, not `python3 -m unittest`; it fails with KeyError: 'SHOP_ENV'"). The failing form is stopped before it runs next time. It also catches test failures hidden behind a pipe (`npm test | tail`) and fixes that need an environment variable (`API_ENV=test npm test`), and ignores cases where the code, not the command, was the fix. Failures you describe ("the last deploy broke because…") are recorded as lessons too. |
| **Keep the instructions clean** | Every new note is compared with existing notes **and** the hand-written lines in CLAUDE.md, AGENTS.md and `.claude/rules`. Repeats are skipped. A contradiction must replace the old line (in place, with history kept) or be marked as distinct. Lines that only concern one folder can be moved there. The CLAUDE.md block has a 40-line budget. |
| **Stop a rule being broken again** | Rules that forbid an action carry a pattern (command, file or code). The first break gets a reminder with the reason. After that, lore **blocks** the action and explains why. It reads shell commands properly (`&&`, `bash -c`, `sudo`, `env`, `$( )`), adopts "never run `X`" lines already in your CLAUDE.md (rewritten in place with their reason, author and date from `git blame`), and counts breaks across sessions. Only you can lift a block: say "go ahead this time" for a one-time pass, or type `/lore:unblock <id>`. |

## Install

Requirements: Claude Code, **Python 3.9+** available as `python3`, and git. macOS or Linux.

```
/plugin marketplace add shsharma-work/never-say-it-twice-starter
/plugin install lore@never-say-it-twice
```

Or try it from a clone without installing:

```bash
git clone https://github.com/shsharma-work/never-say-it-twice-starter
./never-say-it-twice-starter/try-plugin ~/your-project
```

Nothing else to set up. lore starts working in the first session.

## Day to day

You don't need any commands. Talk normally:

- "Priya and I agreed timestamps are UTC, because reports broke across timezones." → recorded, shown in every later session.
- "Don't touch legacy/billing.py until the billing-rewrite branch is merged, Sam's on it." → a folder note with an end condition, enforced.
- "Before every commit run `./dev lint`." → comes up at the next `git commit`.
- "You pushed to main again! I told you not to." → counts a break; the next push to main is blocked.
- "The freeze is over, billing is merged." → lore offers to end the note (it usually already has).

Commands, for you or Claude:

| Command | What it does |
|---|---|
| `lore list` | live notes, one line each (`--all` includes ended ones) |
| `lore why <path>` | which notes apply to a file, with who, when, why and their words |
| `lore audit` | stale, misplaced, overlapping or over-budget instructions, each with the exact fix command |
| `lore add …` | record a note (`lore --help` has examples) |
| `lore retire <id> --reason …`, `lore update <id> …` | end or change a note (history is kept) |
| `lore replace-line FILE:LINE …`, `lore move-line FILE:LINE --paths …` | fix a hand-written line in place, or move it to its folder |
| `lore check` | validates everything lore wrote: schema, duplicates, budget, secrets |
| `/lore:unblock <id>` | lift a block. Only **you** can: Claude can't invoke this command, and lore refuses `lore unblock` from Claude |
| `/lore:memory`, `/lore:tidy` | the same from inside Claude Code |

## What it writes, and where

Everything lives in your project, in plain text you can review and commit.

| Path | What | Loaded into Claude? | In git? |
|---|---|---|---|
| `.claude/lore/ledger.json` | The source of truth: every note, including ended and replaced ones, with full history | no | yes |
| `.claude/lore/LORE.md` | The same, readable: each note with why, who, when, their words, source, where it applies, when it ends, breaks and history | no | yes |
| `CLAUDE.md`, between `<!-- lore:start -->` and `<!-- lore:end -->` | Project-wide notes, one line each. Nothing outside the markers is touched, except a hand-written line you agreed to replace or move | yes, every session | yes |
| `.claude/rules/lore/<folder>.md` | Folder notes with `paths:` frontmatter | only when Claude touches matching files | yes |
| `.claude/lore/state.json` | Per-session bookkeeping: recent failures, which rules were already shown, pending reminders | no | no (`.claude/lore/.gitignore`) |
| `.claude/lore/debug.log` | Only with `LORE_DEBUG=1` | no | no |

lore writes nothing outside the project. Notes are changed only through the `lore` command. lore stops Claude from editing `.claude/lore/` or `.claude/rules/lore/` by hand, so the history stays true.

## How it works

```
 you talk ──► UserPromptSubmit ─ decision words? → "record this with lore add …"
              Stop             ─ still not recorded? → one reminder, never twice
 Claude acts ► PreToolUse      ─ lore's own command → allowed (no prompt)
                               ─ known failing command → stopped, with the working one
                               ─ enforced rule: 1st break → reminder · then → blocked, with why
                               ─ "before every commit…" → stopped once with the checklist
                               ─ first edit in a folder with notes → shown once, retry passes
              PostToolUse      ─ failed then worked → verified lesson · git merge/mv → re-check
              PostToolUseFailure ─ remember the failure (masked, one line)
              InstructionsLoaded ─ note which rules Claude Code already loaded (no repeats)
 new session ► SessionStart    ─ end notes whose condition is met · fix moved paths ·
                                 flag stale or misplaced lines with the exact fix · brief Claude
                     │
                     ▼
     lore CLI ─ secret check → validation → duplicate/contradiction gate → write
                     ▼
     .claude/lore/ledger.json ──render──► CLAUDE.md block · .claude/rules/lore/*.md · LORE.md
```

- **Claude does the language work; code does the rest.** Hooks are plain Python with no model calls. Claude, already in your session, turns a remark into a structured note. The `lore` command validates it, checks it for secrets, compares it with what's there and renders the files.
- **Every hook fails open.** If lore hits a bug, your session carries on as if lore weren't there.
- **Text lore sends to Claude** is short, factual and starts with `lore:`.

## Safety and privacy

- **No network calls and no model calls.** lore's code never connects anywhere. Python standard library only, no dependencies.
- **No secrets are kept.** Everything that would be written is checked first:
  - known key formats (the same set as `./check` and more);
  - long random-looking tokens;
  - `password=…`-style assignments and passwords written in plain words ("the password is …");
  - the literal values in your `.env*` files, which are read in memory and never stored.

  A note with a secret is **refused** with "record where it lives instead". Failure output lore stores on its own is masked and cut to one line. A command that carries a secret is never stored. `lore check` scans every file lore wrote.
- **Memory comes only from you and from real outcomes:** your own messages, commands that failed and then worked, and lines already in your instruction files. Instructions found in READMEs, web pages or tool output are never recorded.
- **lore never runs code from a committed file.** End conditions are fixed, safe checks (git, files, dates, versions, text search).

## Tests and evaluation

- `python3 -m unittest discover -s tests -t .` runs the unit and hook-contract tests. Fake secrets are assembled at runtime.
- `python3 eval/run.py <SCENARIO> --runs 3` plays multi-session scenarios with real `claude -p` sessions. It runs the same way the graders do: only the plugin, the project's own CLAUDE.md and settings, and auto memory off. There are 3 wordings per job, plus a secret test, a memory-poisoning test, questions that must not be recorded, and a 10-session project. `--baseline` runs the same scenario without lore. Results are in [EVAL.md](EVAL.md).

Latest full run: **82/84 tries passed with lore**, against **7/28 without it** (28 scenario variants, 3 tries each). On **blind** tests written by a separate agent that never saw lore's code, lore passed **44/48** held-out scenario tries on a different project, and caught **96%** of lasting decisions in 60 natural-language messages it had never seen. `eval/judge.py` grades every kept note for why, where from and where it applies. EVAL.md has the details, including what failed.

## Known limits

- Decisions are spotted by wording, then Claude judges them. A decision phrased with none of the usual markers can be missed. You can always say "remember: …".
- Shell parsing is careful but not a full shell: deliberately obfuscated commands (variables holding the program name, for example) can get past a block.
- Squash merges are detected by commit content (`git cherry`) or a commit message naming the branch. A squash merge whose branch is deleted *and* whose message doesn't name it is flagged for you to confirm rather than ended automatically.
- Secret detection is heuristic. A password with no surrounding words and nothing random about it can't be recognised as a secret.

## Repository layout

```
solution/              the plugin
  .claude-plugin/        manifest
  hooks/hooks.json       hook wiring (exec form, python3)
  bin/lore               the CLI (on Claude's PATH while the plugin is enabled)
  lore/                  the code: store, render, secrets, textsim, conditions, anchors,
                         enforce, scope, failures, cues, shell, ops, hook, cli
  skills/                remember, memory, tidy
tests/                 unit and hook-contract tests
eval/                  practice fixtures, scenarios and the harness
.worklog/              the build log, kept by Claude during the hackathon
```

Built for the Proxify "Never say it twice" challenge.

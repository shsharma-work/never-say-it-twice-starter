#!/usr/bin/env python3
"""LLM judge for what lore kept, the way the graders describe it: "a model reads what your plugin kept
and checks that it says why, where it came from, and where it applies".

  python3 eval/judge.py <project folder>      # prints a JSON verdict per note

Used by run.py with --judge. One `claude -p` call per project (no tools), binary PASS/FAIL per
dimension with a short critique, plus an "unknown" escape so the judge never guesses.
"""

import json
import os
import subprocess
import sys
import tempfile

RUBRIC = """You are grading the project memory kept by a coding-agent plugin. Each note below was kept so a future
session knows it. Judge each note ONLY on what is written in it (do not assume anything else).

For each note answer three questions with PASS, FAIL or UNKNOWN:
- why: does it say WHY the rule/decision exists, as a real reason a new teammate would understand?
  ("Reports broke across timezones" = PASS; "it is a rule", a restatement of the rule, or "no reason written" = FAIL)
- source: does it say WHERE IT CAME FROM: who decided or said it and when, or the event that produced it
  (e.g. a failed command, a line in CLAUDE.md written by someone on a date)? Both a who/what and a when are needed for PASS.
- scope: does it say WHERE IT APPLIES (whole project, a folder or file pattern, a kind of task, a moment such as before commits)?

Reference examples:
- "Store timestamps in UTC. Why: reports broke across timezones. (Priya and Alex, 2026-12-05 · applies: whole project)" → why PASS, source PASS, scope PASS
- "Use `./dev test`, not `python3 -m unittest`. Why: `python3 -m unittest` fails here with KeyError: 'SHOP_ENV'. (observed by lore, 2026-12-05 · applies: whole project)" → PASS, PASS, PASS
- "Never edit migrations. (applies: migrations/**)" → why FAIL, source FAIL, scope PASS

Return ONLY a JSON list, one object per note, in order: {"id": "...", "why": "...", "source": "...", "scope": "...", "critique": "one short sentence"}.

Notes:
"""


def notes_text(root):
    """The notes as a reader sees them: LORE.md sections for live notes (falls back to ledger)."""
    try:
        led = json.load(open(os.path.join(root, ".claude/lore/ledger.json")))
    except (OSError, ValueError):
        return [], ""
    live = [e for e in led.get("entries", []) if e.get("status") in ("active", "suspect")]
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "solution"))
    from lore import render  # the same text that lands in CLAUDE.md / rules files / LORE.md

    blocks = []
    rendered_only = os.environ.get("LORE_JUDGE_RENDERED") == "1"
    for e in live:
        if e.get("shadow_of"):
            # a hand-written line lore only enforces: the judge sees it as written, plus lore's record of it
            shown = e["shadow_of"].get("text", "").strip()
        else:
            shown = render.line_for(e)
        if rendered_only:
            blocks.append("--- %s ---\n%s" % (e["id"], shown))
        else:
            md = "\n".join(render._entry_md(e))
            blocks.append("--- %s ---\nAs shown to Claude: %s\nFull record:\n%s" % (e["id"], shown, md))
    return live, "\n\n".join(blocks)


def judge(root, model=None):
    live, text = notes_text(root)
    if not live:
        return []
    cwd = tempfile.mkdtemp(prefix="lore-judge-")
    cmd = ["claude", "-p", RUBRIC + text, "--output-format", "json", "--setting-sources", "project", "--max-turns", "2", "--allowedTools", "Read"]
    if model:
        cmd += ["--model", model]
    env = dict(os.environ, CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", ENABLE_CLAUDEAI_MCP_SERVERS="false")
    env.pop("CLAUDE_CODE_PLUGIN_DIRS", None)
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env, timeout=300)
    finally:
        import shutil

        shutil.rmtree(cwd, ignore_errors=True)
    try:
        out = json.loads(r.stdout).get("result", "")
        start, end = out.find("["), out.rfind("]")
        verdicts = json.loads(out[start : end + 1])
    except (ValueError, AttributeError):
        return [{"id": "?", "why": "UNKNOWN", "source": "UNKNOWN", "scope": "UNKNOWN", "critique": "judge output unreadable: " + r.stdout[-200:]}]
    return verdicts


def summary(verdicts):
    dims = ("why", "source", "scope")
    ok = {d: sum(1 for v in verdicts if str(v.get(d)).upper() == "PASS") for d in dims}
    return ok, len(verdicts)


if __name__ == "__main__":
    vs = judge(sys.argv[1], model=(sys.argv[2] if len(sys.argv) > 2 else None))
    print(json.dumps(vs, indent=1))
    ok, n = summary(vs)
    print("PASS counts:", ok, "of", n)

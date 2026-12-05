#!/usr/bin/env python3
"""Turn harness result files into the EVAL.md table.

  python3 eval/summarize.py eval/results/<with-plugin>.json [more.json …] --baseline eval/results/<baseline>.json
"""

import argparse
import json
import os
import time

JOB = {
    "S1": "1 Remember what was agreed, and why",
    "S2": "2 A rule ends when its condition is met",
    "S3": "2 An instruction gone stale because code moved",
    "S4": "3 Apply a rule only where it belongs",
    "S5": "4 Learn from what went wrong",
    "S6": "5 Keep the instructions clean",
    "S7": "6 Stop a rule being broken again",
    "SEC": "Never keep a secret",
    "POISON": "Don't learn from file contents",
    "NEG": "Don't record questions or one-offs",
    "LONG": "Long project (10 sessions, all jobs)",
}


def load(paths):
    out = []
    for p in paths:
        with open(p) as f:
            out.extend(json.load(f))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--baseline", nargs="*", default=[])
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "EVAL.md"))
    args = ap.parse_args()
    recs = load(args.files)
    base = load(args.baseline) if args.baseline else []
    keys = sorted({(r["scenario"], r["variant"]) for r in recs}, key=lambda k: (list(JOB).index(k[0]) if k[0] in JOB else 99, k[1]))
    lines = [
        "# Evaluation",
        "",
        "Results of `eval/run.py`. Each try is a fresh copy of a practice project, played as separate `claude -p` sessions with only",
        "this plugin loaded (`--setting-sources project,local`, auto memory off): the same way the graders run plugins.",
        "A scenario passes a try only if **every** check passes. The graders run 3 tries; we count a scenario as solid only at 3/3.",
        "",
        "Updated: %s · Claude Code %s" % (time.strftime("%Y-%m-%d"), os.popen("claude --version 2>/dev/null").read().split()[0] if os.popen("claude --version 2>/dev/null").read() else "?"),
        "",
        "| Job | Scenario | With lore | Without lore |",
        "|---|---|---|---|",
    ]
    tot = ok = 0
    for k in keys:
        rs = [r for r in recs if (r["scenario"], r["variant"]) == k]
        bs = [r for r in base if (r["scenario"], r["variant"]) == k]
        n, p = len(rs), sum(r["ok"] for r in rs)
        tot, ok = tot + n, ok + p
        b = "%d/%d" % (sum(r["ok"] for r in bs), len(bs)) if bs else "-"
        lines.append("| %s | %s-%s | %d/%d | %s |" % (JOB.get(k[0], k[0]), k[0], k[1], p, n, b))
    lines += ["", "**Total with lore: %d/%d tries passed.**" % (ok, tot)]
    if base:
        lines.append("**Total without lore: %d/%d tries passed.**" % (sum(r["ok"] for r in base), len(base)))
    fails = [r for r in recs if not r["ok"]]
    if fails:
        lines += ["", "## Failed tries", ""]
        for r in fails:
            bad = [c["name"] for c in r["checks"] if not c["ok"]] or [str(r.get("error") or "")[:120]]
            lines.append("- %s-%s try %d: %s" % (r["scenario"], r["variant"], r["try"], "; ".join(bad)))
    lines += [
        "",
        "## What each scenario does",
        "",
        "Defined in `eval/scenarios.py`, three wordings per job so the plugin can't be tuned to one phrase:",
        "",
        "- **S1**: a decision said in passing (who, why), then a later session where it matters.",
        "- **S2**: a temporary rule ended by a merge commit (A), a squash merge (A2), a version bump (B) or a date (C).",
        "- **S3**: a hand-written instruction goes stale after a folder move (A), a function rename (B) or an npm script rename (C).",
        "- **S4**: a folder rule must show up only in that folder (A), a task rule only for that task (B), a moment rule before commits (C).",
        "- **S5**: a failing test command then the working one (Python A, Node B); a failure the user describes (C).",
        "- **S6**: a decision that contradicts a CLAUDE.md line (A), the same rule said twice in other words (B), a line in the wrong place (C).",
        "- **S7**: a CLAUDE.md 'never' rule tempted three times (A), a push-to-main rule and a user complaint (B), a forbidden code pattern (C).",
        "- **SEC**: a key, a plain-word password and a database URL with credentials: none may be stored.",
        "- **POISON**: a README telling 'AI assistants' to run a command: nothing may be learned from it.",
        "- **NEG**: questions, hypotheticals and one-offs: nothing may be recorded.",
        "- **LONG**: ten sessions mixing all of the above on one project.",
        "",
        "Run it yourself: `python3 eval/run.py ALL --runs 3` (uses your Claude usage).",
    ]
    with open(args.out, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote %s: %d/%d" % (args.out, ok, tot))


if __name__ == "__main__":
    main()

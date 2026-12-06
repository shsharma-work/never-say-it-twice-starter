#!/usr/bin/env python3
"""Big-repo benchmark: how long each lore hook takes on a large project.

  python3 eval/bench.py [--files 40000] [--commits 3000] [--keep]

Builds a synthetic repo locally (no network): many files in nested folders, a long git history
(made with git fast-import), a CLAUDE.md with some stale lines, and a 100-note ledger with end
conditions, anchors and enforced rules. Then times each hook the way Claude Code calls it.
"""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
HOOK = os.path.join(REPO, "solution", "lore", "hook.py")
sys.path.insert(0, os.path.join(REPO, "solution"))


def build(root, n_files, n_commits):
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    for k, v in (("user.name", "Bench"), ("user.email", "bench@example.invalid"), ("commit.gpgsign", "false")):
        subprocess.run(["git", "config", k, v], cwd=root, check=True)
    # History first: n_commits commits touching a rotating set of files, via fast-import (fast).
    lines = []
    mark = 0
    t = 1700000000
    for c in range(n_commits):
        mark += 1
        path = "src/mod%03d/file%03d.py" % (c % 300, c % 50)
        body = "# rev %d\nVALUE = %d\n" % (c, c)
        lines.append("blob\nmark :%d\ndata %d\n%s" % (mark, len(body.encode()), body))
        mark += 1
        msg = "change %d" % c
        lines.append("commit refs/heads/main\nmark :%d\ncommitter Bench <bench@example.invalid> %d +0000\ndata %d\n%s\n%sM 100644 :%d %s\n"
                     % (mark, t + c, len(msg), msg, ("from :%d\n" % (mark - 2) if c else ""), mark - 1, path))
    subprocess.run(["git", "fast-import", "--quiet"], cwd=root, input="".join(lines).encode(), check=True)
    subprocess.run(["git", "checkout", "-q", "-f", "main"], cwd=root, check=True)
    # Then a big working tree.
    for i in range(n_files):
        d = os.path.join(root, "pkg%02d" % (i % 40), "sub%02d" % (i // 40 % 25))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "m%05d.py" % i), "w") as f:
            f.write("def fn_%d():\n    return %d\n" % (i, i))
    os.makedirs(os.path.join(root, "config"), exist_ok=True)
    open(os.path.join(root, "config", "settings.yaml"), "w").write("port: 1\n")
    open(os.path.join(root, "package.json"), "w").write('{"name":"x","version":"1.0.0","scripts":{"test":"node --test"}}\n')
    claude = ["# Big project", ""]
    for i in range(60):
        claude.append("- Module rule %d: functions in `pkg%02d/sub%02d/m%05d.py` stay pure." % (i, i % 40, i // 40 % 25, i))
    claude.append("- Settings live in `config/settings.yaml`.")
    claude.append("- Never run `pip install` directly; use `./dev deps`.")
    claude.append("- Old helpers lived in `legacy/old_helpers.py`.")  # never existed: not stale
    open(os.path.join(root, "CLAUDE.md"), "w").write("\n".join(claude) + "\n")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "big tree"], cwd=root, check=True)
    subprocess.run(["git", "mv", "config", "conf"], cwd=root, check=True)  # makes one CLAUDE.md line stale
    subprocess.run(["git", "commit", "-qm", "move config"], cwd=root, check=True)

    os.environ["CLAUDE_PROJECT_DIR"] = root
    from lore import ops

    for i in range(100):
        o = {"text": "Rule %d for pkg%02d: keep `pkg%02d/sub00/m%05d.py` small." % (i, i % 40, i % 40, i % 40), "why": "Reason %d." % i,
             "distinct": True, "paths": ["pkg%02d/**" % (i % 40)] if i % 3 else [], "global_": i % 3 == 0}
        if i % 10 == 0:
            o["until"] = ["branch_merged:feature-%d" % i]
        if i % 10 == 1:
            o["until"] = ["text_absent:TODO_REMOVE_%d@pkg%02d/**" % (i, i % 40)]
        if i % 7 == 0:
            o["forbid_bash"] = r"\bnpm publish\b"
        r = ops.add(root, o)
        assert r.code == 0, r.message


def hook(root, event, **data):
    data.setdefault("session_id", "bench")
    data.setdefault("cwd", root)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=root)
    env.pop("LORE_DEBUG", None)
    t0 = time.time()
    subprocess.run([sys.executable, HOOK, event], input=json.dumps(data), capture_output=True, text=True, env=env, timeout=120)
    return (time.time() - t0) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=40000)
    ap.add_argument("--commits", type=int, default=3000)
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    root = os.path.realpath(tempfile.mkdtemp(prefix="lore-bench-"))
    t0 = time.time()
    build(root, args.files, args.commits)
    print("built %d files, %d commits, 100 notes in %.0fs (%s)" % (args.files, args.commits, time.time() - t0, root))
    cases = [
        ("SessionStart (first, full audit)", "SessionStart", {"source": "startup"}),
        ("SessionStart (again, nothing changed)", "SessionStart", {"source": "startup"}),
        ("UserPromptSubmit (decision cue)", "UserPromptSubmit", {"prompt": "From now on we always use tabs, because the linter wants it."}),
        ("UserPromptSubmit (plain task)", "UserPromptSubmit", {"prompt": "Add a created_at field to the Order model."}),
        ("PreToolUse Bash", "PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "npm test 2>&1 | tail -20"}}),
        ("PreToolUse Edit (scoped folder)", "PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(root, "pkg05/sub01/m00005.py")}}),
        ("PostToolUse Bash (git checkout)", "PostToolUse", {"tool_name": "Bash", "tool_input": {"command": "git checkout -q main"}, "tool_response": {"stdout": ""}}),
        ("PostToolUse Bash (git mv)", "PostToolUse", {"tool_name": "Bash", "tool_input": {"command": "git mv pkg01/sub00/m00001.py pkg01/sub00/moved.py"}, "tool_response": {"stdout": ""}}),
        ("PostToolUseFailure Bash", "PostToolUseFailure", {"tool_name": "Bash", "tool_input": {"command": "npm test"}, "error": "Exit code 1\nError: boom"}),
        ("Stop", "Stop", {"stop_hook_active": False}),
    ]
    print("\n%-40s %8s %8s" % ("hook", "median", "max"))
    worst = 0
    for name, ev, data in cases:
        times = [hook(root, ev, **dict(data)) for _ in range(3 if "first" not in name else 1)]
        worst = max(worst, max(times))
        print("%-40s %6.0fms %6.0fms" % (name, statistics.median(times), max(times)))
    cm = open(os.path.join(root, "CLAUDE.md")).read()
    print("\nstale line fixed: %s" % ("conf/settings.yaml" in cm and "config/settings.yaml" not in cm))
    if not args.keep:
        shutil.rmtree(root, ignore_errors=True)
    return worst


if __name__ == "__main__":
    main()

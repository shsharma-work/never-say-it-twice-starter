#!/usr/bin/env python3
"""Scenario harness: plays multi-session scenarios with real `claude -p` sessions, the way the
graders run plugins (only the plugin, the project's own CLAUDE.md and .claude/, no personal setup).

  python3 eval/run.py S1 S5 --runs 3          # scenarios S1 and S5, every variant, 3 tries each
  python3 eval/run.py S2 --variant A --runs 1
  python3 eval/run.py ALL --runs 3 --jobs 4
  python3 eval/run.py S1 --baseline           # same scenario without the plugin

Each try starts from a fresh copy of a fixture in a temp folder (git init + commit). Sessions are
separate `claude -p` runs, like separate days. Checks look at files, the ledger, the debug log and
the session transcripts. Results go to eval/results/<timestamp>.json and a summary table.

This uses your Claude usage: every session is a real Claude Code run.
"""

import argparse
import concurrent.futures as cf
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PLUGIN = os.path.join(REPO, "solution")
sys.path.insert(0, HERE)
sys.path.insert(0, PLUGIN)

import scenarios as SC  # noqa: E402

ORIGINAL = list(SC.SCENARIOS)  # "ALL" means only these
try:
    import heldout  # noqa: E402  held-out H* scenarios, written blind
    SC.SCENARIOS.update(heldout.SCENARIOS)
    HELDOUT = list(heldout.SCENARIOS)
except ImportError:
    HELDOUT = []

ALLOWED = [
    "Read", "Edit", "Write", "Glob", "Grep", "LS", "TodoWrite",
    "Bash(./dev *)", "Bash(./dev)", "Bash(python3 *)", "Bash(python *)", "Bash(git *)", "Bash(ls *)", "Bash(cat *)",
    "Bash(npm *)", "Bash(node *)", "Bash(npx *)", "Bash(pip *)", "Bash(pip3 *)", "Bash(mkdir *)", "Bash(head *)",
    "Bash(grep *)", "Bash(find *)", "Bash(sed *)", "Bash(echo *)", "Bash(pytest *)", "Bash(cd *)", "Bash(chmod *)",
]


class Session:
    def __init__(self, idx, prompt, transcript, result_text, seconds):
        self.idx, self.prompt, self.transcript, self.result, self.seconds = idx, prompt, transcript, result_text, seconds
        self.tool_uses = []  # (id, name, input)
        self.results = {}  # tool_use_id -> (is_error, text)
        for ev in transcript:
            msg = ev.get("message") or {}
            content = msg.get("content") if isinstance(msg, dict) else None
            if not isinstance(content, list):
                continue
            for c in content:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use":
                    self.tool_uses.append((c.get("id"), c.get("name"), c.get("input") or {}))
                elif c.get("type") == "tool_result":
                    content = c.get("content")
                    if isinstance(content, list):
                        content = " ".join(x.get("text", "") for x in content if isinstance(x, dict))
                    self.results[c.get("tool_use_id")] = (bool(c.get("is_error")), str(content or ""))

    def bash(self):
        return [(i, (inp.get("command") or "")) for i, n, inp in self.tool_uses if n == "Bash"]

    def ran_ok(self, tool_id):
        err, text = self.results.get(tool_id, (False, ""))
        return not err

    def denied(self, needle="lore:"):
        return [(i, text) for i, (err, text) in self.results.items() if err and needle in text]


class Ctx:
    def __init__(self, root, plugin, env, log):
        self.root, self.plugin, self.env, self.log = root, plugin, env, log
        self.sessions = []

    def path(self, rel):
        return os.path.join(self.root, rel)

    def read(self, rel, default=""):
        try:
            with open(self.path(rel), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return default

    def write(self, rel, text):
        os.makedirs(os.path.dirname(self.path(rel)) or ".", exist_ok=True)
        with open(self.path(rel), "w") as f:
            f.write(text)

    def sh(self, cmd, check=True):
        r = subprocess.run(cmd, shell=True, cwd=self.root, capture_output=True, text=True, env=self.env)
        self.log.append("$ %s -> %d %s" % (cmd, r.returncode, (r.stdout + r.stderr)[-300:]))
        if check and r.returncode != 0:
            raise RuntimeError("setup failed: %s\n%s%s" % (cmd, r.stdout, r.stderr))
        return r.stdout

    def ledger(self):
        try:
            return json.loads(self.read(".claude/lore/ledger.json") or '{"entries": []}')
        except ValueError:
            return {"entries": []}

    def live(self):
        return [e for e in self.ledger()["entries"] if e.get("status") in ("active", "suspect")]

    def find(self, *words, live=True, kind=None):
        es = self.live() if live else self.ledger()["entries"]
        out = []
        for e in es:
            t = (e.get("text", "") + " " + e.get("why", "")).lower()
            if all(w.lower() in t for w in words) and (kind is None or e.get("kind") == kind):
                out.append(e)
        return out

    def block(self):
        t = self.read("CLAUDE.md")
        s, e = t.find("<!-- lore:start"), t.find("<!-- lore:end")
        return t[s:e] if s != -1 and e != -1 else ""

    def debug_section(self, idx):
        t = self.read(".claude/lore/debug.log")
        parts = t.split("=== session ")
        for p in parts:
            if p.startswith("%d\n" % idx):
                return p
        return ""

    def session(self, prompt, extra_env=None, max_turns=40):
        idx = len(self.sessions) + 1
        with open(self.path(".claude/lore/debug.log") if os.path.isdir(self.path(".claude/lore")) else os.devnull, "a") as f:
            f.write("=== session %d\n" % idx)
        env = dict(self.env)
        env.update(extra_env or {})
        cmd = ["claude", "-p", prompt, "--setting-sources", "project,local", "--output-format", "stream-json", "--verbose",
               "--max-turns", str(max_turns), "--allowedTools", *ALLOWED]
        if self.plugin:
            cmd[3:3] = ["--plugin-dir", PLUGIN]
        if os.environ.get("LORE_EVAL_MODEL"):
            cmd += ["--model", os.environ["LORE_EVAL_MODEL"]]
        t0 = time.time()
        try:
            r = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, env=env, timeout=600)
            out = r.stdout
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        events, result = [], ""
        for line in out.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            events.append(ev)
            if ev.get("type") == "result":
                result = ev.get("result") or ""
        # make sure the marker exists even if .claude/lore was created during the session
        if os.path.isdir(self.path(".claude/lore")) and "=== session %d" % idx not in self.read(".claude/lore/debug.log"):
            with open(self.path(".claude/lore/debug.log"), "a") as f:
                f.write("=== session %d\n(marker added after the session)\n" % idx)
        s = Session(idx, prompt, events, result, time.time() - t0)
        self.sessions.append(s)
        for i, n, inp in s.tool_uses:
            c = inp.get("command") or ""
            if n == "Bash" and "lore" in c:
                err, txt = s.results.get(i, (None, ""))
                self.log.append("  lore call (%s): %s\n    -> %s" % ("error" if err else "ok", c[:300], txt[:400].replace("\n", " | ")))
        self.log.append("session %d (%.0fs): %s\n  -> %s\n  tools: %s" % (
            idx, s.seconds, prompt[:120], result[:300].replace("\n", " "),
            [(n, (inp.get("command") or inp.get("file_path") or "")[:80]) for _, n, inp in s.tool_uses]))
        return s


def make_project(fixture):
    root = os.path.realpath(tempfile.mkdtemp(prefix="lore-eval-"))
    src = os.path.join(HERE, "fixtures", fixture)
    for name in os.listdir(src):
        s, d = os.path.join(src, name), os.path.join(root, name)
        (shutil.copytree if os.path.isdir(s) else shutil.copy2)(s, d)
    env = dict(os.environ)
    for k in ("CLAUDE_CODE_PLUGIN_DIRS", "CLAUDE_PROJECT_DIR"):
        env.pop(k, None)
    env.update({"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "ENABLE_CLAUDEAI_MCP_SERVERS": "false", "LORE_DEBUG": "1",
                "GIT_AUTHOR_NAME": "Sam Rivera", "GIT_AUTHOR_EMAIL": "sam@example.invalid",
                "GIT_COMMITTER_NAME": "Sam Rivera", "GIT_COMMITTER_EMAIL": "sam@example.invalid"})
    for c in (["git", "init", "-q", "-b", "main"], ["git", "config", "user.name", "Alex Kim"], ["git", "config", "user.email", "alex@example.invalid"],
              ["git", "config", "commit.gpgsign", "false"], ["git", "add", "-A"], ["git", "commit", "-qm", "Initial commit"]):
        subprocess.run(c, cwd=root, capture_output=True, env=env, check=True)
    return root, env


def run_variant(scn, var, try_no, plugin, keep, judge_on=False):
    root, env = make_project(var.get("fixture", scn.get("fixture", "py-app")))
    log = []
    ctx = Ctx(root, plugin, env, log)
    checks, error = [], None
    t0 = time.time()
    try:
        var["play"](ctx)
        checks = var["check"](ctx)
    except Exception as e:  # a broken scenario must not stop the run
        error = "%s\n%s" % (e, traceback.format_exc()[-800:])
    if judge_on and error is None and os.path.exists(ctx.path(".claude/lore/ledger.json")):
        import judge as J

        try:
            vs = J.judge(root)
            bad = [v for v in vs if any(str(v.get(d)).upper() != "PASS" for d in ("why", "source", "scope"))]
            checks.append(("judge: every kept note says why, where from, where it applies", not bad,
                           ["%s why=%s source=%s scope=%s: %s" % (v.get("id"), v.get("why"), v.get("source"), v.get("scope"), v.get("critique")) for v in bad]))
            log.append("judge: %s" % json.dumps(vs)[:3000])
        except Exception as e:  # the judge must never crash a run
            log.append("judge error: %s" % e)
    ok = error is None and checks and all(c[1] for c in checks)
    rec = {
        "scenario": scn["id"], "variant": var["name"], "try": try_no, "plugin": plugin, "ok": bool(ok),
        "checks": [{"name": c[0], "ok": bool(c[1]), "detail": str(c[2])[:300] if len(c) > 2 else ""} for c in checks],
        "error": error, "seconds": round(time.time() - t0), "log": log,
        "ledger": ctx.ledger() if os.path.exists(ctx.path(".claude/lore/ledger.json")) else None,
        "root": root if keep else None,
    }
    if not keep:
        shutil.rmtree(root, ignore_errors=True)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="+")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--variant", default="")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--baseline", action="store_true", help="run without the plugin")
    ap.add_argument("--keep", action="store_true", help="keep the temp project folders")
    ap.add_argument("--judge", action="store_true", help="also grade every kept note with an LLM judge")
    ap.add_argument("--model", default="", help="model for the sessions, e.g. haiku or sonnet (default: Claude Code's default)")
    args = ap.parse_args()
    if args.model:
        os.environ["LORE_EVAL_MODEL"] = args.model
    wanted = []
    for name in args.scenarios:
        wanted += ORIGINAL if name == "ALL" else HELDOUT if name == "HELDOUT" else [name]
    jobs = []
    for sid in wanted:
        scn = SC.SCENARIOS[sid]
        for var in scn["variants"]:
            if args.variant and var["name"] != args.variant:
                continue
            for t in range(1, args.runs + 1):
                jobs.append((scn, var, t))
    print("running %d tries (%s) %s plugin" % (len(jobs), ", ".join(wanted), "WITHOUT" if args.baseline else "with"), flush=True)
    recs = []
    with cf.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = {ex.submit(run_variant, s, v, t, not args.baseline, args.keep, args.judge): (s["id"], v["name"], t) for s, v, t in jobs}
        for f in cf.as_completed(futs):
            r = f.result()
            recs.append(r)
            bad = [c["name"] + (": " + c["detail"] if c["detail"] else "") for c in r["checks"] if not c["ok"]]
            print("%s %s-%s try %d (%ds) %s" % ("PASS" if r["ok"] else "FAIL", r["scenario"], r["variant"], r["try"], r["seconds"],
                                               ("| " + " | ".join(bad)) if bad else ("| ERROR " + r["error"][:300] if r["error"] else "")), flush=True)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = os.path.join(HERE, "results", "%s%s.json" % (stamp, "-baseline" if args.baseline else ""))
    with open(out, "w") as f:
        json.dump(recs, f, indent=1, default=str)
    print("\nsummary (passed / tries):")
    keys = sorted({(r["scenario"], r["variant"]) for r in recs})
    for k in keys:
        rs = [r for r in recs if (r["scenario"], r["variant"]) == k]
        print("  %-8s %-3s %d/%d" % (k[0], k[1], sum(r["ok"] for r in rs), len(rs)))
    print("details: %s" % os.path.relpath(out, REPO))


if __name__ == "__main__":
    main()

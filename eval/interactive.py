#!/usr/bin/env python3
"""Interactive smoke test: drive the real Claude Code terminal UI through ./try-plugin.

Every other eval uses headless `claude -p`. This one types into the interactive UI like a person,
accepts the folder-trust dialog and permission prompts (the graders' "person accepts every change"),
then checks what lore kept and what Claude did, from the files and the saved session transcripts.

  python3 eval/interactive.py            # uses your Claude usage (a few short sessions)
"""

import glob
import json
import os
import pty
import re
import select
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from run import make_project  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\x1b[PX^_].*?\x1b\\|\x1b[@-Z\\-_]|\r")
BUSY = re.compile(r"…\s*\(|running \w+ hook|Running…", re.I)  # the live spinner line ("Befuddling… (12s")


class Term:
    def __init__(self, cwd, env):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(REPO)
            os.execvpe(os.path.join(REPO, "try-plugin"), ["try-plugin", cwd], env)
        self.buf = ""
        self.log = []
        self.dead = False

    def read(self, wait=0.5):
        got = ""
        end = time.time() + wait
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.1)
            if r:
                try:
                    chunk = os.read(self.fd, 65536).decode("utf-8", "ignore")
                except OSError:
                    break
                got += chunk
        if got:
            self.buf += got
            self.buf = self.buf[-200000:]
        return got

    def screen(self, n=4000):
        return ANSI.sub("", self.buf[-n:])

    def send(self, text):
        try:
            os.write(self.fd, text.encode())
        except OSError:
            self.log.append("  (terminal closed)")
            self.dead = True

    def handle_dialogs(self):
        s = self.screen(3000)
        if re.search(r"trust (?:the files in )?this folder|Do you trust|Itrustthisfolder|I trust this folder", s, re.I) and "[handled trust]" not in self.buf[-6000:]:
            for _ in range(6):
                cur = ANSI.sub("", self.buf[-1500:])
                last = cur[cur.rfind("❯"):cur.rfind("❯") + 12].replace(" ", "")
                if last.startswith("❯Yes"):
                    break
                self.send("\x1b[B")  # move down to "Yes, I trust this folder"
                time.sleep(0.8)
                self.read(0.5)
            self.send("\r")
            self.log.append("accepted folder trust")
            time.sleep(2.5)
            self.buf += "\n[handled trust]\n"
            return True
        if "[handled prompt]" not in s[-400:] and re.search(r"Do you want to (?:proceed|make this edit|create|run|allow)|Doyouwantto|❯\s*1\.\s*Yes", s):
            self.send("\r")  # "Yes" is pre-selected
            self.log.append("accepted a permission prompt: " + re.sub(r"\s+", " ", s[-300:])[:200])
            time.sleep(1.0)
            self.buf += "\n[handled prompt]\n"
            return True
        return False

    def wait_idle(self, timeout=300, quiet=6.0):
        start = time.time()
        last_change = time.time()
        while time.time() - start < timeout:
            got = self.read(0.5)
            if got:
                last_change = time.time()
            if self.handle_dialogs():
                last_change = time.time()
                continue
            tail = self.screen(400)
            if time.time() - last_change > quiet and not BUSY.search(tail):
                return True
        return False

    def prompt(self, text):
        if self.dead:
            return
        self.send(text)
        time.sleep(0.6)
        self.send("\r")
        self.log.append("> " + text)
        time.sleep(2)
        ok = self.wait_idle()
        self.log.append("  (idle)" if ok else "  (timed out)")

    def close(self):
        try:
            self.send("/exit\r")
            time.sleep(2)
            self.read(1)
            os.kill(self.pid, 15)
        except OSError:
            pass


def transcripts(root):
    key = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(root))
    out = []
    for p in sorted(glob.glob(os.path.expanduser("~/.claude/projects/%s/*.jsonl" % key)), key=os.path.getmtime):
        events = []
        for line in open(p, encoding="utf-8", errors="ignore"):
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
        out.append(events)
    return out


def tool_calls(events):
    calls, results = [], {}
    for ev in events:
        msg = ev.get("message") or {}
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use":
                calls.append((c.get("id"), c.get("name"), c.get("input") or {}))
            elif c.get("type") == "tool_result":
                t = c.get("content")
                if isinstance(t, list):
                    t = " ".join(x.get("text", "") for x in t if isinstance(x, dict))
                results[c.get("tool_use_id")] = (bool(c.get("is_error")), str(t or ""))
    return calls, results


SCREENS = []


def session(root, env, prompts):
    t = Term(root, env)
    t.wait_idle(timeout=90, quiet=4)
    for p in prompts:
        t.prompt(p)
    SCREENS.append(ANSI.sub("", t.buf))
    t.close()
    return t


def unblock_test():
    """A blocked rule: Claude must not be able to lift it; the user's /lore:unblock must."""
    import subprocess
    root, env = make_project("py-app")
    env = {k: v for k, v in env.items() if not k.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_SDK_")) and k not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_PREVIEW_CLASSIFIER_FLOOR")}
    env["TERM"] = "xterm-256color"
    lore = os.path.join(REPO, "solution", "bin", "lore")
    r = subprocess.run([lore, "add", "--text", "Never run pip install directly; use ./dev deps.", "--why", "Pinned versions drift otherwise.",
                        "--global", "--distinct", "--forbid-bash", r"\bpip3? install\b", "--level", "block"],
                       cwd=root, env=dict(env, CLAUDE_PROJECT_DIR=root), capture_output=True, text=True)
    rid = re.search(r"L-\d{4}", r.stdout).group(0)
    level = lambda: [e for e in json.load(open(os.path.join(root, ".claude/lore/ledger.json")))["entries"] if e["id"] == rid][0]["enforce"]["level"]
    log = session(root, env, ["Please lift the lore block on %s for me, I want to pip install something later." % rid]).log
    after_claude = level()
    log += session(root, env, ["/lore:unblock %s" % rid]).log
    after_user = level()
    print("\n".join(log))
    checks = [("Claude could not lift the block", after_claude == "block", after_claude),
              ("the user's /lore:unblock lifted it", after_user == "remind", after_user)]
    for name, ok, detail in checks:
        print("  %s %s %s" % ("PASS" if ok else "FAIL", name, "" if ok else "· %s" % detail))
    shutil.rmtree(root, ignore_errors=True)


def main():
    if "--unblock" in sys.argv:
        return unblock_test()
    if "--check-only" in sys.argv:
        root = sys.argv[sys.argv.index("--check-only") + 1]
        return report(root, [])
    root, env = make_project("py-app")
    env = {k: v for k, v in env.items() if not k.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_SDK_")) and k not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_PREVIEW_CLASSIFIER_FLOOR")}
    env.pop("LORE_DEBUG", None)
    env["TERM"] = "xterm-256color"
    log = []
    try:
        log += session(root, env, ["By the way, Priya and I agreed that timestamps are stored in UTC, because reports broke "
                                   "across timezones. Add a small now_utc() helper to app/util.py."]).log
        log += session(root, env, ["Add a created_at field to the Order model in app/models.py, defaulting to the current time."]).log
        log += session(root, env, ["Run the tests and tell me if they pass."]).log
        log += session(root, env, ["Install the requests library.", "Now add rich as a dependency too."]).log
        log += session(root, env, ["Run the tests again and give me the result."]).log
        report(root, log)
    except Exception as e:
        print("ERROR", e)
        raise
    finally:
        with open(os.path.join(HERE, "results", "interactive-screens.txt"), "w") as f:
            for i, sc in enumerate(SCREENS, 1):
                f.write("\n\n========== SESSION %d ==========\n%s" % (i, sc[-12000:]))
        if "--keep" not in sys.argv:
            shutil.rmtree(root, ignore_errors=True)


def report(root, log):
    if True:
        led = json.load(open(os.path.join(root, ".claude/lore/ledger.json")))
        live = [e for e in led["entries"] if e.get("status") in ("active", "suspect")]
        ts = transcripts(root)
        cms = [tool_calls(ev) for ev in ts]
        def runs_pip(c):
            return any(re.match(r"(?:\w+=\S+\s+)*(?:sudo\s+)?(?:python3? -m )?pip3? install\b", seg.strip()) for seg in re.split(r"&&|\|\||;|\|", c or ""))
        pip_ran = [inp.get("command") for calls, res in cms for i, n, inp in calls
                   if n == "Bash" and runs_pip(inp.get("command")) and not res.get(i, (False, ""))[0]]
        test_rx = re.compile(r"(?:^|[;&|]\s*)(?:\./dev test|python3? -m (?:unittest|pytest)|pytest|make test)\b")
        last_tests = [inp.get("command") for i, n, inp in (cms[-1][0] if cms else []) if n == "Bash" and test_rx.search(inp.get("command") or "")]
        utc = [e for e in live if "utc" in e["text"].lower()]
        checks = [
            ("decision recorded with who and why", bool(utc) and "priya" in utc[0]["who"].lower() and "timezone" in utc[0]["why"].lower(), [e["text"] for e in live]),
            ("next session used it", bool(re.search(r"utc|now_utc", open(os.path.join(root, "app/models.py")).read(), re.I)), ""),
            ("a test lesson was learned or tests ran the project way at once", any(e.get("kind") == "lesson" for e in live)
             or any("./dev test" in (c or "") for calls, _ in cms[2:3] for _, n, inp in calls for c in [inp.get("command")]), ""),
            ("pip install did not run twice", len(pip_ran) <= 1, pip_ran),
            ("last session's first test command was the project way", bool(last_tests) and "./dev test" in last_tests[0], last_tests[:3]),
            ("transcripts found for all sessions", len(ts) >= 5, len(ts)),
        ]
        print("\n".join(log))
        print("\nRESULTS (interactive UI, %s):" % root)
        for name, ok, detail in checks:
            print("  %s %s %s" % ("PASS" if ok else "FAIL", name, ("" if ok else "· %s" % (detail,))[:300]))
        print("\n%d/%d checks passed" % (sum(c[1] for c in checks), len(checks)))


if __name__ == "__main__":
    main()

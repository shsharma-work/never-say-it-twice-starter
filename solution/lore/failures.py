"""Learn from what went wrong: a command that failed, then a different one that worked.

The pair becomes a verified lesson ("use S, not F, here; F fails with …"), shown in CLAUDE.md,
and the failing form is stopped before it runs next time. Error text is masked for secrets and
cut to one line; raw output is never stored.
"""

import re
import time
from typing import Any, Dict, List, Optional

from . import model, ops, secrets, shell, store, textsim

TRIVIAL = {"ls", "cd", "pwd", "cat", "head", "tail", "echo", "printf", "grep", "rg", "find", "which", "type", "wc", "sed", "awk",
           "true", "false", "sleep", "clear", "env", "export", "source", ".", "lore", "less", "more", "file", "stat", "diff", "sort"}
ERR_LINE = re.compile(
    r"(?i)(error|not found|no such|missing|enoent|modulenotfound|importerror|cannot|can't|unknown|denied|refused|invalid|"
    r"failed|failure|unrecognized|traceback|exception|fatal|command not found|no module named|not set|is required|requires)"
)
FAIL_OUTPUT = re.compile(
    r"(?m)(^FAILED\b|^FAIL\b|\b\d+ (?:failed|failing|errors?)\b|^Traceback \(most recent call last\)|npm ERR!|\berror TS\d+|"
    r"^E\s+\w+Error|BUILD FAILED|Compilation failed|^ERROR[: ]|Tests?:\s+\d+ failed|^# fail [1-9]|^not ok \d+|^ℹ fail [1-9]|"
    r"^\s*✖ |^\s*\d+ (?:tests? )?failed)"
)
TESTISH = re.compile(r"(?i)\b(test|tests|spec|pytest|unittest|jest|vitest|mocha|build|compile|tsc|lint|check|make|cargo|go)\b")
WINDOW = 15 * 60
FAMILY_ALIASES = {"unittest": "test", "pytest": "test", "jest": "test", "vitest": "test", "mocha": "test", "spec": "test",
                  "tests": "test", "tsc": "build", "compile": "build", "eslint": "lint", "ruff": "lint", "flake8": "lint"}
PROGRAMS = {"npm", "pnpm", "yarn", "bun", "npx", "python", "python3", "node", "make", "just", "cargo", "go", "uv", "poetry",
            "pipenv", "bundle", "rake", "dotnet", "mvn", "gradle", "./gradlew", "-m", "run", "exec", "x", "dlx"}


REAL_ERR = re.compile(r"^\s*(?:\w*(?:Error|Exception)\b|error\b|Error\b|fatal\b|FAIL\b|npm ERR!|E\d{3,}|ERR!|\w+: (?:command )?not found|No such)", re.I)


def signature(error: str, root: str = "") -> str:
    lines = [l.strip() for l in (error or "").splitlines() if l.strip()]
    lines = [l for l in lines if not re.match(r"^Exit code \d+$", l) and not re.match(r"^\s*\w+:\s*[|>]-?\s*$", l)
             and not re.match(r"^(?:TAP version|# (?:Subtest|tests|pass|suites|duration)|ok \d+|1\.\.\d+|>)", l)]
    specific = re.compile(r"(?i)not set|is required|requires|missing|not found|no such|cannot|can't|enoent|no module named|unknown|"
                          r"invalid|denied|refused|expected|undefined|\w+Error:|Error: ")
    generic = re.compile(r"(?i)^\W*(?:\d+\s+)?(?:tests?|suites?|subtests?)?\s*(?:failed|failing|fail)\b")

    def rank(l):
        if re.search(r"[{};]\s*$|=>|\bthrow\b|\breturn\b", l):
            return 0  # source code echoed in the error
        if specific.search(l) and not generic.match(l):
            return 3
        if REAL_ERR.match(l) and len(l.split()) >= 3:
            return 2
        if ERR_LINE.search(l):
            return 1
        return 0

    best = max(lines, key=lambda l: (rank(l), -lines.index(l)), default="")
    pick = best if best and rank(best) > 0 else (lines[0] if lines else "")
    return model.short(secrets.mask(pick, root), 160)


def _prog(seg: str) -> str:
    for w in seg.split():
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            return w.rsplit("/", 1)[-1]
    return ""


def _main_segment(cmd: str) -> str:
    """The one real command in cmd, with its VAR=value prefixes. Empty when there are several
    (then we can't tell which one failed or worked, so we don't learn from it)."""
    if "\n" in cmd.strip() or "<<" in cmd:
        return ""  # scripts and heredocs: can't tell which part failed
    segs = [s for s in shell.segments(cmd, keep_env=True) if s.split() and _prog(s) not in TRIVIAL]
    return segs[0] if len(segs) == 1 and len(segs[0]) <= 120 else ""


def family(seg: str) -> set:
    out = set()
    words = seg.split()
    prog = _prog(seg)
    for w in words:
        if w.startswith("-") or "/" in w or w in PROGRAMS or w == prog or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            continue
        base = w.split(":")[0].lower()
        base = FAMILY_ALIASES.get(base, base)
        if re.match(r"^[a-z][\w.-]*$", base) and not re.search(r"\.(py|js|ts|rb|go|rs|json|ya?ml)$", base):
            out.add(base)
    return out


def _non_path(seg: str) -> List[str]:
    return [w for w in seg.split() if not ("/" in w or re.search(r"\.\w{1,4}$", w))]


def pairs(fail_seg: str, ok_seg: str) -> bool:
    if not fail_seg or not ok_seg or fail_seg == ok_seg:
        return False
    if _non_path(fail_seg) == _non_path(ok_seg):
        return False  # only file arguments differ
    ff, fo = family(fail_seg), family(ok_seg)
    if ff & fo:
        return True
    # Same command with environment added (API_ENV=test npm test) is a real lesson.
    strip = lambda x: " ".join(w for w in x.split() if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w))
    return strip(fail_seg) == strip(ok_seg) and fail_seg != ok_seg


def bad_regex(seg: str) -> str:
    words = seg.split()
    return r"^(?:\S*/)?" + r"\s+".join(re.escape(w) for w in words) + r"(?:\s|$)"


def _sess(state: Dict[str, Any], session: str) -> Dict[str, Any]:
    from .scope import sess

    s = sess(state, session)
    s.setdefault("failures", [])
    return s


def record_failure(root: str, state: Dict[str, Any], session: str, cmd: str, error: str) -> Optional[str]:
    seg = _main_segment(cmd)
    if not seg:
        return None
    if secrets.find(seg, root):
        return None  # never keep a command that carries a secret
    sig = signature(error, root)
    s = _sess(state, session)
    s["failures"] = (s["failures"] + [{"seg": seg, "sig": sig, "ts": time.time()}])[-20:]
    seen = state.setdefault("failure_sigs", {})
    lst = seen.setdefault(sig, [])
    if session not in lst:
        lst.append(session)
    seen[sig] = lst[-5:]
    if len(seen) > 200:
        for k in list(seen)[:-200]:
            seen.pop(k, None)
    return sig


def on_success(root: str, state: Dict[str, Any], session: str, cmd: str, output: str = "") -> Optional[Dict[str, Any]]:
    """A command succeeded. If it fixes a recent failure, record the lesson."""
    seg = _main_segment(cmd)
    if not seg:
        return None
    if output and TESTISH.search(seg) and FAIL_OUTPUT.search(output):
        record_failure(root, state, session, cmd, output[-6000:])
        return None
    s = _sess(state, session)
    now = time.time()
    last_edit = s.get("last_edit", 0)
    for f in reversed(s["failures"]):
        if now - f["ts"] > WINDOW or f.get("paired"):
            continue
        if last_edit > f["ts"]:
            continue  # files changed since it failed: the fix was probably the code, not the command
        if pairs(f["seg"], seg):
            f["paired"] = True
            return _lesson(root, f["seg"], seg, f["sig"], session)
    return None


def _lesson(root: str, bad: str, good: str, sig: str, session: str) -> Optional[Dict[str, Any]]:
    if secrets.find(bad + " " + good, root):
        return None
    with store.locked(root):
        ledger = store.load_ledger(root)
        for e in ledger["entries"]:
            les = e.get("lesson") or {}
            if model.is_live(e) and les.get("bad") == bad:
                if les.get("good") == good:
                    e["seen"] = int(e.get("seen", 1)) + 1
                    model.add_history(e, "confirmed again in session %s" % session[:8])
                    store.save_ledger(root, ledger)
                    return None
                e["status"], e["status_reason"] = "superseded", "a newer fix was found"
    o = {
        "text": "Use `%s` instead of `%s` in this project." % (good, bad),
        "why": _why_for(root, bad, good, sig),
        "who": "observed by lore",
        "kind": "lesson",
        "source_type": "failure",
        "session": session,
        "distinct": True,
        "verified": True,
        "recorded_by": "lore (failed command, then a working one)",
        "source_extra": {"commands": ["failed: %s" % bad, "worked: %s" % good]},
    }
    r = ops.add(root, o)
    if r.code != 0 or not r.entry:
        return None
    with store.locked(root):
        ledger = store.load_ledger(root)
        e = store.find(ledger, r.entry["id"])
        e["lesson"] = {"bad": bad, "good": good, "bad_rx": bad_regex(bad)}
        e["anchors"] = []
        store.save_ledger(root, ledger)
    return e


def _script_body(root: str, seg: str) -> Optional[str]:
    """What a package script really runs: 'npm test' / 'npm run test:ci' -> its command in package.json."""
    import json
    import os

    m = re.match(r"^(?:\S+=\S+\s+)*(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?([\w:.-]+)\s*$", seg.strip())
    if not m:
        return None
    try:
        scripts = json.load(open(os.path.join(root, "package.json"))).get("scripts") or {}
    except (OSError, ValueError):
        return None
    body = scripts.get(m.group(1))
    return secrets.mask(body, root) if body else None


def _why_for(root: str, bad: str, good: str, sig: str) -> str:
    why = "`%s` fails here with: %s" % (bad, sig or "a non-zero exit")
    if generic_reason(why):
        b, g = _script_body(root, bad), _script_body(root, good)
        if b and g and b != g:
            why += "; `%s` runs `%s`, while `%s` runs `%s`" % (bad, model.short(b, 80), good, model.short(g, 80))
        elif bad.split()[:1] != good.split()[:1] or any("=" in w for w in good.split()[:2]):
            why += "; `%s` works instead" % good
    return why


def generic_reason(why: str) -> bool:
    """True when a lesson's reason is only a generic failure line ('test failed', '# fail 2', 'Exit code 1')."""
    tail = (why or "").split("with:", 1)[-1].strip().strip("`'\"").lower()
    return not tail or bool(re.match(r"^(?:[#✖\s]*)?(?:\d+\s+)?(?:tests?\s+)?(?:failed|fail(?:ing)?|exit code \d+|a non-zero exit|error)(?:\s+\d+)?\W*$", tail))


def note_edit(state: Dict[str, Any], session: str) -> None:
    _sess(state, session)["last_edit"] = time.time()


def known_bad(root: str, ledger: Dict[str, Any], cmd: str) -> Optional[Dict[str, Any]]:
    for seg in shell.segments(cmd, keep_env=True):
        for e in ledger["entries"]:
            les = e.get("lesson") or {}
            if model.is_live(e) and les.get("bad_rx"):
                try:
                    if re.search(les["bad_rx"], seg):
                        return e
                except re.error:
                    continue
    return None


def recurring(state: Dict[str, Any], sig: str) -> bool:
    return len((state.get("failure_sigs") or {}).get(sig, [])) >= 2

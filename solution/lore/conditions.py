"""End conditions ("until …") and how to check them. Safe kinds only: lore never runs
commands taken from a committed file.

  branch_merged:NAME        merged into HEAD (merge commit, fast-forward, rebase or squash)
  file_exists:PATH          PATH exists
  file_absent:PATH          PATH is gone
  date:YYYY-MM-DD           that day has come
  tag:GLOB                  a git tag matching GLOB exists (e.g. v2.*)
  version_gte:[FILE:]VER    the project version is at least VER
  text_present:REGEX@GLOB   some file matching GLOB contains REGEX (e.g. "## 2.0.0@CHANGELOG.md")
  text_absent:REGEX@GLOB    no file matching GLOB contains REGEX (e.g. a migration finished)
  manual:DESCRIPTION        only the user can say it's done ("the client approves the design")
"""

import datetime as _dt
import json
import os
import re
from typing import Any, Dict, Optional, Tuple

from . import model, paths, store

KINDS = ("branch_merged", "file_exists", "file_absent", "date", "tag", "version_gte", "text_present", "text_absent", "manual")


def parse(spec: str) -> Dict[str, Any]:
    if ":" not in spec:
        raise ValueError("expected KIND:ARG, e.g. branch_merged:billing-rewrite (kinds: %s)" % ", ".join(KINDS))
    kind, arg = spec.split(":", 1)
    kind = kind.strip().replace("-", "_")
    if kind not in KINDS:
        raise ValueError("unknown condition %r (kinds: %s)" % (kind, ", ".join(KINDS)))
    arg = arg.strip()
    if kind == "date":
        _dt.date.fromisoformat(arg)
    if kind in ("text_present", "text_absent") and "@" not in arg:
        raise ValueError("%s needs REGEX@GLOB, e.g. '## 2.0.0@CHANGELOG.md'" % kind)
    return {"kind": kind, "arg": arg}


def snapshot(root: str, cond: Dict[str, Any]) -> None:
    """Remember the repo state when the condition was recorded."""
    if cond["kind"] == "branch_merged":
        cond["rec"] = {
            "head": paths.git(["rev-parse", "HEAD"], cwd=root),
            "tip": _branch_tip(root, cond["arg"]),
        }


def _branch_tip(root: str, name: str) -> Optional[str]:
    for ref in ("refs/heads/" + name, "refs/remotes/origin/" + name):
        sha = paths.git(["rev-parse", "--verify", "-q", ref], cwd=root)
        if sha:
            return sha
    return None


def _is_ancestor(root: str, a: str, b: str) -> bool:
    import subprocess

    try:
        r = subprocess.run(["git", "merge-base", "--is-ancestor", a, b], cwd=root, capture_output=True, timeout=5)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _branch_merged(root: str, cond: Dict[str, Any]) -> Tuple[Optional[bool], str]:
    name = cond["arg"]
    rec = cond.get("rec") or {}
    rec_head = rec.get("head")
    tip = _branch_tip(root, name)
    head = paths.git(["rev-parse", "HEAD"], cwd=root)
    if not head:
        return False, ""
    rng = (rec_head + "..HEAD") if rec_head else "-n200"
    # 1. A commit since recording names the branch (merge commits, PR merges, squash titles).
    log = paths.git(["log", "--format=%h%x09%s", rng], cwd=root) or ""
    pat = re.compile(r"(?<![\w-])%s(?![\w-])" % re.escape(name), re.I)
    for line in log.splitlines():
        sha, _, subj = line.partition("\t")
        if pat.search(subj) and re.search(r"\b(merge|merged|squash|from)\b", subj, re.I):
            return True, "merged in commit %s (%s)" % (sha, model.short(subj, 60))
    if tip:
        # 2. Fast-forward or merge: the branch tip is in HEAD, and it has work beyond what we saw.
        if _is_ancestor(root, tip, head) and tip != rec_head and not (rec_head and _is_ancestor(root, tip, rec_head)):
            return True, "branch tip %s is in HEAD" % tip[:7]
        # 3. Squash or rebase: every commit on the branch already has an equivalent in HEAD.
        cherry = paths.git(["cherry", "HEAD", tip], cwd=root)
        if cherry is not None:
            lines = [l for l in cherry.splitlines() if l.strip()]
            if lines and all(l.startswith("-") for l in lines) and not (rec_head and _is_ancestor(root, tip, rec_head)):
                return True, "all %d commits of %s are in HEAD (squash or rebase)" % (len(lines), name)
        return False, ""
    if rec.get("tip"):
        return None, "branch %s no longer exists; it was probably merged and deleted" % name
    return False, ""


def _version(root: str, file_hint: str) -> Optional[str]:
    cands = [file_hint] if file_hint else ["package.json", "pyproject.toml", "setup.cfg", "Cargo.toml", "VERSION"]
    for f in cands:
        p = os.path.join(root, f)
        if not os.path.isfile(p):
            continue
        t = store.read_text(p)
        if f.endswith(".json"):
            try:
                v = json.loads(t).get("version")
                if v:
                    return str(v)
            except ValueError:
                continue
        m = re.search(r'^\s*version\s*[=:]\s*["\']?([0-9][\w.+-]*)', t, re.M) or re.search(r"^\s*([0-9]+\.[0-9][\w.+-]*)\s*$", t, re.M)
        if m:
            return m.group(1)
    for f in paths.walk_files(root, limit=3000):
        if f.endswith("__init__.py") or f.endswith("version.py"):
            m = re.search(r"__version__\s*=\s*[\"']([^\"']+)", store.read_text(os.path.join(root, f)))
            if m:
                return m.group(1)
    return None


def _vtuple(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4]) or (0,)


def _text_search(root: str, arg: str) -> Optional[str]:
    rx, _, glob = arg.rpartition("@")
    try:
        pat = re.compile(rx, re.M)
    except re.error:
        pat = re.compile(re.escape(rx), re.M)
    for f in paths.walk_files(root, limit=20000):
        if paths.glob_match(f, glob) and pat.search(store.read_text(os.path.join(root, f))):
            return f
    return None


def evaluate(root: str, cond: Dict[str, Any]) -> Tuple[Optional[bool], str]:
    """(True, evidence) met · (False, '') not yet · (None, reason) can't tell: ask the user."""
    k, a = cond.get("kind"), cond.get("arg", "")
    try:
        if k == "branch_merged":
            return _branch_merged(root, cond)
        if k == "file_exists":
            return (True, "%s now exists" % a) if os.path.exists(os.path.join(root, a)) else (False, "")
        if k == "file_absent":
            return (True, "%s is gone" % a) if not os.path.exists(os.path.join(root, a)) else (False, "")
        if k == "date":
            return (True, "date %s reached" % a) if model.today() >= _dt.date.fromisoformat(a) else (False, "")
        if k == "tag":
            t = paths.git(["tag", "-l", a], cwd=root)
            return (True, "tag %s exists" % t.splitlines()[0]) if t else (False, "")
        if k == "version_gte":
            f, _, ver = a.rpartition(":")
            cur = _version(root, f)
            if cur and _vtuple(cur) >= _vtuple(ver):
                return True, "version is %s (≥ %s)" % (cur, ver)
            return False, ""
        if k == "text_present":
            f = _text_search(root, a)
            return (True, "%s now contains %s" % (f, a.rpartition("@")[0])) if f else (False, "")
        if k == "text_absent":
            f = _text_search(root, a)
            return (True, "no file matching %s contains %s any more" % (a.rpartition("@")[2], a.rpartition("@")[0])) if not f else (False, "")
    except (ValueError, OSError) as e:
        return None, "could not check: %s" % e
    return False, ""

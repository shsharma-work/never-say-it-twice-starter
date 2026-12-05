"""Where things live in the user's project, plus small git and glob helpers."""

import os
import re
import subprocess
from functools import lru_cache
from typing import List, Optional


def project_root(start: Optional[str] = None) -> str:
    """The project folder: CLAUDE_PROJECT_DIR, else the git top level, else the start folder."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isdir(env):
        return os.path.abspath(env)
    start = os.path.abspath(start or os.getcwd())
    top = git(["rev-parse", "--show-toplevel"], cwd=start)
    if top:
        return top
    return start


def lore_dir(root: str) -> str:
    return os.path.join(root, ".claude", "lore")


def ledger_path(root: str) -> str:
    return os.path.join(lore_dir(root), "ledger.json")


def state_path(root: str) -> str:
    return os.path.join(lore_dir(root), "state.json")


def lore_md_path(root: str) -> str:
    return os.path.join(lore_dir(root), "LORE.md")


def rules_dir(root: str) -> str:
    return os.path.join(root, ".claude", "rules", "lore")


def claude_md_path(root: str) -> str:
    return os.path.join(root, "CLAUDE.md")


def rel(root: str, path: str) -> str:
    """Path relative to the project root, with forward slashes."""
    try:
        r = os.path.relpath(os.path.abspath(path), root)
    except ValueError:
        return path
    return r.replace(os.sep, "/")


def git(args: List[str], cwd: str, timeout: float = 5.0) -> Optional[str]:
    """Run a read-only git command. Returns stdout stripped, or None on any failure."""
    try:
        out = subprocess.run(
            ["git"] + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip()


def git_user(root: str) -> str:
    name = git(["config", "user.name"], cwd=root)
    return name or "the user"


@lru_cache(maxsize=512)
def _glob_regex(pattern: str) -> "re.Pattern[str]":
    pat = pattern.strip().strip('"').strip("'")
    anchored = pat.startswith("/")
    pat = pat.lstrip("/")
    if pat.endswith("/"):
        pat += "**"
    # Expand one level of braces: {ts,tsx}
    out = ""
    i = 0
    while i < len(pat):
        c = pat[i]
        if pat.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        elif c == "{":
            j = pat.find("}", i)
            if j == -1:
                out += re.escape(c)
                i += 1
            else:
                opts = pat[i + 1 : j].split(",")
                out += "(?:" + "|".join(re.escape(o) for o in opts) + ")"
                i = j + 1
        else:
            out += re.escape(c)
            i += 1
    # A pattern with no slash (like *.md) matches at any depth, as Claude Code does.
    if not anchored and "/" not in pattern.strip().strip("/"):
        out = "(?:.*/)?" + out
    return re.compile("^" + out + "$")


def glob_match(path: str, pattern: str) -> bool:
    """Match a project-relative path against a Claude Code style glob."""
    path = path.replace(os.sep, "/")
    if path.startswith("./"):
        path = path[2:]
    try:
        if _glob_regex(pattern).match(path):
            return True
        # A folder pattern like "legacy/**" also matches the folder itself.
        p = pattern.strip().rstrip("*").rstrip("/")
        return bool(p) and path.rstrip("/") == p.lstrip("/")
    except re.error:
        return False


def any_glob_match(path: str, patterns: List[str]) -> bool:
    return any(glob_match(path, p) for p in patterns)


SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target", ".tox"}


def walk_files(root: str, limit: int = 20000):
    """Yield project-relative file paths, skipping heavy or generated folders."""
    n = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".") or d == ".claude"]
        for f in filenames:
            n += 1
            if n > limit:
                return
            yield rel(root, os.path.join(dirpath, f))

"""Anchors: the files, symbols and scripts a note mentions, so lore can tell when it goes stale.

Kinds:
  path    a file or folder (`config/settings.yaml`, `legacy/`)
  symbol  a definition inside a file (`app/util.py#format_date`)
  script  a package.json / Makefile / justfile target (`package.json#test:unit`, `Makefile#test`)
  glob    a `paths:` glob that should match at least one file
"""

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import paths, store

BACKTICK = re.compile(r"`([^`\n]+)`")
PATHLIKE = re.compile(r"(?<![\w@/.-])((?:\.{0,2}/)?[\w.-]+(?:/[\w.-]+)*/?)(?![\w/-])")
SCRIPT_CMD = re.compile(r"\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?([\w:.-]+)|\bmake\s+([\w.-]+)|\bjust\s+([\w.-]+)")
DEF_WORDS = r"(?:def|class|function|const|let|var|fn|func|type|interface|struct|enum|async\s+def|async\s+function|export\s+(?:default\s+)?(?:function|const|class))"
NPM_BUILTINS = {"install", "i", "ci", "add", "remove", "test", "start", "publish", "init", "exec", "dlx", "update", "audit", "link", "pack", "version", "x"}


def _is_path_candidate(root: str, tok: str) -> Optional[str]:
    tok = tok.strip().strip("`'\"").rstrip(".,;:)")
    if not tok or " " in tok or tok.startswith(("http://", "https://", "-")):
        return None
    t = tok[2:] if tok.startswith("./") else tok
    if "/" not in t and "." not in t:
        return None
    if os.path.exists(os.path.join(root, t)):
        return t
    return None


def extract(root: str, text: str) -> List[Dict[str, str]]:
    """Anchors mentioned in a note's text that exist right now."""
    out: List[Dict[str, str]] = []
    seen = set()

    def add(kind: str, value: str) -> None:
        if (kind, value) not in seen:
            seen.add((kind, value))
            out.append({"kind": kind, "value": value})

    for b in BACKTICK.findall(text or ""):
        b = b.strip()
        if "#" in b and "/" in b:
            f, sym = b.split("#", 1)
            if os.path.isfile(os.path.join(root, f)) and symbol_defined(root, f, sym):
                add("symbol", b)
                continue
        p = _is_path_candidate(root, b)
        if p:
            add("path", p)
    for m in PATHLIKE.findall(text or ""):
        p = _is_path_candidate(root, m)
        if p:
            add("path", p)
    for m in SCRIPT_CMD.finditer(text or ""):
        npm, mk, jt = (g.rstrip(".:") if g else g for g in m.groups())
        if npm and npm not in NPM_BUILTINS and script_exists(root, "package.json", npm):
            add("script", "package.json#" + npm)
        if npm == "test" and script_exists(root, "package.json", "test"):
            add("script", "package.json#test")
        if mk and script_exists(root, "Makefile", mk):
            add("script", "Makefile#" + mk)
        if jt and script_exists(root, "justfile", jt):
            add("script", "justfile#" + jt)
    return out


def symbol_defined(root: str, rel_file: str, sym: str) -> bool:
    text = store.read_text(os.path.join(root, rel_file))
    return bool(re.search(r"\b%s\s+%s\b" % (DEF_WORDS, re.escape(sym)), text)) or bool(
        re.search(r"^\s*%s\s*[:=]" % re.escape(sym), text, re.M)
    )


def script_exists(root: str, manifest: str, name: str) -> bool:
    p = os.path.join(root, manifest)
    if not os.path.exists(p):
        return False
    if manifest == "package.json":
        try:
            data = json.loads(store.read_text(p) or "{}")
        except ValueError:
            return False
        return name in (data.get("scripts") or {})
    text = store.read_text(p)
    return bool(re.search(r"^%s\s*:" % re.escape(name), text, re.M))


def check(root: str, a: Dict[str, str]) -> bool:
    k, v = a.get("kind"), a.get("value", "")
    if k == "path":
        return os.path.exists(os.path.join(root, v))
    if k == "symbol":
        f, _, sym = v.partition("#")
        return os.path.isfile(os.path.join(root, f)) and symbol_defined(root, f, sym)
    if k == "script":
        f, _, name = v.partition("#")
        return script_exists(root, f, name)
    if k == "glob":
        return any(paths.glob_match(f, v) for f in paths.walk_files(root, limit=20000))
    return True


def find_rename(root: str, old_path: str) -> Optional[Tuple[str, str]]:
    """Where a path went, per git. Returns (new_path, commit) or None."""
    old_path = old_path.rstrip("/")
    st = paths.git(["status", "--porcelain"], cwd=root) or ""
    for line in st.splitlines():
        if line[:2].strip().startswith("R") and " -> " in line:
            a, b = line[3:].split(" -> ", 1)
            a, b = a.strip().strip('"'), b.strip().strip('"')
            if a == old_path:
                return b, "working tree"
            if a.startswith(old_path + "/"):
                return old_path_dir_target(a, b, old_path), "working tree"
    log = paths.git(["log", "-M", "--diff-filter=R", "--name-status", "--format=@%h", "-n", "200"], cwd=root) or ""
    commit = ""
    for line in log.splitlines():
        if line.startswith("@"):
            commit = line[1:]
            continue
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("R"):
            a, b = parts[1], parts[2]
            if a == old_path:
                return b, commit
            if a.startswith(old_path + "/"):
                return old_path_dir_target(a, b, old_path), commit
    return None


def old_path_dir_target(a: str, b: str, old_dir: str) -> str:
    """A file in a moved folder: infer the folder's new name."""
    suffix = a[len(old_dir) :]
    if b.endswith(suffix):
        return b[: len(b) - len(suffix)]
    return os.path.dirname(b)


def find_symbol(root: str, sym: str, limit: int = 4000) -> Optional[str]:
    """Which file defines this symbol now."""
    pat = re.compile(r"\b%s\s+%s\b" % (DEF_WORDS, re.escape(sym)))
    for f in paths.walk_files(root, limit=limit):
        if not f.endswith((".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rb", ".java", ".kt", ".cs", ".php", ".swift", ".mjs", ".cjs")):
            continue
        if pat.search(store.read_text(os.path.join(root, f))):
            return f
    return None


def find_symbol_rename(root: str, rel_file: str, sym: str) -> Optional[str]:
    """If git shows the symbol's definition line replaced by another name, return the new name."""
    diff = paths.git(["log", "-p", "-n", "20", "--format=", "--", rel_file], cwd=root) or ""
    removed = re.compile(r"^-\s*%s\s+%s\b" % (DEF_WORDS, re.escape(sym)), re.M)
    if not removed.search(diff):
        return None
    for m in re.finditer(r"^\+\s*%s\s+([A-Za-z_][\w]*)" % DEF_WORDS, diff, re.M):
        name = m.group(1)
        if name != sym and symbol_defined(root, rel_file, name):
            return name
    return None


def repair(root: str, a: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """For a broken anchor, a fix {old, new, evidence} or None if nothing was found."""
    k, v = a.get("kind"), a.get("value", "")
    if k == "path":
        r = find_rename(root, v)
        if r:
            return {"old": v, "new": r[0] + ("/" if v.endswith("/") and not r[0].endswith("/") else ""), "evidence": "git rename %s" % r[1]}
        return None
    if k == "symbol":
        f, _, sym = v.partition("#")
        if not os.path.isfile(os.path.join(root, f)):
            r = find_rename(root, f)
            if r and symbol_defined(root, r[0], sym):
                return {"old": f, "new": r[0], "evidence": "git rename %s" % r[1]}
        else:
            nn = find_symbol_rename(root, f, sym)
            if nn:
                return {"old": sym, "new": nn, "evidence": "renamed in %s" % f}
        moved = find_symbol(root, sym)
        if moved and moved != f:
            return {"old": f, "new": moved, "evidence": "definition now in %s" % moved}
        return None
    if k == "script":
        f, _, name = v.partition("#")
        if f == "package.json":
            return _script_rename(root, name)
        return None
    return None


def _scripts_at(root: str, rev: str) -> Optional[Dict[str, str]]:
    if rev == "WORKTREE":
        text = store.read_text(os.path.join(root, "package.json"))
    else:
        text = paths.git(["show", "%s:package.json" % rev], cwd=root)
    if not text:
        return None
    try:
        return dict(json.loads(text).get("scripts") or {})
    except (ValueError, AttributeError):
        return None


def _script_rename(root: str, name: str) -> Optional[Dict[str, Any]]:
    """Find the commit where script `name` disappeared and what took its place."""
    revs = ["WORKTREE"] + (paths.git(["log", "--format=%h", "-n", "15", "--", "package.json"], cwd=root) or "").split()
    pairs = [("HEAD", "WORKTREE")] + [(r + "^", r) for r in revs[1:]]
    for before_rev, after_rev in pairs:
        before, after = _scripts_at(root, before_rev), _scripts_at(root, after_rev)
        if before is None or after is None or name not in before or name in after:
            continue
        added = [k for k in after if k not in before]
        same_cmd = [k for k in added if after[k] == before[name]]
        pick = same_cmd[0] if same_cmd else (added[0] if len(added) == 1 else None)
        if pick and script_exists(root, "package.json", pick):
            return {"old": name, "new": pick, "evidence": "script renamed in package.json (%s)" % after_rev.replace("WORKTREE", "uncommitted")}
    return None

"""Read the instruction lines people wrote by hand (CLAUDE.md, AGENTS.md, .claude/rules).

lore compares new notes against these lines so it can replace an outdated line
instead of adding a contradicting one, and checks them for stale references.
"""

import os
import re
from typing import Dict, List, Optional

from . import paths, store

BLOCK_START = "<!-- lore:start"
BLOCK_END = "<!-- lore:end -->"
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def instruction_files(root: str) -> List[str]:
    """Project-relative instruction files, root ones first."""
    found: List[str] = []
    for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"):
        if os.path.isfile(os.path.join(root, name)):
            found.append(name)
    for f in paths.walk_files(root, limit=8000):
        base = os.path.basename(f)
        if f in found:
            continue
        if base in ("CLAUDE.md", "AGENTS.md") and "/" in f and not f.startswith(".claude/"):
            found.append(f)
        elif f.startswith(".claude/rules/") and f.endswith(".md") and not f.startswith(".claude/rules/lore/"):
            found.append(f)
    return found


def _frontmatter_paths(lines: List[str]) -> (List[str], int):
    """paths: from a rules file's frontmatter, and the index where the body starts."""
    if not lines or lines[0].strip() != "---":
        return [], 0
    out: List[str] = []
    in_paths = False
    for i in range(1, len(lines)):
        s = lines[i].strip()
        if s == "---":
            return out, i + 1
        if s.startswith("paths:"):
            rest = s[len("paths:") :].strip()
            if rest:
                out.extend(p.strip().strip('"').strip("'") for p in rest.strip("[]").split(",") if p.strip())
            in_paths = True
        elif in_paths and s.startswith("-"):
            out.append(s[1:].strip().strip('"').strip("'"))
        elif s and not s.startswith("-"):
            in_paths = False
    return [], 0


def lines_of(root: str, rel_file: str) -> List[Dict]:
    """Instruction lines from one file: {file, line, text, raw, paths}."""
    raw_text = store.read_text(os.path.join(root, rel_file))
    lines = raw_text.splitlines()
    scope_paths, start = _frontmatter_paths(lines) if rel_file.startswith(".claude/rules/") else ([], 0)
    if not scope_paths and "/" in rel_file and os.path.basename(rel_file) in ("CLAUDE.md", "AGENTS.md") and not rel_file.startswith(".claude/"):
        scope_paths = [os.path.dirname(rel_file) + "/**"]
    out = []
    in_fence = in_block = in_comment = False
    for i in range(start, len(lines)):
        raw = lines[i]
        s = raw.strip()
        if s.startswith(BLOCK_START):
            in_block = True
            continue
        if s.startswith(BLOCK_END):
            in_block = False
            continue
        if in_block:
            continue
        if s.startswith("```") or s.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if s.startswith("<!--"):
            in_comment = "-->" not in s
            continue
        if in_comment:
            in_comment = "-->" not in s
            continue
        if not s or s.startswith("#") or s.startswith("|") or s.startswith("<") or s.startswith(">"):
            continue
        text = BULLET.sub("", s)
        if len(text.split()) < 3:
            continue
        out.append({"file": rel_file, "line": i + 1, "text": text, "raw": raw, "paths": scope_paths})
    return out


def all_lines(root: str) -> List[Dict]:
    out: List[Dict] = []
    for f in instruction_files(root):
        out.extend(lines_of(root, f))
    return out


def parse_ref(ref: str) -> (str, int):
    """'CLAUDE.md:14' -> ('CLAUDE.md', 14)."""
    if ":" not in ref:
        raise ValueError("expected FILE:LINE, got %r" % ref)
    f, n = ref.rsplit(":", 1)
    return f.strip(), int(n)


def replace_line(root: str, rel_file: str, lineno: int, new_raw: Optional[str], expect: Optional[str] = None) -> str:
    """Replace (or with new_raw=None, delete) one line. Returns the old line. Raises ValueError."""
    p = os.path.join(root, rel_file)
    text = store.read_text(p, default=None)  # type: ignore[arg-type]
    if text is None:
        raise ValueError("%s not found" % rel_file)
    lines = text.splitlines(True)
    if lineno < 1 or lineno > len(lines):
        raise ValueError("%s has no line %d" % (rel_file, lineno))
    old = lines[lineno - 1]
    if expect and _squash(expect) not in _squash(old):
        # The file moved on: try to find the expected text elsewhere.
        hits = [i for i, l in enumerate(lines) if _squash(expect) in _squash(l)]
        if len(hits) != 1:
            raise ValueError("line %d of %s no longer says %r" % (lineno, rel_file, expect))
        lineno = hits[0] + 1
        old = lines[lineno - 1]
    if new_raw is None:
        del lines[lineno - 1]
    else:
        nl = "\n" if old.endswith("\n") else ""
        lines[lineno - 1] = new_raw.rstrip("\n") + nl
    store.write_text(p, "".join(lines))
    return old.rstrip("\n")


def find_line(root: str, rel_file: str, needle: str) -> Optional[int]:
    lines = store.read_text(os.path.join(root, rel_file)).splitlines()
    for i, l in enumerate(lines):
        if _squash(needle) and _squash(needle) == _squash(l):
            return i + 1
    return None


def bullet_prefix(raw: str) -> str:
    m = BULLET.match(raw)
    return m.group(0) if m else ""


def _squash(s: str) -> str:
    return " ".join((s or "").split()).strip()

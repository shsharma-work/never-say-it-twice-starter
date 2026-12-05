"""Bring a note up where and when it belongs, and nowhere else.

- Folder notes live in .claude/rules/lore/*.md (`paths:`), which Claude Code loads on Read/Write/Edit.
  Measured gaps: nothing loads when Claude reads through a compound shell command, and on Write the
  rule arrives after the file is already written. The scope gate closes both, and never repeats a
  rule Claude Code already loaded (InstructionsLoaded tells us).
- Task notes come up when the user's prompt is about that task.
- Moment notes ("before every commit…") stop the matching action once per session with the checklist.
"""

import fnmatch
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import model, paths, render, shell, textsim


def sess(state: Dict[str, Any], session: str) -> Dict[str, Any]:
    ss = state.setdefault("sessions", {})
    s = ss.setdefault(session or "default", {})
    for k in ("loaded", "shown", "gated", "moments"):
        s.setdefault(k, [])
    return s


def path_notes(ledger: Dict[str, Any], relpath: str) -> List[Dict[str, Any]]:
    out = []
    for e in ledger["entries"]:
        if model.is_live(e) and model.placement_kind(e) == "paths" and paths.any_glob_match(relpath, model.scope_of(e)["paths"]):
            out.append(e)
    return out


def rules_file_for(e: Dict[str, Any]) -> str:
    return ".claude/rules/lore/%s.md" % render.slug_for(tuple(sorted(model.scope_of(e)["paths"])))


def _unseen(s: Dict[str, Any], notes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [e for e in notes if rules_file_for(e) not in s["loaded"] and e["id"] not in s["shown"]]


def touch(state: Dict[str, Any], ids: List[str]) -> None:
    """Remember that these notes mattered just now (folded into the ledger at session start)."""
    import time as _t

    rel = state.setdefault("relevant", {})
    for i in ids:
        rel[i] = int(_t.time())


def _fmt(notes: List[Dict[str, Any]]) -> str:
    return " ".join(render.line_for(e)[2:] for e in notes)


def gate_edit(root: str, ledger: Dict[str, Any], state: Dict[str, Any], session: str, relpath: str) -> Optional[str]:
    """Before the first change in a scoped folder: stop once and show its notes."""
    s = sess(state, session)
    notes = _unseen(s, path_notes(ledger, relpath))
    if not notes:
        return None
    for e in notes:
        s["shown"].append(e["id"])
    s["gated"].append(relpath)
    touch(state, [e["id"] for e in notes])
    return (
        "lore: %s has project notes that apply to this change (shown once): %s "
        "Make sure the change follows them, then retry the same edit." % (relpath, _fmt(notes))
    )


def bash_context(root: str, ledger: Dict[str, Any], state: Dict[str, Any], session: str, cmd: str) -> Optional[str]:
    s = sess(state, session)
    found: List[Dict[str, Any]] = []
    for t in set(shell.read_targets(cmd) + shell.write_targets(cmd)):
        rp = paths.rel(root, t) if os.path.isabs(t) else t.lstrip("./") if t.startswith("./") else t
        for e in _unseen(s, path_notes(ledger, rp)):
            if e not in found:
                found.append(e)
    if not found:
        return None
    for e in found:
        s["shown"].append(e["id"])
    touch(state, [e["id"] for e in found])
    return "lore: project notes for the files this command touches: %s" % _fmt(found)


def mark_loaded(state: Dict[str, Any], session: str, root: str, file_path: str) -> None:
    s = sess(state, session)
    rp = paths.rel(root, file_path)
    if rp not in s["loaded"]:
        s["loaded"].append(rp)


# ---------------------------------------------------------------- tasks

def task_notes(ledger: Dict[str, Any], state: Dict[str, Any], session: str, prompt: str) -> List[Dict[str, Any]]:
    s = sess(state, session)
    words = {textsim.stem(w.lower()) for w in re.findall(r"[A-Za-z][\w-]+", prompt or "")}
    out = []
    for e in ledger["entries"]:
        if not model.is_live(e) or e["id"] in s["shown"]:
            continue
        tasks = model.scope_of(e)["tasks"]
        if not tasks:
            continue
        for t in tasks:
            tw = {textsim.stem(x) for x in re.findall(r"[a-z][\w-]+", t.lower())}
            if tw and tw <= words:
                out.append(e)
                s["shown"].append(e["id"])
                break
    touch(state, [e["id"] for e in out])
    return out


# ---------------------------------------------------------------- moments

MOMENT = re.compile(r"^\s*(\w+)\s*(?:\((.*)\))?\s*$")


def _moment_matches(spec: str, tool: str, ti: Dict[str, Any], root: str) -> bool:
    m = MOMENT.match(spec or "")
    if not m or m.group(1) != tool:
        return False
    pat = (m.group(2) or "*").strip()
    if tool == "Bash":
        return any(fnmatch.fnmatchcase(seg, pat) for seg in shell.segments(ti.get("command") or ""))
    p = ti.get("file_path") or ""
    return paths.glob_match(paths.rel(root, p) if os.path.isabs(p) else p, pat)


def moment_gate(root: str, ledger: Dict[str, Any], state: Dict[str, Any], session: str, tool: str, ti: Dict[str, Any]) -> Optional[str]:
    s = sess(state, session)
    due = []
    for e in ledger["entries"]:
        if not model.is_live(e) or e["id"] in s["moments"]:
            continue
        if any(_moment_matches(spec, tool, ti, root) for spec in model.scope_of(e)["on"]):
            due.append(e)
    if not due:
        return None
    for e in due:
        s["moments"].append(e["id"])
    touch(state, [e["id"] for e in due])
    return "lore: before this step, the project asks for: %s Do that first, then retry (lore won't stop this again this session)." % _fmt(due)

"""Load and save the ledger (committed) and the session state (ignored), safely.

Hooks can run in parallel, so every read-modify-write happens under an exclusive
file lock, and every write goes to a temp file that is renamed into place.
"""

import contextlib
import json
import os
import tempfile
from typing import Any, Dict, Iterator

from . import paths

try:
    import fcntl  # macOS and Linux
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore

LEDGER_VERSION = 1


def ensure_dirs(root: str) -> None:
    os.makedirs(paths.lore_dir(root), exist_ok=True)
    gi = os.path.join(paths.lore_dir(root), ".gitignore")
    if not os.path.exists(gi):
        write_text(gi, "# Written by lore: session state and debug log stay on this machine.\nstate.json\ndebug.log\n.lock\n")


def write_text(path: str, text: str) -> None:
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".lore-", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def read_text(path: str, default: str = "") -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return default


@contextlib.contextmanager
def locked(root: str) -> Iterator[None]:
    ensure_dirs(root)
    lock = os.path.join(paths.lore_dir(root), ".lock")
    with open(lock, "a") as fh:
        if fcntl:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


class LedgerError(Exception):
    pass


def empty_ledger() -> Dict[str, Any]:
    return {"version": LEDGER_VERSION, "next_id": 1, "entries": []}


def load_ledger(root: str, strict: bool = False) -> Dict[str, Any]:
    p = paths.ledger_path(root)
    if not os.path.exists(p):
        return empty_ledger()
    raw = read_text(p)
    if "<<<<<<<" in raw and ">>>>>>>" in raw:
        merged = resolve_conflict(raw)
        if merged is not None:
            return merged
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
            raise ValueError("missing entries list")
    except (ValueError, TypeError) as e:
        if strict:
            raise LedgerError("ledger.json is not valid: %s" % e)
        broken = empty_ledger()
        broken["_corrupt"] = True  # readable as empty, but never written back over the real file
        return broken
    data.setdefault("version", LEDGER_VERSION)
    data.setdefault("next_id", len(data["entries"]) + 1)
    return data


def _sides(raw: str):
    """Split a git-conflicted file into the 'ours' and 'theirs' versions."""
    ours, theirs, state = [], [], None
    for line in raw.splitlines(True):
        if line.startswith("<<<<<<<"):
            state = "ours"
        elif line.startswith("|||||||") and state == "ours":
            state = "base"
        elif line.startswith("=======") and state in ("ours", "base"):
            state = "theirs"
        elif line.startswith(">>>>>>>") and state == "theirs":
            state = None
        elif state == "ours":
            ours.append(line)
        elif state == "theirs":
            theirs.append(line)
        elif state is None:
            ours.append(line)
            theirs.append(line)
    return "".join(ours), "".join(theirs)


def resolve_conflict(raw: str):
    """After two branches both added notes, keep every note from both sides. Same id and same note:
    keep the one with more history. Same id, different note: renumber the second one. Returns a
    ledger marked _merged (so it gets saved), or None if a side isn't valid JSON."""
    a_txt, b_txt = _sides(raw)
    try:
        a, b = json.loads(a_txt), json.loads(b_txt)
    except ValueError:
        return None
    if not all(isinstance(x, dict) and isinstance(x.get("entries"), list) for x in (a, b)):
        return None
    by_id: Dict[str, Any] = {}
    order = []
    renumber = []
    for e in a["entries"] + b["entries"]:
        i = e.get("id")
        cur = by_id.get(i)
        if cur is None:
            by_id[i] = e
            order.append(i)
        elif cur.get("when") == e.get("when") and cur.get("text") == e.get("text"):
            if len(e.get("history") or []) > len(cur.get("history") or []):
                by_id[i] = e  # the same note, changed further on one branch
        else:
            renumber.append(e)
    nums = [int(x[2:]) for x in by_id if isinstance(x, str) and x.startswith("L-") and x[2:].isdigit()]
    nxt = max(nums + [0]) + 1
    for e in renumber:
        old = e.get("id")
        e["id"] = "L-%04d" % nxt
        nxt += 1
        e.setdefault("history", []).append({"when": e.get("when", ""), "change": "renumbered from %s after a branch merge" % old})
        by_id[e["id"]] = e
        order.append(e["id"])
    merged = {
        "version": max(a.get("version", 1), b.get("version", 1)),
        "next_id": max(nxt, a.get("next_id", 1), b.get("next_id", 1)),
        "entries": [by_id[i] for i in order],
        "_merged": True,
    }
    for k in ("adopted",):
        merged[k] = sorted(set((a.get(k) or []) + (b.get(k) or [])))
    lf = (a.get("line_fixes") or []) + [x for x in (b.get("line_fixes") or []) if x not in (a.get("line_fixes") or [])]
    if lf:
        merged["line_fixes"] = lf
    return merged


def save_ledger(root: str, ledger: Dict[str, Any]) -> None:
    if ledger.get("_corrupt"):
        raise LedgerError("ledger.json could not be read, so lore will not overwrite it")
    ledger.pop("_merged", None)
    ensure_dirs(root)
    write_text(paths.ledger_path(root), json.dumps(ledger, indent=2, ensure_ascii=False) + "\n")


def load_state(root: str) -> Dict[str, Any]:
    try:
        data = json.loads(read_text(paths.state_path(root)) or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def save_state(root: str, state: Dict[str, Any]) -> None:
    ensure_dirs(root)
    write_text(paths.state_path(root), json.dumps(state, indent=1, ensure_ascii=False) + "\n")


def next_id(ledger: Dict[str, Any]) -> str:
    n = int(ledger.get("next_id", 1))
    existing = {e.get("id") for e in ledger["entries"]}
    while "L-%04d" % n in existing:
        n += 1
    ledger["next_id"] = n + 1
    return "L-%04d" % n


def find(ledger: Dict[str, Any], entry_id: str):
    entry_id = entry_id.strip().upper()
    if not entry_id.startswith("L-") and entry_id.isdigit():
        entry_id = "L-%04d" % int(entry_id)
    for e in ledger["entries"]:
        if e.get("id") == entry_id:
            return e
    return None


def debug(root: str, msg: str) -> None:
    if os.environ.get("LORE_DEBUG") != "1":
        return
    try:
        import time

        ensure_dirs(root)
        with open(os.path.join(paths.lore_dir(root), "debug.log"), "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    except OSError:
        pass

"""The memory entry: its fields, defaults and validation."""

import datetime as _dt
import os
from typing import Any, Dict, List, Optional

KINDS = ("decision", "rule", "lesson", "fact", "moment")
STATUSES = ("active", "suspect", "retired", "superseded")
LEVELS = ("remind", "block")
SOURCE_TYPES = ("user", "claude_md", "agents_md", "failure", "correction", "lore")


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def today() -> _dt.date:
    """Today's date. LORE_TODAY=YYYY-MM-DD overrides it, for tests."""
    forced = os.environ.get("LORE_TODAY")
    if forced:
        try:
            return _dt.date.fromisoformat(forced)
        except ValueError:
            pass
    return _dt.datetime.now(_dt.timezone.utc).date()


def new_entry(
    entry_id: str,
    text: str,
    why: str,
    who: str,
    kind: str = "decision",
    source_type: str = "user",
    quote: str = "",
    session: str = "",
    recorded_by: str = "lore",
) -> Dict[str, Any]:
    return {
        "id": entry_id,
        "kind": kind,
        "text": clean_sentence(text),
        "why": clean_sentence(why),
        "who": who.strip(),
        "recorded_by": recorded_by,
        "when": now_iso(),
        "source": {"type": source_type, "quote": quote.strip(), "session": session},
        "scope": {"paths": [], "tasks": [], "on": []},
        "until": [],
        "anchors": [],
        "enforce": None,
        "strikes": [],
        "verified": False,
        "status": "active",
        "status_reason": "",
        "supersedes": [],
        "superseded_by": None,
        "history": [],
        "placement": None,
        "last_relevant": None,
        "seen": 1,
    }


def clean_sentence(s: str) -> str:
    s = " ".join((s or "").split())
    return s


def with_period(s: str) -> str:
    s = s.strip()
    if s and s[-1] not in ".!?":
        s += "."
    return s


def validate(e: Dict[str, Any]) -> List[str]:
    errs = []
    for f in ("id", "text", "why", "who", "when"):
        if not str(e.get(f) or "").strip():
            errs.append("missing %s" % f)
    if e.get("kind") not in KINDS:
        errs.append("unknown kind %r" % e.get("kind"))
    if e.get("status") not in STATUSES:
        errs.append("unknown status %r" % e.get("status"))
    src = e.get("source") or {}
    if src.get("type") not in SOURCE_TYPES:
        errs.append("unknown source type %r" % src.get("type"))
    enf = e.get("enforce")
    if enf:
        if enf.get("level") not in LEVELS:
            errs.append("unknown enforce level %r" % enf.get("level"))
        if not any(enf.get(k) for k in ("bash", "path", "content")):
            errs.append("enforce has no pattern")
    return errs


def is_live(e: Dict[str, Any]) -> bool:
    """Active or suspect: still shown to Claude."""
    return e.get("status") in ("active", "suspect")


def scope_of(e: Dict[str, Any]) -> Dict[str, List[str]]:
    s = e.get("scope") or {}
    return {"paths": list(s.get("paths") or []), "tasks": list(s.get("tasks") or []), "on": list(s.get("on") or [])}


def placement_kind(e: Dict[str, Any]) -> str:
    """Where an entry is rendered: global, paths, task, moment, inplace, or shadow (a hand-written
    line lore only watches and enforces; it is not copied anywhere)."""
    if e.get("shadow_of"):
        return "shadow"
    if e.get("placement"):
        return "inplace"
    s = scope_of(e)
    if s["on"]:
        return "moment"
    if s["tasks"]:
        return "task"
    if s["paths"]:
        return "paths"
    return "global"


def applies_text(e: Dict[str, Any]) -> str:
    s = scope_of(e)
    parts = []
    if s["paths"]:
        parts.append(", ".join(s["paths"]))
    if s["tasks"]:
        parts.append("when the task is about " + " / ".join(s["tasks"]))
    if s["on"]:
        parts.append("before " + ", ".join(s["on"]))
    return "; ".join(parts) if parts else "whole project"


def until_text(e: Dict[str, Any]) -> str:
    out = []
    for c in e.get("until") or []:
        k, a = c.get("kind"), c.get("arg", "")
        out.append(
            {
                "branch_merged": "branch %s is merged" % a,
                "file_exists": "%s exists" % a,
                "file_absent": "%s is gone" % a,
                "date": "%s" % a,
                "tag": "a tag matching %s exists" % a,
                "version_gte": "version reaches %s" % a.split(":")[-1],
                "text_present": "%s appears" % a,
                "text_absent": "%s is gone" % a,
                "manual": a or "the user says it's done",
            }.get(k, "%s %s" % (k, a))
        )
    return " or ".join(out)


def add_history(e: Dict[str, Any], change: str) -> None:
    e.setdefault("history", []).append({"when": now_iso(), "change": change})


def date_of(e: Dict[str, Any]) -> str:
    return str(e.get("when", ""))[:10]


def short(s: str, n: int = 80) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def get_entry_quote(e: Dict[str, Any]) -> Optional[str]:
    q = (e.get("source") or {}).get("quote")
    return q or None

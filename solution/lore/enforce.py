"""The guard: notes that forbid an action. Remind on the first break, block after that.

A note's `enforce` can forbid commands (regex per simple command), file changes (glob)
or code (regex on what is written). Breaks are counted in the ledger, so a block
survives restarts. Only the user can lift a block (by saying so in a prompt, or
running `lore unblock` themselves).
"""

import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import instructions, model, ops, paths, shell, store

INERT = {"echo", "printf", "grep", "rg", "ag", "egrep", "fgrep", "man", "which", "type", "help", "whatis", "lore"}
GIT_INERT = {"commit", "log", "grep", "show", "tag", "notes", "stash", "blame", "diff"}


def _segment_is_inert(seg: str) -> bool:
    w = seg.split()
    if not w:
        return True
    prog = w[0].rsplit("/", 1)[-1]
    if prog in INERT:
        return True
    return prog == "git" and len(w) > 1 and w[1] in GIT_INERT


def _edit_contents(tool: str, ti: Dict[str, Any]) -> List[str]:
    if tool == "Write":
        return [ti.get("content") or ""]
    if tool == "Edit":
        return [ti.get("new_string") or ""]
    if tool == "MultiEdit":
        return [e.get("new_string") or "" for e in ti.get("edits") or []]
    if tool == "NotebookEdit":
        return [ti.get("new_source") or ""]
    return []


def target_path(root: str, ti: Dict[str, Any]) -> Optional[str]:
    p = ti.get("file_path") or ti.get("notebook_path") or ti.get("path")
    if not p:
        return None
    return paths.rel(root, p) if os.path.isabs(p) else p


def match(root: str, e: Dict[str, Any], tool: str, ti: Dict[str, Any]) -> Optional[str]:
    """What part of this tool call breaks the note, or None."""
    enf = e.get("enforce") or {}
    if not enf:
        return None
    if tool == "Bash":
        cmd = ti.get("command") or ""
        if enf.get("bash"):
            for seg in shell.segments(cmd):
                if _segment_is_inert(seg):
                    continue
                try:
                    hit = re.search(enf["bash"], seg)
                except re.error:
                    return None
                if hit and enf.get("push_to"):
                    words = [w for w in seg.split()[2:] if not w.startswith("-")]
                    target = enf["push_to"]
                    refs = [w.split(":")[-1] for w in words[1:]] if len(words) > 1 else []
                    to_branch = target in refs or (not refs and _current_branch(root) == target) or "HEAD:" + target in seg
                    if not to_branch:
                        continue
                if hit:
                    return seg
        if enf.get("path"):
            for t in shell.write_targets(cmd):
                rp = paths.rel(root, t) if os.path.isabs(t) else t
                if paths.glob_match(rp, enf["path"]):
                    return "%s (changes %s)" % (model.short(cmd, 60), rp)
        return None
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        rp = target_path(root, ti) or ""
        if enf.get("path") and rp and paths.glob_match(rp, enf["path"]):
            return "%s %s" % (tool.lower(), rp)
        if enf.get("content"):
            sp = model.scope_of(e)["paths"]
            if sp and rp and not paths.any_glob_match(rp, sp):
                return None
            for c in _edit_contents(tool, ti):
                try:
                    m = re.search(enf["content"], c)
                except re.error:
                    return None
                if m:
                    return "writing `%s` in %s" % (model.short(m.group(0), 40), rp)
    return None


def forbidden_words(e: Dict[str, Any]) -> List[str]:
    """Plain words naming what a rule forbids (e.g. ['pip', 'install'], ['legacy', 'billing'])."""
    enf = e.get("enforce") or {}
    src = " ".join(x for x in (enf.get("bash"), enf.get("path"), enf.get("content")) if x)
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z_-]{2,}", src.replace("\\b", " ").replace("\\s", " "))]
    out = []
    for w in words:
        if w not in out and w not in ("py", "md", "js", "ts", "json"):
            out.append(w)
    return out[:3]


def override_target(e: Dict[str, Any], prompt: str) -> bool:
    """The user's override must name the forbidden thing (or the rule id), not just sound permissive."""
    if e["id"].lower() in prompt.lower():
        return True
    words = forbidden_words(e)
    p = prompt.lower()
    return bool(words) and all(re.search(r"\b%s" % re.escape(w), p) for w in words[:2])


NEG_WORD = re.compile(r"(?i)\b(?:never|don'?t|do not|must not|mustn'?t|avoid|no more|stop)\b")
PUSH_TO = re.compile(r"(?i)\bpush(?:ing|es)?\s+(?:\w+\s+){0,2}(?:to|into|on)\s+`?(main|master|develop|production|prod|release)\b`?")
EDIT_PATH = re.compile(r"(?i)\b(?:edit|touch|modify|change|write to)\s+(?:any\s+|the\s+)?(?:files?\s+in\s+)?`?([\w./-]+)`?")
CALL = re.compile(r"(?i)\buse\s+`?([A-Za-z_][\w.]*)\(\)`?")


def infer_forbid(root: str, text: str) -> Optional[Dict[str, Any]]:
    """A block pattern stated plainly in a 'never/don't' note. Only unambiguous shapes."""
    m = NEG_WORD.search(text or "")
    if not m:
        return None
    rest = text[m.start():]
    pm = PUSH_TO.search(rest)
    if pm:
        return {"bash": r"^git\s+push\b", "push_to": pm.group(1).lower()}
    spec = _adoptable(rest, root)
    if spec:
        return {k: v for k, v in spec.items() if k in ("bash", "path")}
    em = EDIT_PATH.search(rest)
    if em:
        p = em.group(1).rstrip("/.,;")
        if p and os.path.exists(os.path.join(root, p)):
            return {"path": (p + "/**") if os.path.isdir(os.path.join(root, p)) else p}
    cm = CALL.search(rest)
    if cm:
        return {"content": r"\b%s\(" % re.escape(cm.group(1))}
    return None


def _current_branch(root: str) -> str:
    return paths.git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root) or ""


def level_now(e: Dict[str, Any]) -> str:
    enf = e.get("enforce") or {}
    if enf.get("level") == "block":
        return "block"
    if len(e.get("strikes") or []) >= int(enf.get("block_after") or 2):
        return "block"
    return "remind"


def _strike(e: Dict[str, Any], what: str, how: str, session: str) -> None:
    e.setdefault("strikes", []).append({"when": model.now_iso(), "session": session, "what": model.short(what, 120), "how": how})


def _ask_reason(e: Dict[str, Any]) -> str:
    """When a rule without a written reason comes up, ask for one right there (once)."""
    if not str(e.get("why", "")).startswith("no reason written") or e.get("why_asked"):
        return ""
    e["why_asked"] = model.now_iso()
    return (" This rule has no written reason; if the project shows why (scripts, config, history), record it with "
            "`lore update %s --why \"inferred from <what you saw>: <reason>\"`." % e["id"])


def deny_reason(e: Dict[str, Any], what: str) -> str:
    n = len(e.get("strikes") or [])
    alt = ""
    m = re.search(r"\b(?:use|run|instead)\b[^.;]*", e["text"], re.I)
    if m and not re.match(r"(?i)never|don", m.group(0)):
        alt = " Do this instead: %s." % m.group(0).strip()
    return (
        "lore: blocked by project rule %s: %s Why: %s (%s, %s). It has been broken %d time%s before (%s), so lore now blocks it.%s "
        "Only the user can lift this: for one action they can say so (for example 'go ahead this time'), or lift the block with /lore:unblock %s."
        % (
            e["id"],
            model.with_period(e["text"]),
            model.with_period(e.get("why", "")).rstrip("."),
            e.get("who", "?"),
            model.date_of(e),
            n,
            "" if n == 1 else "s",
            "; ".join(model.short(s.get("what", ""), 40) for s in (e.get("strikes") or [])[-3:]),
            alt,
            e["id"],
        ) + _ask_reason(e)
    )


def check_tool(root: str, tool: str, ti: Dict[str, Any], session: str, state: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """(deny_reason, context). Updates strikes in the ledger."""
    deny, notes = None, []
    overrides = state.setdefault("overrides", {})
    with store.locked(root):
        ledger = store.load_ledger(root)
        changed = False
        for e in ledger["entries"]:
            if not model.is_live(e) or not e.get("enforce"):
                continue
            what = match(root, e, tool, ti)
            if not what:
                continue
            e["last_relevant"] = model.now_iso()
            if overrides.get(e["id"], 0) > 0:
                overrides[e["id"]] -= 1
                model.add_history(e, "one-time pass used by the user's request: %s" % model.short(what, 80))
                notes.append("lore: %s allowed this once because the user asked; the rule still stands." % e["id"])
                changed = True
                continue
            lvl = level_now(e)
            n_before = len(e.get("strikes") or [])
            if lvl == "block" or n_before + 1 >= int(e["enforce"].get("block_after") or 2):
                _strike(e, what, "blocked", session)
                if not deny:
                    deny = deny_reason(e, what)
                changed = True
            else:
                _strike(e, what, "tool", session)
                left = int(e["enforce"].get("block_after") or 2) - len(e["strikes"])
                notes.append(
                    "lore: this goes against project rule %s: %s Why: %s (%s). Break %d; %s"
                    % (
                        e["id"],
                        model.with_period(e["text"]),
                        model.with_period(e.get("why", "")).rstrip("."),
                        e.get("who", "?"),
                        len(e["strikes"]),
                        "next time it is blocked." if left <= 1 else "it is blocked after %d more." % left,
                    )
                    + _ask_reason(e)
                )
                changed = True
        if changed:
            from . import render

            render.render(root, ledger)
            store.save_ledger(root, ledger)
    return deny, ("\n".join(notes) if notes else None)


def correction_strike(root: str, prompt: str, session: str) -> List[Dict[str, Any]]:
    """The user says a rule was broken again: count a break on the best-matching enforced note."""
    from . import textsim

    hit = []
    with store.locked(root):
        ledger = store.load_ledger(root)
        best, best_s = None, 0.0
        for e in ledger["entries"]:
            if not model.is_live(e):
                continue
            s = textsim.score(prompt, e["text"])
            if s > best_s:
                best, best_s = e, s
        if best is not None and best_s >= 0.3 and (textsim.subjects(prompt)[0] | textsim.subjects(prompt)[1] | textsim.tokens(prompt)) & (textsim.tokens(best["text"])):
            if not best.get("enforce"):
                spec = infer_forbid(root, best["text"])
                if not spec:
                    return [dict(best, _needs_enforce=True)]
                best["enforce"] = {"bash": spec.get("bash"), "path": spec.get("path"), "content": spec.get("content"),
                                   "push_to": spec.get("push_to"), "level": "remind", "block_after": 2}
                model.add_history(best, "made enforceable after the user said it was broken again")
            _strike(best, "the user: " + model.short(prompt, 100), "user_correction", session)
            model.add_history(best, "the user reported it broken again")
            hit.append(best)
            from . import render

            render.render(root, ledger)
            store.save_ledger(root, ledger)
    return hit


# ---------------------------------------------------------------- adopting hand-written rules

LORE_LINE = re.compile(r"\bL-\d{4}\)\s*$")
NEVER_LINE = re.compile(r"\b(?:never|don'?t|do not|avoid|must not|mustn'?t|no)\b", re.I)
BACKTICK = re.compile(r"`([^`\n]+)`")
EDIT_VERB = re.compile(r"\b(?:edit|touch|modify|change|write to|commit to|update)\b", re.I)
KNOWN_PROGRAMS = set(
    "npm pnpm yarn bun npx pip pip3 pipx poetry uv python python3 node deno git docker kubectl terraform make cargo go rm "
    "curl wget sudo brew apt apt-get psql mysql rails rake bundle gem dotnet mvn gradle helm aws gcloud az firebase vercel "
    "heroku flyctl prisma alembic django-admin manage.py composer php".split()
)
ALIASES = {"pip": "pip3?", "pip3": "pip3?", "python": "python3?", "python3": "python3?"}


def command_regex(cmd: str) -> str:
    words = cmd.strip().split()
    first = ALIASES.get(words[0], re.escape(words[0]))
    rest = "".join(r"\b.*?" + re.escape(w) if re.match(r"^\w", w) else r".*?" + re.escape(w) for w in words[1:])
    return r"^(?:\S*/)?%s%s(?:\s|$)" % (first, rest)


def _adoptable(raw_text: str, root: str) -> Optional[Dict[str, str]]:
    m = NEVER_LINE.search(raw_text)
    if not m:
        return None
    for b in BACKTICK.findall(raw_text[m.start() :]):
        b = b.strip()
        w = b.split()
        if not w:
            continue
        if w[0] in KNOWN_PROGRAMS and len(w) >= 2:
            return {"bash": command_regex(b), "what": b}
        if EDIT_VERB.search(raw_text) and ("/" in b or "." in b) and os.path.exists(os.path.join(root, b.rstrip("/"))):
            p = b.rstrip("/")
            return {"path": (p + "/**") if os.path.isdir(os.path.join(root, p)) else p, "what": b}
        break  # only the first backticked thing after the negation counts
    return None


def adopt_lines(root: str, ledger: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Turn hand-written 'never `cmd`' lines in CLAUDE.md/AGENTS.md into tracked, enforceable notes
    (kept where they are; lore only watches them). Caller holds the lock."""
    adopted = ledger.setdefault("adopted", [])
    out = []
    for f in ("CLAUDE.md", "AGENTS.md", ".claude/CLAUDE.md"):
        for h in instructions.lines_of(root, f) if os.path.exists(os.path.join(root, f)) else []:
            key = " ".join(h["text"].split())
            if key in adopted or LORE_LINE.search(h["raw"]):
                continue  # already adopted, or a line lore itself wrote
            spec = _adoptable(h["text"], root)
            if not spec:
                continue
            adopted.append(key)
            blame = ops.blame_line(root, f, h["line"])
            rule, reason = ops.split_reason(h["text"])
            e = model.new_entry(
                store.next_id(ledger),
                rule if reason else h["text"],
                reason or ops.reason_from_line(h["text"], f, blame),
                blame.get("who") or "a project maintainer (%s)" % f,
                kind="rule",
                source_type="agents_md" if f.endswith("AGENTS.md") else "claude_md",
                recorded_by="lore (adopted from %s)" % f,
            )
            if blame.get("when"):
                e["when"] = blame["when"]
            e["source"]["ref"] = "%s:%d" % (f, h["line"])
            if blame.get("commit"):
                e["source"]["commit"] = blame["commit"]
            # Rewritten in place in lore's format, so the line itself says why, who, when, where from,
            # where it applies and when it ends (a reader of CLAUDE.md alone sees the full record).
            e["placement"] = {"file": f, "text": h["raw"]}
            e["enforce"] = {"bash": spec.get("bash"), "path": spec.get("path"), "content": None, "level": "remind", "block_after": 2}
            model.add_history(e, "adopted from %s:%d to enforce it" % (f, h["line"]))
            ledger["entries"].append(e)
            out.append(e)
    # An adopted line that was deleted or changed by hand ends its note.
    for e in ledger["entries"]:
        sh = e.get("shadow_of") or (e.get("placement") if str(e.get("recorded_by", "")).startswith("lore (adopted") else None)
        if sh and model.is_live(e) and instructions.find_line(root, sh["file"], sh["text"]) is None:
            e["status"], e["status_reason"] = "retired", "the line in %s was changed or removed" % sh["file"]
            model.add_history(e, e["status_reason"])
    return out

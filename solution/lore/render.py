"""Turn the ledger into the files Claude Code already reads, plus one readable record.

- CLAUDE.md: a managed block with project-wide notes (one line each).
- .claude/rules/lore/<slug>.md: folder notes with `paths:` frontmatter (loaded only there).
- .claude/lore/LORE.md: the full record for people and reviewers, history included.
- In-place notes (adopted from a hand-written line) are kept in sync in their own file.

Rendering is deterministic: the same ledger always gives the same files.
"""

import hashlib
import os
import re
from typing import Any, Dict, List, Tuple

from . import instructions, model, paths, secrets, store

BLOCK_START = "<!-- lore:start -->"
BLOCK_END = "<!-- lore:end -->"
BLOCK_BUDGET = 40


def short_source(e: Dict[str, Any]) -> str:
    """Where a note came from, in a few words."""
    src = e.get("source") or {}
    t = src.get("type")
    if t == "failure":
        cmds = src.get("commands") or []
        return "a failed command, then one that worked" if not cmds else " then ".join(c.replace("failed: ", "`").replace("worked: ", "`") + "`" for c in cmds[:2]).replace("`` ", "`")
    if t in ("claude_md", "agents_md"):
        return "written in %s" % (src.get("ref") or ("AGENTS.md" if t == "agents_md" else "CLAUDE.md"))
    if t == "correction":
        return "the user correcting Claude"
    return "said in a Claude Code session"


def line_for(e: Dict[str, Any], with_scope: bool = True) -> str:
    """The one-line form of a note, the same everywhere it appears. It carries everything a reader
    needs without opening LORE.md: the rule, why, who and when, where it came from, where it
    applies, and when it ends."""
    text = model.with_period(e["text"])
    why = model.with_period(e.get("why", "").strip()).rstrip(".")
    meta = ["who: %s, %s" % (e.get("who", "?"), model.date_of(e)), "from: " + short_source(e), "applies: " + model.applies_text(e)]
    u = model.until_text(e)
    meta.append("ends: " + (u if u else "when replaced or retired"))
    enf = e.get("enforce") or {}
    if enf:
        meta.append("blocked after %d breaks" % len(e.get("strikes") or []) if enf.get("level") == "block" else "enforced: reminder, then block")
    if e.get("status") == "suspect":
        meta.append("needs checking: " + (e.get("status_reason") or "may be stale"))
    meta.append(e["id"])
    return "- %s Why: %s. (%s)" % (text, why, " · ".join(meta))


def _block(entries: List[Dict[str, Any]]) -> str:
    lines = [
        BLOCK_START,
        "## Project memory (kept by lore)",
        "Notes agreed while working, with who, when and why. Full record and history: `.claude/lore/LORE.md`. "
        "Change notes with the `lore` command, not by editing this block.",
        "",
    ]
    lines += [line_for(e) for e in entries]
    lines.append(BLOCK_END)
    return "\n".join(lines)


def _apply_block(text: str, block: str) -> str:
    start = text.find(BLOCK_START)
    end = text.rfind(BLOCK_END)  # the last end marker: a merge conflict can leave two copies of the block
    if start != -1 and end != -1 and end > start:
        before = re.sub(r"\n?<<<<<<< [^\n]*$", "", text[:start].rstrip("\n"))
        after = re.sub(r"^>>>>>>> [^\n]*\n?", "", text[end + len(BLOCK_END) :].strip("\n"))
        parts = [p for p in (before, block, after) if p]
        return "\n\n".join(parts) + "\n" if parts else ""
    if not block:
        return text
    if not text.strip():
        return block + "\n"
    return text.rstrip("\n") + "\n\n" + block + "\n"


def slug_for(globs: Tuple[str, ...]) -> str:
    first = globs[0] if globs else "all"
    s = re.sub(r"[^A-Za-z0-9]+", "-", first.replace("**", "").replace("*", "")).strip("-").lower() or "files"
    if len(globs) > 1:
        s += "-" + hashlib.sha1("|".join(globs).encode()).hexdigest()[:6]
    return s[:60]


def _rules_file(globs: Tuple[str, ...], entries: List[Dict[str, Any]]) -> str:
    out = ["---", "paths:"]
    out += ['  - "%s"' % g for g in globs]
    out += ["---", "# Notes for %s (kept by lore)" % ", ".join(globs), ""]
    out += [line_for(e) for e in entries]
    out.append("")
    out.append("Full record: `.claude/lore/LORE.md`.")
    return "\n".join(out) + "\n"


def _entry_md(e: Dict[str, Any]) -> List[str]:
    out = ["### %s · %s · %s" % (e["id"], e.get("kind", "note"), e.get("status", "active")), "", "**%s**" % model.with_period(e["text"]), ""]
    src = e.get("source") or {}
    rows = [
        ("Why", e.get("why", "")),
        ("Who said it", e.get("who", "")),
        ("Recorded by", e.get("recorded_by", "lore")),
        ("When", str(e.get("when", "")).replace("T", " ").replace("Z", " UTC")),
        ("Their words", '"%s"' % src["quote"] if src.get("quote") else ""),
        ("Source", _source_text(e)),
        ("Applies", model.applies_text(e)),
        ("Ends when", model.until_text(e)),
    ]
    enf = e.get("enforce")
    if enf:
        what = []
        if enf.get("bash"):
            what.append("commands matching `%s`" % enf["bash"])
        if enf.get("path"):
            what.append("changes to `%s`" % enf["path"])
        if enf.get("content"):
            what.append("code matching `%s`" % enf["content"])
        rows.append(("Enforced", "%s; level %s (blocks after %d breaks)" % (", ".join(what), enf.get("level"), enf.get("block_after", 2))))
    if e.get("checks"):
        rows.append(("Checked by", ", ".join("%s:%s" % (c["kind"], c["arg"]) for c in e["checks"])))
    if e.get("strikes"):
        rows.append(("Breaks", "; ".join("%s %s (%s)" % (s.get("when", "")[:16].replace("T", " "), model.short(s.get("what", ""), 60), s.get("how", "")) for s in e["strikes"])))
    if e.get("status_reason"):
        rows.append(("Status reason", e["status_reason"]))
    if e.get("supersedes"):
        rows.append(("Replaces", ", ".join(e["supersedes"])))
    if e.get("superseded_by"):
        rows.append(("Replaced by", e["superseded_by"]))
    if e.get("placement"):
        rows.append(("Lives in", "%s (kept in place)" % e["placement"].get("file")))
    if e.get("shadow_of"):
        rows.append(("Lives in", "%s, as written there; lore watches and enforces it" % e["shadow_of"].get("file")))
    for k, v in rows:
        if v:
            out.append("- **%s:** %s" % (k, v))
    for h in e.get("history") or []:
        out.append("- **History %s:** %s" % (h.get("when", "")[:10], h.get("change", "")))
    out.append("")
    return out


def _source_text(e: Dict[str, Any]) -> str:
    src = e.get("source") or {}
    t = src.get("type")
    parts = {
        "user": "said by the user in a Claude Code session",
        "claude_md": "a line in the project's CLAUDE.md",
        "agents_md": "a line in the project's AGENTS.md",
        "failure": "a failed command followed by one that worked",
        "correction": "the user correcting Claude",
        "lore": "lore",
    }.get(t, t or "")
    extra = []
    if src.get("ref"):
        extra.append(src["ref"])
    if src.get("session"):
        extra.append("session %s" % str(src["session"])[:8])
    if src.get("commit"):
        extra.append("commit %s" % src["commit"][:8])
    if src.get("commands"):
        extra.append("; ".join(src["commands"]))
    return parts + (" (%s)" % ", ".join(extra) if extra else "")


def _lore_md(ledger: Dict[str, Any]) -> str:
    es = ledger["entries"]
    live = [e for e in es if model.is_live(e)]
    groups = [
        ("Whole project", [e for e in live if model.placement_kind(e) in ("global", "inplace", "shadow")]),
        ("Folders and files", [e for e in live if model.placement_kind(e) == "paths"]),
        ("Tasks", [e for e in live if model.placement_kind(e) == "task"]),
        ("Moments (before an action)", [e for e in live if model.placement_kind(e) == "moment"]),
        ("Ended or replaced", [e for e in es if not model.is_live(e)]),
    ]
    out = [
        "# Project memory",
        "",
        "Kept by lore from `.claude/lore/ledger.json`; regenerated on every change, so edit with the `lore` command, not by hand.",
        "Each note says what was agreed, why, who said it, when, where it applies, and when it ends.",
        "",
        "Live notes: %d · ended or replaced: %d · lessons from failures: %d · enforced: %d"
        % (
            len(live),
            len(es) - len(live),
            len([e for e in live if e.get("kind") == "lesson"]),
            len([e for e in live if e.get("enforce")]),
        ),
        "",
    ]
    for title, group in groups:
        if not group:
            continue
        out += ["## " + title, ""]
        for e in group:
            out += _entry_md(e)
    fixes = ledger.get("line_fixes") or []
    if fixes:
        out += ["## Hand-written lines lore kept up to date", ""]
        for x in fixes:
            out.append("- %s · %s: `%s` → `%s` (%s)" % (x["when"][:10], x["ref"], model.short(x["old"], 90), model.short(x["new"], 90), x["evidence"]))
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def render(root: str, ledger: Dict[str, Any]) -> List[str]:
    """Write every output file. Returns project-relative paths that changed."""
    if ledger.get("_corrupt"):
        return []  # never rewrite the outputs from a ledger we could not read
    changed: List[str] = []
    live = [e for e in ledger["entries"] if model.is_live(e)]

    # 1. CLAUDE.md block
    glob_entries = [e for e in live if model.placement_kind(e) == "global"]
    cm = paths.claude_md_path(root)
    old = store.read_text(cm)
    new = _apply_block(old, _block(glob_entries) if glob_entries else "")
    if new != old and (old or new.strip()):
        store.write_text(cm, new)
        changed.append("CLAUDE.md")

    # 2. Folder rules files
    rd = paths.rules_dir(root)
    groups: Dict[Tuple[str, ...], List[Dict[str, Any]]] = {}
    for e in live:
        if model.placement_kind(e) == "paths":
            groups.setdefault(tuple(sorted(model.scope_of(e)["paths"])), []).append(e)
    wanted = {}
    for globs, es in sorted(groups.items()):
        wanted[slug_for(globs) + ".md"] = _rules_file(globs, es)
    if os.path.isdir(rd):
        for f in os.listdir(rd):
            if f.endswith(".md") and f not in wanted:
                os.unlink(os.path.join(rd, f))
                changed.append(".claude/rules/lore/" + f)
    for f, body in wanted.items():
        p = os.path.join(rd, f)
        if store.read_text(p) != body:
            store.write_text(p, body)
            changed.append(".claude/rules/lore/" + f)

    # 3. In-place notes adopted from hand-written lines
    for e in ledger["entries"]:
        pl = e.get("placement")
        if not pl:
            continue
        cur = pl.get("text", "")
        at = instructions.find_line(root, pl["file"], cur)
        if at is None:
            continue
        if not model.is_live(e):
            instructions.replace_line(root, pl["file"], at, None)
            e["placement"] = None
            changed.append(pl["file"])
            continue
        raw = store.read_text(os.path.join(root, pl["file"])).splitlines()[at - 1]
        want = instructions.bullet_prefix(raw) + line_for(e)[2:]
        if want != raw:
            instructions.replace_line(root, pl["file"], at, want)
            pl["text"] = want
            changed.append(pl["file"])

    # 4. LORE.md
    lm = paths.lore_md_path(root)
    body = _lore_md(ledger)
    if store.read_text(lm) != body:
        store.write_text(lm, body)
        changed.append(".claude/lore/LORE.md")
    return changed


def written_files(root: str) -> List[str]:
    out = [paths.ledger_path(root), paths.lore_md_path(root), paths.claude_md_path(root)]
    rd = paths.rules_dir(root)
    if os.path.isdir(rd):
        out += [os.path.join(rd, f) for f in os.listdir(rd)]
    return [p for p in out if os.path.exists(p)]


def scan_secrets(root: str) -> List[str]:
    """Secret kinds found in any file lore writes. Must always be empty."""
    hits = []
    for p in written_files(root):
        text = store.read_text(p)
        if p == paths.claude_md_path(root):
            s, e = text.find(BLOCK_START), text.find(BLOCK_END)
            text = text[s:e] if s != -1 and e != -1 else ""
        kinds = secrets.find(text, root)
        if kinds:
            hits.append("%s: %s" % (paths.rel(root, p), ", ".join(kinds)))
    return hits


def block_line_count(root: str) -> int:
    t = store.read_text(paths.claude_md_path(root))
    s, e = t.find(BLOCK_START), t.find(BLOCK_END)
    if s == -1 or e == -1:
        return 0
    return t[s:e].count("\n")

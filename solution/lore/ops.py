"""Operations shared by the `lore` command and the hooks."""

import hashlib
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import anchors, conditions, instructions, model, paths, render, secrets, store, textsim

OK, USAGE, SECRET, DECIDE, NOTFOUND = 0, 2, 3, 4, 5


class Result:
    def __init__(self, code: int, message: str, entry: Optional[Dict[str, Any]] = None):
        self.code, self.message, self.entry = code, message, entry


REASON = re.compile(r"(?i)(?:\bbecause\b|\bsince\b|\bso that\b|\botherwise\b|\bas\b(?= it| they| we| the)|[;:—-]\s*(?=it |they |this |that |we ))\s*(.+)$")


def split_reason(line: str) -> Tuple[str, Optional[str]]:
    """'Never run X; it bypasses the lockfile.' -> ('Never run X.', 'it bypasses the lockfile')."""
    m = REASON.search(line or "")
    if m and len(m.group(1).split()) >= 3:
        rule = line[: m.start()].rstrip(" ;:,—-") or line
        return model.with_period(rule.strip()), m.group(1).strip().rstrip(".")
    return line, None


def reason_from_line(line: str, f: str, blame: Dict[str, str]) -> str:
    """The reason a hand-written line gives for itself, or an honest note that none was written."""
    m = REASON.search(line or "")
    if m and len(m.group(1).split()) >= 3:
        return m.group(1).strip().rstrip(".")
    return "no reason written in %s yet" % f


def resolve_who(root: str, who: str) -> str:
    """Replace 'user'/'me'/'I' with the git user name, so notes name real people."""
    name = paths.git_user(root)
    who = (who or "").strip()
    if not who or who.lower() in ("user", "me", "i", "the user", "unknown", "you"):
        return name
    if name != "the user":
        who = re.sub(r"\b(?:the user|user|me)\b", name, who, flags=re.I)
        who = re.sub(r"(?<![\w'])I(?![\w'])", name, who)
    return who


def _last_cue(root: str) -> Dict[str, Any]:
    st = store.load_state(root)
    return st.get("last_cue") or {}


def _mentioned_dirs(root: str, text: str) -> List[str]:
    found = []
    for a in anchors.extract(root, text):
        if a["kind"] != "path":
            continue
        p = a["value"].rstrip("/")
        if os.path.isdir(os.path.join(root, p)):
            found.append(p + "/**")
        elif "/" in p:
            found.append(p)
    return found


MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def infer_until(root: str, text: str) -> List[Dict[str, Any]]:
    """End conditions stated plainly in the words ('until the X branch is merged', 'until we ship 2.0',
    'until 2026-12-20' / 'until Dec 20'). Only unambiguous patterns."""
    out: List[Dict[str, Any]] = []
    t = text or ""
    landed = r"(?:is\s+|gets\s+|has\s+been\s+|was\s+)?(?:merged|lands?|landed|goes\s+in|is\s+in\s+main|is\s+in)"
    m = re.search(r"\buntil\s+(?:\w+'s\s+|the\s+)?`?([\w./-]+)`?\s+(?:branch\s+)?" + landed, t, re.I) or re.search(
        r"\buntil\s+(?:\w+'s\s+|the\s+)?branch\s+`?([\w./-]+)`?\s+" + landed, t, re.I)
    if m and m.group(1).lower() not in ("branch", "pr", "it", "this", "that", "rewrite", "redesign", "refactor", "fix", "change"):
        out.append({"kind": "branch_merged", "arg": m.group(1)})
    m = re.search(r"\buntil\s+(?:we\s+)?(?:ship|release|reach|hit|cut)\s+(?:version\s+)?v?(\d+\.\d+(?:\.\d+)?)", t, re.I) or re.search(
        r"\buntil\s+(?:version\s+|release\s+)?v?(\d+\.\d+(?:\.\d+)?)\s+(?:ships|lands|is\s+(?:released|out|shipped|live|done|tagged))", t, re.I) or re.search(
        r"\buntil\s+(?:version\s+|release\s+|v)(\d+\.\d+(?:\.\d+)?)\b", t, re.I)
    if m:
        out.append({"kind": "version_gte", "arg": m.group(1)})
    m = re.search(r"\b(?:until|till|through|on)\s+(\d{4}-\d{2}-\d{2})\b", t)
    if m:
        out.append({"kind": "date", "arg": m.group(1)})
    else:
        m = re.search(r"\b(?:until|till|ends? on|on)\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b", t, re.I)
        if m:
            today = model.today()
            mo, d = MONTHS[m.group(1).lower()[:3]], int(m.group(2))
            y = today.year + (1 if (mo, d) < (today.month, today.day) else 0)
            out.append({"kind": "date", "arg": "%04d-%02d-%02d" % (y, mo, d)})
    return out


def add(root: str, o: Dict[str, Any]) -> Result:
    """Record a note. o: text, why, who, kind, paths, tasks, on, until, anchor, forbid_*, level,
    block_after, quote, supersedes, replaces_line, distinct, global_, source_type, session, verified."""
    text = model.clean_sentence(o.get("text") or "")
    why = model.clean_sentence(o.get("why") or "")
    if not text:
        return Result(USAGE, "lore: --text is required: the note itself, as one sentence.")
    if not why:
        return Result(
            USAGE,
            "lore: --why is required. Use the reason the user gave. If they gave none, ask once; "
            "if the reason is obvious from context, write it as 'inferred: …'.",
        )
    for field in ("text", "why", "who"):
        kinds = secrets.find(o.get(field) or "", root)
        if kinds:
            return Result(
                SECRET,
                "lore: refused: --%s contains what looks like %s. Never store the value. Record where it lives instead, "
                "e.g. 'The staging API key is in .env as STAGING_API_KEY.'" % (field, ", ".join(kinds)),
            )
    kind = o.get("kind") or "decision"
    if kind not in model.KINDS:
        return Result(USAGE, "lore: --kind must be one of %s." % ", ".join(model.KINDS))
    weak = re.match(r"(?i)^\s*(?:inferred:\s*)?(?:the )?(?:user|they|he|she|team|boss|i)\s+(?:said|asked|wants?|designated|requested|decided|told)\b", why) or \
        re.match(r"(?i)^\s*(?:because\s+)?(?:(?:it'?s|this is)\s+)?(?:a\s+)?(?:rule|policy|requirement|preference|convention)\.?\s*$", why)
    tw, ww = textsim.tokens(text), textsim.tokens(why)
    if not weak and ww and len(ww) <= 6 and ww <= tw:
        weak = True  # the reason only repeats the rule
    if weak and kind != "lesson" and not o.get("allow_weak_why"):
        return Result(
            USAGE,
            "lore: --why must say why the rule exists (what goes wrong without it), not who asked or the rule again. "
            "Use the user's reason; if they gave none, write the most likely consequence as 'inferred: …' "
            "(e.g. 'inferred: main deploys straight to production, so pushes skip review').",
        )
    scope_paths = [p for p in (o.get("paths") or []) if p]
    tasks = [t.strip().lower() for t in (o.get("tasks") or []) if t.strip()]
    on = [x for x in (o.get("on") or []) if x]
    until = []
    for u in o.get("until") or []:
        kind_part = u.split(":", 1)[0].strip().replace("-", "_")
        if ":" not in u or kind_part not in conditions.KINDS or kind_part == "manual":
            # Plain words ("2.0 ships", "manual:billing branch merged"): use a checkable condition when the words give one.
            words = u.split(":", 1)[1] if kind_part == "manual" else u
            guessed = infer_until(root, "until " + words)
            if guessed:
                until.extend(guessed)
                continue
            if kind_part != "manual":
                u = "manual:" + u
        try:
            until.append(conditions.parse(u))
        except ValueError as e:
            return Result(USAGE, "lore: --until %s" % e)
    inferred = False
    if not until and kind != "lesson":
        until = infer_until(root, text + " " + why + " " + (o.get("quote") or _last_cue(root).get("quote", "")))
        inferred = bool(until)
    cue = _last_cue(root)
    quote = o.get("quote") or (cue.get("quote") if kind != "lesson" else "") or ""
    quote = secrets.mask(quote, root)

    with store.locked(root):
        ledger = store.load_ledger(root)
        live = [e for e in ledger["entries"] if model.is_live(e)]

        # Scope nudge: the note names a folder but has no scope.
        if not (scope_paths or tasks or on or o.get("global_") or o.get("supersedes") or o.get("replaces_line")) and kind != "lesson":
            dirs = _mentioned_dirs(root, text)
            if dirs:
                return Result(
                    DECIDE,
                    "lore: this note names %s. If it only matters there, re-run with --paths '%s' so it shows up only "
                    "when that code is touched. If it applies to the whole project, re-run with --global."
                    % (", ".join("`%s`" % d.rstrip("*").rstrip("/") for d in dirs), ",".join(dirs)),
                )

        # Duplicate / contradiction gate.
        if not (o.get("supersedes") or o.get("replaces_line") or o.get("distinct")):
            cands = [(e["id"], e["text"]) for e in live]
            human = instructions.all_lines(root)
            cands += [("%s:%d" % (h["file"], h["line"]), h["text"]) for h in human]
            matches = textsim.best_matches(text, cands, limit=3, floor=0.45)
            dup = [m for m in matches if m["kind"] == textsim.DUPLICATE and m["key"].startswith("L-")]
            if dup:
                e = store.find(ledger, dup[0]["key"])
                if e and model.scope_of(e)["paths"] == scope_paths:
                    e["seen"] = int(e.get("seen", 1)) + 1
                    model.add_history(e, "said again%s" % (': "%s"' % model.short(quote, 120) if quote else ""))
                    store.save_ledger(root, ledger)
                    render.render(root, ledger)
                    _clear_cue(root)
                    return Result(OK, "lore: already recorded as %s (now seen %d times). Nothing new added." % (e["id"], e["seen"]), e)
            similar = [m for m in matches if m["kind"] in (textsim.DUPLICATE, textsim.SIMILAR)]
            if similar:
                lines = ["lore: similar notes already exist. Decide, then re-run the same command plus one of:"]
                for m in similar:
                    flag = "--supersedes %s" % m["key"] if m["key"].startswith("L-") else "--replaces-line %s" % m["key"]
                    lines.append("  %s   (the new note replaces this one) \"%s\"" % (flag, model.short(m["text"], 90)))
                lines.append("  --distinct   (both are true; keep both)")
                return Result(DECIDE, "\n".join(lines))

        e = model.new_entry(
            store.next_id(ledger),
            text,
            why,
            resolve_who(root, o.get("who") or ""),
            kind=kind,
            source_type=o.get("source_type") or ("user" if kind != "lesson" else "failure"),
            quote=quote,
            session=o.get("session") or cue.get("session", ""),
            recorded_by=o.get("recorded_by") or "Claude via lore",
        )
        e["scope"] = {"paths": scope_paths, "tasks": tasks, "on": on}
        for c in until:
            conditions.snapshot(root, c)
        e["until"] = until
        if inferred:
            model.add_history(e, "end condition taken from the wording: %s" % model.until_text(e))
        anc = anchors.extract(root, text)
        for a in o.get("anchor") or []:
            k, _, v = a.partition(":")
            if v:
                anc.append({"kind": k, "value": v})
        e["anchors"] = anc
        chk = []
        for c in o.get("check") or []:
            try:
                cc = conditions.parse(c)
            except ValueError as err:
                return Result(USAGE, "lore: --check %s" % err)
            if cc["kind"] in ("branch_merged", "manual", "date"):
                return Result(USAGE, "lore: --check takes a code check: text_absent, text_present, file_exists or file_absent.")
            chk.append(cc)
        e["checks"] = chk
        if o.get("source_extra"):
            e["source"].update(o["source_extra"])
        e["verified"] = bool(o.get("verified"))
        fb, fp, fc = o.get("forbid_bash"), o.get("forbid_path"), o.get("forbid_content")
        inferred_forbid = None
        if not (fb or fp or fc) and kind in ("rule", "decision"):
            from . import enforce as _enf

            inferred_forbid = _enf.infer_forbid(root, text)
            if inferred_forbid:
                fb, fp, fc = inferred_forbid.get("bash"), inferred_forbid.get("path"), inferred_forbid.get("content")
        if fb or fp or fc:
            for rx in (fb, fc):
                if rx:
                    try:
                        re.compile(rx)
                    except re.error as err:
                        return Result(USAGE, "lore: bad regex %r: %s" % (rx, err))
            e["enforce"] = {
                "bash": fb or None,
                "path": fp or None,
                "content": fc or None,
                "level": o.get("level") or "remind",
                "block_after": int(o.get("block_after") or 2),
            }
            if inferred_forbid:
                if inferred_forbid.get("push_to"):
                    e["enforce"]["push_to"] = inferred_forbid["push_to"]
                model.add_history(e, "block pattern taken from the wording")
        head = paths.git(["rev-parse", "--short", "HEAD"], cwd=root)
        if head:
            e["source"]["commit"] = head

        notes = []
        for sid in o.get("supersedes") or []:
            old = store.find(ledger, sid)
            if not old:
                return Result(NOTFOUND, "lore: no note %s." % sid)
            old["status"], old["superseded_by"] = "superseded", e["id"]
            old["status_reason"] = "replaced by %s" % e["id"]
            model.add_history(old, "replaced by %s: %s" % (e["id"], model.short(text, 100)))
            e["supersedes"].append(old["id"])
            model.add_history(e, "replaces %s: %s" % (old["id"], model.short(old["text"], 100)))
            if old.get("placement"):
                e["placement"], old["placement"] = old["placement"], None
            if not e["scope"]["paths"] and not tasks and not on:
                e["scope"] = old.get("scope") or e["scope"]
            notes.append("replaced %s" % old["id"])
        if o.get("replaces_line"):
            try:
                f, n = instructions.parse_ref(o["replaces_line"])
                raw = store.read_text(os.path.join(root, f)).splitlines()[n - 1]
            except (ValueError, IndexError):
                return Result(NOTFOUND, "lore: can't find line %s." % o["replaces_line"])
            # Make sure the line really is the one this note replaces; line numbers drift.
            if textsim.classify(text, raw)[0] == textsim.UNRELATED:
                best = textsim.best_matches(text, [("%s:%d" % (h["file"], h["line"]), h["text"]) for h in instructions.lines_of(root, f)], limit=1, floor=0.45)
                if not best:
                    return Result(DECIDE, "lore: %s says \"%s\", which doesn't look like what this note replaces. Check the line number "
                                          "(lore audit lists lines), or use --distinct." % (o["replaces_line"], model.short(raw.strip(), 80)))
                f, n = instructions.parse_ref(best[0]["key"])
                raw = store.read_text(os.path.join(root, f)).splitlines()[n - 1]
            e["placement"] = {"file": f, "text": raw}
            e["source"]["ref"] = "%s:%d" % (f, n)
            model.add_history(e, 'replaces the hand-written line in %s: "%s"' % (f, model.short(raw.strip(), 120)))
            hl = [h for h in instructions.lines_of(root, f) if h["line"] == n]
            if hl and hl[0]["paths"] and not scope_paths:
                e["scope"]["paths"] = hl[0]["paths"]
            notes.append("rewrote %s:%d in place" % (f, n))

        ledger["entries"].append(e)
        store.save_ledger(root, ledger)
        changed = render.render(root, ledger)
        store.save_ledger(root, ledger)  # render may update placements
        _clear_cue(root)
    where = _where(e)
    msg = "lore: recorded %s (%s) → %s. Applies: %s.%s" % (
        e["id"],
        e["kind"],
        where,
        model.applies_text(e),
        (" " + "; ".join(notes) + ".") if notes else "",
    )
    if e.get("enforce"):
        msg += " Enforced at level %s." % e["enforce"]["level"]
    if inferred:
        msg += " Ends automatically when %s." % model.until_text(e)
    return Result(OK, msg, e)


def _where(e: Dict[str, Any]) -> str:
    k = model.placement_kind(e)
    if k == "inplace":
        return e["placement"]["file"] + " (in place)"
    if k == "paths":
        return ".claude/rules/lore/%s.md" % render.slug_for(tuple(sorted(model.scope_of(e)["paths"])))
    if k in ("task", "moment"):
        return ".claude/lore/LORE.md (lore shows it at the right moment)"
    return "CLAUDE.md"


def _clear_cue(root: str) -> None:
    st = store.load_state(root)
    cue = st.get("last_cue")
    if cue and cue.get("pending"):
        cue["pending"] = False
        cue["recorded"] = True
        store.save_state(root, st)


def retire(root: str, entry_id: str, reason: str, by: str = "the user") -> Result:
    with store.locked(root):
        ledger = store.load_ledger(root)
        e = store.find(ledger, entry_id)
        if not e:
            return Result(NOTFOUND, "lore: no note %s." % entry_id)
        if not model.is_live(e):
            return Result(OK, "lore: %s is already %s." % (e["id"], e["status"]))
        e["status"], e["status_reason"] = "retired", reason or "retired by %s" % by
        model.add_history(e, "ended: %s" % e["status_reason"])
        render.render(root, ledger)
        store.save_ledger(root, ledger)
    return Result(OK, "lore: ended %s (%s). It no longer shows up; its history stays in .claude/lore/LORE.md." % (e["id"], e["status_reason"]), e)


def update(root: str, entry_id: str, o: Dict[str, Any]) -> Result:
    with store.locked(root):
        ledger = store.load_ledger(root)
        e = store.find(ledger, entry_id)
        if not e:
            return Result(NOTFOUND, "lore: no note %s." % entry_id)
        changes = []
        for f in ("text", "why", "who"):
            v = o.get(f)
            if v:
                kinds = secrets.find(v, root)
                if kinds:
                    return Result(SECRET, "lore: refused: --%s looks like it contains %s." % (f, ", ".join(kinds)))
                if f == "who":
                    v = resolve_who(root, v)
                changes.append("%s: %s → %s" % (f, model.short(e.get(f, ""), 60), model.short(v, 60)))
                e[f] = model.clean_sentence(v)
        if o.get("paths") is not None:
            e["scope"]["paths"] = o["paths"]
            changes.append("applies: %s" % model.applies_text(e))
        if o.get("tasks") is not None:
            e["scope"]["tasks"] = o["tasks"]
        if o.get("until"):
            try:
                cs = [conditions.parse(u) for u in o["until"]]
            except ValueError as err:
                return Result(USAGE, "lore: --until %s" % err)
            for c in cs:
                conditions.snapshot(root, c)
            e["until"] = cs
            changes.append("until: %s" % model.until_text(e))
        if "text" in o and o.get("text"):
            e["anchors"] = anchors.extract(root, e["text"])
        if e["status"] == "suspect":
            e["status"], e["status_reason"] = "active", ""
            changes.append("checked and confirmed")
        model.add_history(e, "; ".join(changes) or "confirmed")
        render.render(root, ledger)
        store.save_ledger(root, ledger)
    return Result(OK, "lore: updated %s (%s)." % (e["id"], "; ".join(changes) or "confirmed"), e)


def move_line(root: str, ref: str, globs: List[str], why: str = "", who: str = "") -> Result:
    """Move a hand-written line out of root CLAUDE.md into a folder rules file, word for word.

    The line stays the user's own text (it is not turned into a lore note with an invented reason);
    lore only logs the move in LORE.md. With an explicit --why it becomes a lore note instead."""
    try:
        f, n = instructions.parse_ref(ref)
        hl = [h for h in instructions.lines_of(root, f) if h["line"] == n]
    except (ValueError, OSError):
        hl = []
    if not hl:
        return Result(NOTFOUND, "lore: %s is not an instruction line." % ref)
    h = hl[0]
    if why:
        return add(root, {"text": h["text"], "why": why, "who": who, "paths": globs, "kind": "rule", "replaces_line": ref,
                          "source_type": "agents_md" if f.endswith("AGENTS.md") else "claude_md", "distinct": True})
    slug = render.slug_for(tuple(sorted(globs)))
    rules_dir = os.path.join(root, ".claude", "rules")
    target = os.path.join(rules_dir, slug + ".md")
    header = "---\npaths:\n" + "".join('  - "%s"\n' % g for g in sorted(globs)) + "---\n"
    existing = store.read_text(target)
    if existing and not existing.startswith(header):
        target = os.path.join(rules_dir, slug + "-rules.md")
        existing = store.read_text(target)
    raw = h["raw"].strip()
    if not raw.startswith(("-", "*")):
        raw = "- " + raw
    if existing:
        body = existing.rstrip("\n") + "\n" + raw + "\n"
    else:
        body = header + "# %s (moved here from %s by lore, so it loads only there)\n\n%s\n" % (", ".join(globs), f, raw)
    with store.locked(root):
        ledger = store.load_ledger(root)
        store.write_text(target, body)
        instructions.replace_line(root, f, n, None, expect=h["text"])
        rel_target = paths.rel(root, target)
        ledger.setdefault("line_fixes", []).append(
            {"when": model.now_iso(), "ref": ref, "old": h["raw"].strip(), "new": "moved to %s (loads only for %s)" % (rel_target, ", ".join(globs)),
             "evidence": "it only concerns %s" % ", ".join(globs)}
        )
        render.render(root, ledger)
        store.save_ledger(root, ledger)
    return Result(OK, "lore: moved %s word for word into %s; it now loads only for %s." % (ref, rel_target, ", ".join(globs)), {"id": rel_target})


def blame_line(root: str, rel_file: str, n: int) -> Dict[str, str]:
    out = paths.git(["blame", "-L", "%d,%d" % (n, n), "--porcelain", "--", rel_file], cwd=root) or ""
    info: Dict[str, str] = {}
    for line in out.splitlines():
        if line.startswith("author ") and "not committed" not in line.lower():
            info["who"] = line[7:].strip()
        elif line.startswith("author-time "):
            import datetime as _dt

            info["when"] = _dt.datetime.fromtimestamp(int(line.split()[1]), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif re.match(r"^[0-9a-f]{40} ", line) and "commit" not in info:
            sha = line.split()[0]
            if not sha.startswith("0000000"):
                info["commit"] = sha[:7]
    return info


# ---------------------------------------------------------------- refresh


def repo_fingerprint(root: str) -> str:
    """One cheap git call that changes whenever HEAD, a branch or a tag moves."""
    out = paths.git(["for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/remotes", "refs/tags"], cwd=root)
    head = paths.git(["rev-parse", "HEAD"], cwd=root)
    if out is None or head is None:
        return ""
    return hashlib.sha1((head + "\n" + out + "\n" + str(model.today())).encode()).hexdigest()


def worktree_fingerprint(root: str) -> str:
    """Changes when HEAD or any file in the working tree changes (tracked or untracked)."""
    head = paths.git(["rev-parse", "HEAD"], cwd=root)
    st = paths.git(["status", "--porcelain", "-uall"], cwd=root, timeout=10)
    if head is None or st is None:
        return ""
    return hashlib.sha1((head + "\n" + st).encode()).hexdigest()


def audit_hash(root: str) -> str:
    h = hashlib.sha1()
    h.update((paths.git(["rev-parse", "HEAD"], cwd=root) or "").encode())
    h.update((paths.git(["status", "--porcelain"], cwd=root) or "").encode())
    for f in instructions.instruction_files(root):
        h.update(f.encode())
        h.update(store.read_text(os.path.join(root, f)).encode("utf-8", "ignore"))
    return h.hexdigest()


def _apply_fix_to_text(text: str, old: str, new: str) -> str:
    if old in text:
        return text.replace(old, new)
    o2 = old.rstrip("/")
    return text.replace(o2, new.rstrip("/")) if o2 and o2 in text else text


def fold_relevance(root: str, ledger: Dict[str, Any]) -> bool:
    """Copy 'this note mattered at …' marks from session state into the ledger."""
    import datetime as _dt

    st = store.load_state(root)
    rel = st.get("relevant") or {}
    changed = False
    for e in ledger["entries"]:
        ts = rel.get(e.get("id"))
        if ts:
            iso = _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if (e.get("last_relevant") or "") < iso:
                e["last_relevant"] = iso
                changed = True
    if rel:
        st["relevant"] = {}
        store.save_state(root, st)
    return changed


UNUSED_DAYS = 30


def unused(ledger: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Scoped notes (folder, task, moment) that have not mattered for UNUSED_DAYS days."""
    import datetime as _dt

    today = model.today()
    out = []
    for e in ledger["entries"]:
        if not model.is_live(e) or model.placement_kind(e) not in ("paths", "task", "moment"):
            continue
        last = (e.get("last_relevant") or e.get("when") or "")[:10]
        try:
            age = (today - _dt.date.fromisoformat(last)).days
        except ValueError:
            continue
        if age >= UNUSED_DAYS:
            out.append(dict(e, _age=age))
    return out


def run_checks(root: str, ledger: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Notes backed by a code check: which ones the code breaks right now, and where."""
    out = []
    for e in ledger["entries"]:
        if not model.is_live(e):
            continue
        for c in e.get("checks") or []:
            holds, _ = conditions.evaluate(root, c)
            if holds is False:
                where = ""
                if c["kind"] == "text_absent":
                    where = conditions._text_search(root, c["arg"]) or ""
                out.append({"entry": e, "check": c, "where": where})
    return out


def refresh(root: str, full: bool = True) -> Dict[str, List[Any]]:
    """Check end conditions and anchors. Retires, repairs or flags notes; reports hand-written
    lines that went stale or sit in the wrong place. Safe to call often."""
    rep: Dict[str, List[Any]] = {"retired": [], "suspect": [], "repaired": [], "stale_lines": [], "wrong_folder": [], "adopted": [],
                                 "check_failed": [], "line_fixed": [], "moved": []}
    st = store.load_state(root)
    fp = repo_fingerprint(root)
    # Git conditions are re-checked only when a branch, tag or HEAD moved (or the day changed).
    # Text searches never run on the quick path, and at session start only when the tree changed.
    skip_git = bool(fp) and st.get("cond_fp") == fp
    wt_fp = worktree_fingerprint(root) if full else ""
    skip_text = (not full) or (bool(wt_fp) and st.get("text_fp") == wt_fp)
    with store.locked(root):
        ledger = store.load_ledger(root)
        dirty = fold_relevance(root, ledger) if full else False
        if ledger.get("_merged"):
            dirty = True  # notes from two branches were merged: save and re-render now
        for e in ledger["entries"]:
            if not model.is_live(e):
                continue
            for c in e.get("until") or []:
                k = c.get("kind")
                if k == "manual":
                    continue
                if skip_text and k in ("text_present", "text_absent"):
                    continue
                if skip_git and k in ("branch_merged", "tag", "version_gte"):
                    continue
                met, ev = conditions.evaluate(root, c)
                if met:
                    e["status"], e["status_reason"] = "retired", "ended: %s" % ev
                    model.add_history(e, "ended automatically: %s" % ev)
                    rep["retired"].append(e)
                    dirty = True
                    break
                if met is None and e["status"] != "suspect":
                    e["status"], e["status_reason"] = "suspect", ev
                    model.add_history(e, "flagged: %s" % ev)
                    rep["suspect"].append(e)
                    dirty = True
            if not model.is_live(e) or not full:
                continue
            broken = [a for a in e.get("anchors") or [] if not anchors.check(root, a)]
            for a in broken:
                fix = anchors.repair(root, a)
                if fix:
                    old_text = e["text"]
                    e["text"] = _apply_fix_to_text(e["text"], fix["old"], fix["new"])
                    a["value"] = a["value"].replace(fix["old"], fix["new"]) if fix["old"] in a["value"] else fix["new"]
                    model.add_history(e, "updated `%s` → `%s` (%s); was: %s" % (fix["old"], fix["new"], fix["evidence"], model.short(old_text, 100)))
                    rep["repaired"].append({"entry": e, "fix": fix})
                    dirty = True
                elif e["status"] != "suspect":
                    e["status"] = "suspect"
                    e["status_reason"] = "mentions `%s`, which no longer exists" % a["value"]
                    model.add_history(e, "flagged: " + e["status_reason"])
                    rep["suspect"].append(e)
                    dirty = True
            if e["status"] == "suspect" and not broken and "no longer exists" in (e.get("status_reason") or ""):
                e["status"], e["status_reason"] = "active", ""
                dirty = True
        if full:
            try:
                from . import enforce

                adopted = enforce.adopt_lines(root, ledger)
                if adopted:
                    rep["adopted"] = adopted
                    dirty = True
            except ImportError:
                pass
        if dirty:
            render.render(root, ledger)
            store.save_ledger(root, ledger)
    if fp or wt_fp:
        st = store.load_state(root)
        if fp:
            st["cond_fp"] = fp
        if wt_fp:
            st["text_fp"] = wt_fp
        store.save_state(root, st)
    if full:
        h = audit_hash(root)
        cached = (store.load_state(root).get("audit") or {})
        if cached.get("hash") == h:
            stale, wrong = cached.get("stale", []), cached.get("wrong", [])
        else:
            stale, wrong = audit_lines(root)
            st = store.load_state(root)
            st["audit"] = {"hash": h, "stale": stale, "wrong": wrong}
            store.save_state(root, st)
        rep["line_fixed"], rep["moved"] = [], []
        # A git-verified move is a fact, not a guess: fix the hand-written line in place.
        for item in stale:
            if item.get("fix") and fix_line(root, item):
                rep["line_fixed"].append(item)
        rep["stale_lines"] = [i for i in stale if i not in rep["line_fixed"]]
        # A line that plainly starts "In `dir/`, ..." belongs to that folder: move it there.
        for w in wrong:
            if STRICT_PLACE.match(w["text"]) and os.path.isdir(os.path.join(root, w["dir"])):
                r = move_line(root, w["ref"], [w["dir"] + "/**"])
                if r.code == OK:
                    rep["moved"].append(dict(w, id=r.entry["id"]))
        rep["wrong_folder"] = [w for w in wrong if w["ref"] not in {m["ref"] for m in rep["moved"]}]
        rep["check_failed"] = run_checks(root, store.load_ledger(root))
    return rep


STRICT_PLACE = re.compile(r"^(?:In|Inside|Under|Within|For files in)\s+`?[\w./-]+/?`?\s*[,:]", re.I)


def fix_line(root: str, item: Dict[str, Any]) -> bool:
    """Apply a git-verified rename to a hand-written instruction line, and log it."""
    f, n = instructions.parse_ref(item["ref"])
    fix = item["fix"]
    lines = store.read_text(os.path.join(root, f)).splitlines()
    if not (0 < n <= len(lines)) or item["text"] not in lines[n - 1]:
        return False
    old_raw = lines[n - 1]
    new_raw = _apply_fix_to_text(old_raw, fix["old"], fix["new"])
    if new_raw == old_raw:
        return False
    instructions.replace_line(root, f, n, new_raw, expect=item["text"])
    with store.locked(root):
        ledger = store.load_ledger(root)
        ledger.setdefault("line_fixes", []).append(
            {"when": model.now_iso(), "ref": item["ref"], "old": old_raw.strip(), "new": new_raw.strip(), "evidence": fix["evidence"]}
        )
        render.render(root, ledger)
        store.save_ledger(root, ledger)
    return True


def audit_lines(root: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    stale, wrong = [], []
    for h in instructions.all_lines(root):
        for a in _line_anchors(root, h["text"]):
            if anchors.check(root, a):
                continue
            fix = anchors.repair(root, a)
            if not fix and not _existed(root, a):
                continue  # never existed: maybe a file the rule says to create
            if not fix and a["kind"] == "script" and not _existed(root, a):
                continue
            item = {"ref": "%s:%d" % (h["file"], h["line"]), "text": h["text"], "anchor": a["value"], "fix": fix}
            if fix:
                new = _apply_fix_to_text(h["text"], fix["old"], fix["new"])
                item["command"] = 'lore replace-line %s --text "%s" --why "%s" --expect "%s"' % (
                    item["ref"],
                    new.replace('"', "'"),
                    fix["evidence"].replace('"', "'"),
                    model.short(h["text"], 40).rstrip("…").replace('"', "'"),
                )
            stale.append(item)
        if h["file"] in ("CLAUDE.md", "AGENTS.md") and not h["paths"]:
            dirs = set()
            for a in anchors.extract(root, h["text"]):
                if a["kind"] == "path" and "/" in a["value"].strip("/") or (a["kind"] == "path" and os.path.isdir(os.path.join(root, a["value"]))):
                    dirs.add(a["value"].strip("/").split("/")[0])
            # Only a line about a folder itself ("In `migrations/`, …"), not one that names a file inside a
            # folder ("Settings live in `config/settings.yaml`" is a project-wide fact).
            if len(dirs) == 1 and re.search(r"\b(?:in|inside|under|within)\s+`?%s/?`?(?![\w./-])" % re.escape(next(iter(dirs))), h["text"], re.I):
                d = next(iter(dirs))
                wrong.append({"ref": "%s:%d" % (h["file"], h["line"]), "text": h["text"], "dir": d, "command": "lore move-line %s:%d --paths '%s/**'" % (h["file"], h["line"], d)})
    return stale, wrong


KNOWN_EXT = set(
    "py js ts tsx jsx mjs cjs json yaml yml toml md txt cfg ini sh bash zsh rb go rs java kt kts cs php sql html css scss "
    "env lock xml gradle vue svelte swift c h cpp hpp proto graphql tf dockerfile mk csv".split()
)


def _existed(root: str, a: Dict[str, str]) -> bool:
    """Did this anchor ever exist in git history? Only then is it fair to call it stale."""
    k, v = a.get("kind"), a.get("value", "")
    if k == "path":
        return bool(paths.git(["log", "--all", "-1", "--format=%h", "--", v.rstrip("/")], cwd=root))
    if k == "symbol":
        f = v.partition("#")[0]
        return bool(paths.git(["log", "--all", "-1", "--format=%h", "--", f], cwd=root))
    if k == "script":
        f, _, name = v.partition("#")
        out = paths.git(["log", "--all", "-p", "-n", "30", "--format=", "--", f], cwd=root) or ""
        return bool(re.search(r'"%s"\s*:|^[+-]?%s\s*:' % (re.escape(name), re.escape(name)), out, re.M))
    return False


def _line_anchors(root: str, text: str) -> List[Dict[str, str]]:
    """Anchors a hand-written line claims, including ones that no longer exist (backticked paths)."""
    out = []
    tokens = []
    for b in anchors.BACKTICK.findall(text):
        b = b.strip()
        if " " in b:
            # a command like `node scripts/seed.mjs`: check the path-looking words in it
            tokens.extend(w.strip("'\"") for w in b.split()[1:] if "/" in w and not w.startswith(("-", "http", "$")))
        else:
            tokens.append(b)
    for b in tokens:
        if b.startswith(("http", "-", "$")):
            continue
        if "#" in b and "/" in b:
            out.append({"kind": "symbol", "value": b})
        else:
            ext = b.rsplit(".", 1)[-1].lower() if "." in b.split("/")[-1] else ""
            if ("/" in b.strip("/") and (not ext or ext in KNOWN_EXT)) or ext in KNOWN_EXT:
                if re.match(r"^[\w./-]+$", b) and not re.match(r"^\d", b):
                    out.append({"kind": "path", "value": b[2:] if b.startswith("./") else b})
    for m in anchors.SCRIPT_CMD.finditer(text):
        npm, mk, jt = m.groups()
        if npm and npm not in anchors.NPM_BUILTINS and os.path.exists(os.path.join(root, "package.json")):
            out.append({"kind": "script", "value": "package.json#" + npm})
        if mk and os.path.exists(os.path.join(root, "Makefile")):
            out.append({"kind": "script", "value": "Makefile#" + mk})
    return out

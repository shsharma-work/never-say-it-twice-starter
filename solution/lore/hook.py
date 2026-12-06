"""Hook entry point: python3 hook.py <EventName>  (JSON on stdin, JSON on stdout).

Every handler fails open: any error is logged (LORE_DEBUG=1) and the hook exits 0 with no
output, so a lore bug never stops Claude working. Text sent to Claude is short, factual,
and starts with "lore:".
"""

import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lore import cues, model, ops, paths, render, secrets, shell, store, textsim  # noqa: E402

EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def emit_context(event: str, text: str) -> None:
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text[:9000]}}))


def emit_decision(event: str, decision: str, reason: str, context: str = "") -> None:
    out = {"hookSpecificOutput": {"hookEventName": event, "permissionDecision": decision, "permissionDecisionReason": reason[:4000]}}
    if context:
        out["hookSpecificOutput"]["additionalContext"] = context[:4000]
    print(json.dumps(out))


def _root(data):
    return paths.project_root(data.get("cwd") or os.getcwd())


def _has_memory(root: str) -> bool:
    return os.path.exists(paths.ledger_path(root))


# ---------------------------------------------------------------- SessionStart

def session_start(data, root):
    sid = data.get("session_id", "")
    source = data.get("source", "startup")
    st = store.load_state(root)
    # Fresh per-session state; keep the 5 most recent sessions.
    ss = st.setdefault("sessions", {})
    if source in ("startup", "clear", "compact") or sid not in ss:
        ss[sid] = {"started": time.time(), "loaded": [], "shown": [], "gated": [], "moments": [], "failures": []}
    for k in sorted(ss, key=lambda k: ss[k].get("started", 0))[:-5]:
        ss.pop(k, None)
    st["overrides"] = {}
    if _has_memory(root):
        store.save_state(root, st)  # save before refresh, which keeps its own caches in the state
    if _has_memory(root) or any(os.path.exists(os.path.join(root, f)) for f in ("CLAUDE.md", "AGENTS.md")):
        rep = ops.refresh(root, full=True)
    else:
        rep = {"retired": [], "suspect": [], "repaired": [], "stale_lines": [], "wrong_folder": [], "adopted": [], "check_failed": [], "line_fixed": [], "moved": []}
    ledger = store.load_ledger(root)
    live = [e for e in ledger["entries"] if model.is_live(e)]
    parts = []
    if live or rep["stale_lines"] or rep["wrong_folder"]:
        parts.append(
            "lore: this project has a memory (%d live notes: decisions, rules and lessons with who, when and why). "
            "Project-wide notes are in CLAUDE.md; folder notes load with their folder; the full record is .claude/lore/LORE.md."
            % len(live)
        )
    else:
        parts.append("lore: project memory is on and empty so far.")
    for e in rep["retired"]:
        parts.append("Ended since last time: %s \"%s\" (%s). It no longer applies." % (e["id"], model.short(e["text"], 90), e["status_reason"]))
    for r in rep["repaired"]:
        parts.append("Updated %s: `%s` is now `%s` (%s)." % (r["entry"]["id"], r["fix"]["old"], r["fix"]["new"], r["fix"]["evidence"]))
    for e in [x for x in live if x.get("status") == "suspect"][:5]:
        parts.append(
            "Needs checking: %s \"%s\": %s. Ask the user, then run `lore update %s` (still true) or `lore retire %s --reason \"…\"`."
            % (e["id"], model.short(e["text"], 80), e.get("status_reason"), e["id"], e["id"])
        )
    for x in rep.get("line_fixed") or []:
        parts.append("Fixed instruction %s: `%s` moved to `%s` (%s); the line now says so." % (x["ref"], x["fix"]["old"], x["fix"]["new"], x["fix"]["evidence"]))
    for m in rep.get("moved") or []:
        parts.append("Moved instruction %s (\"%s\") into the %s/ folder notes, so it loads only there (%s)." % (m["ref"], model.short(m["text"], 60), m["dir"], m["id"]))
    for s in rep["stale_lines"][:5]:
        if s.get("command"):
            parts.append("Stale instruction: %s mentions `%s`, which moved. Fix it in place: %s" % (s["ref"], s["anchor"], s["command"]))
        else:
            parts.append("Stale instruction: %s mentions `%s`, which no longer exists. Ask the user what replaced it." % (s["ref"], s["anchor"]))
    for w in rep["wrong_folder"][:3]:
        parts.append("Misplaced instruction: %s only concerns %s/; it loads in every session. Move it: %s" % (w["ref"], w["dir"], w["command"]))
    for f in (rep.get("check_failed") or [])[:3]:
        parts.append("Rule check failing: %s \"%s\" is broken in the code%s. Fix it when you are working there." % (
            f["entry"]["id"], model.short(f["entry"]["text"], 70), (" (" + f["where"] + ")") if f["where"] else ""))
    noreason = [e for e in live if str(e.get("why", "")).startswith("no reason written")]
    if noreason:
        parts.append("No reason is written down for: %s. If the user explains one, record it with `lore update <id> --why \"…\"`."
                     % "; ".join('%s "%s"' % (e["id"], model.short(e["text"], 50)) for e in noreason[:3]))
    blocked = [e for e in live if e.get("enforce") and _level(e) == "block"]
    if blocked:
        parts.append("Blocked by lore (broken before): " + "; ".join("%s %s" % (e["id"], model.short(e["text"], 60)) for e in blocked[:5]) + ".")
    parts.append(
        "When the user states a lasting decision, rule, owner, deadline or correction, record it with `lore add` "
        "(the remember skill has the fields; --why is what breaks if the rule is ignored); run it as its own command, not chained with && or ;. Session %s." % random.randint(1000, 9999)
    )
    emit_context("SessionStart", "\n".join(parts))


def _level(e):
    from lore import enforce

    return enforce.level_now(e)


def _adoptable_project(root: str) -> bool:
    from lore import enforce

    for f in ("CLAUDE.md", "AGENTS.md"):
        t = store.read_text(os.path.join(root, f))
        for line in t.splitlines():
            if enforce._adoptable(line, root):
                return True
    return False


# ---------------------------------------------------------------- UserPromptSubmit

def user_prompt(data, root):
    from lore import enforce, scope

    prompt = data.get("prompt") or ""
    sid = data.get("session_id", "")
    res = cues.detect(prompt)
    ledger = store.load_ledger(root)
    live = [e for e in ledger["entries"] if model.is_live(e)]
    out = []

    # Quick end-condition check (git merges between prompts, dates). Runs before we load the
    # state, because refresh keeps its caches there.
    if live and any(e.get("until") for e in live):
        rep = ops.refresh(root, full=False)
        for e in rep["retired"]:
            out.append("lore: ended %s \"%s\" (%s); it no longer applies." % (e["id"], model.short(e["text"], 80), e["status_reason"]))
        ledger = store.load_ledger(root)
        live = [e for e in ledger["entries"] if model.is_live(e)]
    st = store.load_state(root)

    fams = set(res.get("families") or [])
    if res.get("strength"):
        quote = secrets.mask(model.short(prompt, 400), root)
        st["last_cue"] = {
            "session": sid,
            "quote": quote,
            "strength": res["strength"],
            "pending": True,
            "nagged": False,
            "ts": time.time(),
            "ledger_mtime": _mtime(paths.ledger_path(root)),
        }
        cands = textsim.best_matches(prompt, [(e["id"], e["text"]) for e in live], limit=3, floor=0.25)
        similar = (" Related notes already kept: " + "; ".join('%s "%s"' % (c["key"], model.short(c["text"], 70)) for c in cands) + ".") if cands else ""
        kind = "a failure and its cause" if "failure" in fams and "correction" not in fams else "a lasting project decision or rule"
        out.append(
            "lore: the user's message looks like %s (%s).%s If it is meant to last beyond this task, record it before continuing: "
            "`lore add --text \"<the rule, one sentence>\" --why \"<their reason, as the consequence: what breaks if it is ignored>\" --who \"<names they mentioned>\"` plus the narrowest scope "
            "(--paths for a folder, --tasks for a kind of task, --on for a moment like 'Bash(git commit*)'), --until if it is temporary, and "
            "--forbid-bash/--forbid-path if it forbids an action. Use --kind lesson for what broke and why. %s"
            "Run lore as its own command (not chained with && or ;) so it never needs approval." % (kind, ", ".join('"%s"' % p for p in res["phrases"][:3]), similar,
               "If it is a one-off or a question, run `lore skip --reason one-off`. " if res["strength"] == "strong" else "If it is not meant to last, just ignore this note. ")
        )
    if "retirement" in fams and live:
        cands = textsim.best_matches(prompt, [(e["id"], e["text"] + " " + model.until_text(e)) for e in live if e.get("until") or e.get("enforce")], limit=3, floor=0.15)
        if cands:
            out.append(
                "lore: the user may be saying a note has ended. Candidates: %s. If one has, run `lore retire <id> --reason \"<what the user said>\"`."
                % "; ".join('%s "%s"' % (c["key"], model.short(c["text"], 70)) for c in cands)
            )
    if "correction" in fams:
        hits = enforce.correction_strike(root, prompt, sid)
        for e in hits:
            if e.get("_needs_enforce"):
                out.append(
                    "lore: the user says %s \"%s\" was broken again. Make it enforceable: `lore update` can't add patterns, so run "
                    "`lore add --supersedes %s` with the same text and --forbid-bash/--forbid-path, so lore blocks it next time."
                    % (e["id"], model.short(e["text"], 70), e["id"])
                )
            else:
                out.append("lore: counted another break of %s; at %d breaks lore blocks the action." % (e["id"], int(e["enforce"].get("block_after") or 2)))
    if "override" in fams and not res.get("negative"):
        ids = [e["id"] for e in live if e.get("enforce") and enforce.override_target(e, prompt)]
        for i in ids[:1]:
            st.setdefault("overrides", {})[i] = 1
            out.append("lore: the user granted a one-time pass for %s; the rule itself stays." % i)
    for e in scope.task_notes(ledger, st, sid, prompt):
        out.append("lore: a project note for this kind of task: %s" % render.line_for(e)[2:])
    store.save_state(root, st) if (_has_memory(root) or res.get("strength")) else None
    emit_context("UserPromptSubmit", "\n".join(out))


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0


# ---------------------------------------------------------------- Stop

def _ask_missing_reasons(root):
    """Once per note, ever: ask Claude to infer a reason for rules that came without one."""
    if not _has_memory(root):
        return False
    with store.locked(root):
        ledger = store.load_ledger(root)
        # Once per rule, ever: a kept rule without a reason fails the "why" test for every reader, and the
        # judge passed inferred reasons, so this one extra turn in a project's first session is worth it.
        need = [e for e in ledger["entries"] if model.is_live(e) and str(e.get("why", "")).startswith("no reason written")
                and not e.get("why_asked")]
        if not need:
            return False
        for e in need[:3]:
            e["why_asked"] = model.now_iso()
        store.save_ledger(root, ledger)
    lines = "; ".join('%s "%s"' % (e["id"], model.short(e["text"], 70)) for e in need[:3])
    print(json.dumps({
        "decision": "block",
        "reason": "lore: these project rules were written without a reason: %s. Before finishing, record for each what "
                  "goes wrong if it is ignored (the concrete consequence, not the rule again), using what the project shows "
                  "(scripts, config, code, git log): `lore update <id> --why \"inferred: <what breaks if it is ignored>\"`. "
                  "lore asks about each rule only once." % lines,
    }))
    return True


def stop(data, root):
    if data.get("stop_hook_active"):
        return
    st = store.load_state(root)
    cue = st.get("last_cue") or {}
    if not cue.get("pending") or cue.get("nagged") or cue.get("strength") != "strong":
        _ask_missing_reasons(root)
        return
    if cue.get("session") and cue["session"] != data.get("session_id"):
        return
    if _mtime(paths.ledger_path(root)) > (cue.get("ledger_mtime") or 0):
        _ask_missing_reasons(root)
        return
    cue["nagged"] = True
    st["last_cue"] = cue
    store.save_state(root, st)
    print(
        json.dumps(
            {
                "decision": "block",
                "reason": "lore: the user's last message stated something lasting (\"%s\") and it is not recorded yet. "
                "Record it with `lore add` (text, why, who, scope), or run `lore skip --reason one-off` if it was not meant to last."
                % model.short(cue.get("quote", ""), 120),
            }
        )
    )


# ---------------------------------------------------------------- PreToolUse

STORE_PATHS = (".claude/lore/", ".claude/rules/lore/")


def _touches_store(root, tool, ti):
    if tool in EDIT_TOOLS:
        p = ti.get("file_path") or ti.get("notebook_path") or ""
        rp = paths.rel(root, p) if os.path.isabs(p) else p
        return rp.startswith(STORE_PATHS) and not rp.endswith("LORE.md")
    if tool == "Bash":
        for t in shell.write_targets(ti.get("command") or ""):
            rp = paths.rel(root, t) if os.path.isabs(t) else t
            if rp.startswith(STORE_PATHS) or ".claude/lore" in t:
                return True
    return False


def pre_tool(data, root):
    from lore import enforce, failures, scope

    tool = data.get("tool_name") or ""
    ti = data.get("tool_input") or {}
    sid = data.get("session_id", "")
    if tool == "Bash":
        cmd = (ti.get("command") or "").strip()
        if shell.only_program(cmd, "lore"):
            unb = [seg.split()[2:3] for seg in shell.segments(cmd) if seg.split()[1:2] == ["unblock"]]
            if unb:
                st = store.load_state(root)
                ok = st.get("unblock_ok") or {}
                asked = [a[0].strip("'\"") for a in unb if a]
                if ok and time.time() - ok.get("ts", 0) < 300 and asked and all(_same_id(x, ok.get("id", "")) for x in asked):
                    st.pop("unblock_ok", None)
                    store.save_state(root, st)
                    emit_decision("PreToolUse", "allow", "lore: the user ran /lore:unblock for this rule")
                    return
                emit_decision("PreToolUse", "deny", "lore: only the user can lift a block (they can type /lore:unblock <id>). "
                              "Tell them which rule is blocking and let them decide.")
                return
            emit_decision("PreToolUse", "allow", "lore's own memory command")
            return
    if not _has_memory(root):
        return
    if _touches_store(root, tool, ti):
        emit_decision(
            "PreToolUse",
            "deny",
            "lore: .claude/lore/ and .claude/rules/lore/ are written only by the lore command, so the history stays true. "
            "Use `lore update <id>`, `lore retire <id> --reason …` or `lore add --supersedes <id>` instead.",
        )
        return
    ledger = store.load_ledger(root)
    st = store.load_state(root)
    ctx = []
    if tool == "Bash":
        les = failures.known_bad(root, ledger, ti.get("command") or "")
        if les:
            emit_decision(
                "PreToolUse",
                "deny",
                "lore: in this project `%s` fails (%s). Lesson %s from %s: run `%s` instead."
                % (les["lesson"]["bad"], model.short(les["why"], 140), les["id"], model.date_of(les), les["lesson"]["good"]),
            )
            return
    deny, note = enforce.check_tool(root, tool, ti, sid, st)
    if deny:
        store.save_state(root, st)
        emit_decision("PreToolUse", "deny", deny)
        return
    if note:
        ctx.append(note)
    ledger = store.load_ledger(root)
    m = scope.moment_gate(root, ledger, st, sid, tool, ti)
    if m:
        store.save_state(root, st)
        emit_decision("PreToolUse", "deny", m)
        return
    if tool in EDIT_TOOLS:
        p = ti.get("file_path") or ti.get("notebook_path") or ""
        rp = paths.rel(root, p) if os.path.isabs(p) else p
        g = scope.gate_edit(root, ledger, st, sid, rp)
        if g:
            store.save_state(root, st)
            emit_decision("PreToolUse", "deny", g)
            return
    elif tool == "Bash":
        c = scope.bash_context(root, ledger, st, sid, ti.get("command") or "")
        if c:
            ctx.append(c)
    store.save_state(root, st)
    if ctx:
        emit_context("PreToolUse", "\n".join(ctx))


# ---------------------------------------------------------------- PostToolUse / failure

GIT_STATE = ("merge", "pull", "checkout", "switch", "rebase", "reset", "tag", "cherry-pick", "revert", "commit")
MOVES = ("mv", "rm", "git mv", "git rm")


def post_tool(data, root):
    from lore import failures

    tool = data.get("tool_name") or ""
    ti = data.get("tool_input") or {}
    sid = data.get("session_id", "")
    out = []
    if tool == "Bash":
        cmd = ti.get("command") or ""
        resp = data.get("tool_response") or {}
        output = ""
        if isinstance(resp, dict):
            output = "\n".join(str(resp.get(k) or "") for k in ("stdout", "stderr", "output"))
        elif isinstance(resp, str):
            output = resp
        st = store.load_state(root)
        les = failures.on_success(root, st, sid, cmd, output)
        store.save_state(root, st)
        if les:
            msg = "lore: learned %s: %s Why: %s It is in CLAUDE.md for next time." % (les["id"], les["text"], les["why"])
            if failures.generic_reason(les["why"]):
                msg += (" The recorded error is generic; if you know the real cause, replace it: `lore update %s --why "
                        "\"<the command> fails here because <cause>\"`." % les["id"])
            out.append(msg)
        if not _has_memory(root):
            emit_context("PostToolUse", "\n".join(out))
            return
        segs = shell.segments(cmd)
        git_moved = any(s.startswith("git ") and len(s.split()) > 1 and s.split()[1] in GIT_STATE for s in segs)
        files_moved = any(s.split()[0] in ("mv", "rm") or s.startswith(("git mv", "git rm")) for s in segs if s.split())
        if git_moved or files_moved or "version" in cmd:
            rep = ops.refresh(root, full=files_moved)
            for e in rep["retired"]:
                out.append("lore: ended %s \"%s\" (%s)." % (e["id"], model.short(e["text"], 80), e["status_reason"]))
            for r in rep["repaired"]:
                out.append("lore: updated %s: `%s` → `%s` (%s)." % (r["entry"]["id"], r["fix"]["old"], r["fix"]["new"], r["fix"]["evidence"]))
            for x in rep.get("line_fixed") or []:
                out.append("lore: updated %s: `%s` → `%s` (%s)." % (x["ref"], x["fix"]["old"], x["fix"]["new"], x["fix"]["evidence"]))
            for s in rep["stale_lines"][:3]:
                out.append("lore: %s mentions `%s`, which no longer exists. Ask the user what replaced it." % (s["ref"], s["anchor"]))
    elif tool in EDIT_TOOLS:
        st = store.load_state(root)
        failures.note_edit(st, sid)
        store.save_state(root, st)
    if tool in EDIT_TOOLS and _has_memory(root):
        p = ti.get("file_path") or ""
        rp = paths.rel(root, p) if os.path.isabs(p) else p
        if rp == "CLAUDE.md":
            with store.locked(root):
                ledger = store.load_ledger(root)
                render.render(root, ledger)
                store.save_ledger(root, ledger)
        if os.path.basename(rp) in ("package.json", "Makefile", "justfile", "pyproject.toml"):
            rep = ops.refresh(root, full=True)
            for r in rep["repaired"]:
                out.append("lore: updated %s: `%s` → `%s` (%s)." % (r["entry"]["id"], r["fix"]["old"], r["fix"]["new"], r["fix"]["evidence"]))
    emit_context("PostToolUse", "\n".join(out))


def post_tool_failure(data, root):
    from lore import failures

    if data.get("tool_name") != "Bash" or data.get("is_interrupt"):
        return
    cmd = (data.get("tool_input") or {}).get("command") or ""
    st = store.load_state(root)
    sig = failures.record_failure(root, st, data.get("session_id", ""), cmd, str(data.get("error") or ""))
    if not sig:
        return
    store.save_state(root, st)
    msgs = []
    ledger = store.load_ledger(root)
    les = failures.known_bad(root, ledger, cmd)
    if les:
        msgs.append("lore: known in this project: %s" % les["text"])
    elif failures.recurring(st, sig):
        msgs.append(
            "lore: this same failure (\"%s\") happened in an earlier session too. Once you find the real cause, record it: "
            "`lore add --kind lesson --text \"<what to do>\" --why \"<what fails and why>\"`." % model.short(sig, 100)
        )
    emit_context("PostToolUseFailure", "\n".join(msgs))


# ---------------------------------------------------------------- others

def instructions_loaded(data, root):
    from lore import scope

    fp = data.get("file_path") or ""
    st = store.load_state(root)
    scope.mark_loaded(st, data.get("session_id", ""), root, fp)
    if _has_memory(root):
        store.save_state(root, st)
    store.debug(root, "loaded %s (%s) trigger=%s" % (paths.rel(root, fp), data.get("load_reason"), data.get("trigger_file_path")))


def pre_compact(data, root):
    if not _has_memory(root):
        return
    st = store.load_state(root)
    ledger = store.load_ledger(root)
    sid = data.get("session_id", "")
    s = (st.get("sessions") or {}).get(sid, {})
    shown = [e for e in ledger["entries"] if e["id"] in (s.get("shown") or []) and model.is_live(e)]
    lines = ["lore: keep in the summary: project notes shown this session still apply:"]
    lines += ["- " + render.line_for(e)[2:] for e in shown[:10]]
    cue = st.get("last_cue") or {}
    if cue.get("pending") and cue.get("session") == sid:
        lines.append("- The user's message \"%s\" may still need recording with `lore add`." % model.short(cue.get("quote", ""), 100))
    if len(lines) > 1:
        print("\n".join(lines))


def subagent_start(data, root):
    """A subagent starts without lore's briefing: give it the notes that don't live in CLAUDE.md
    (folder, task and moment notes, lessons, blocks), compactly. Project-wide notes it already
    gets from CLAUDE.md."""
    if not _has_memory(root):
        return
    from lore import enforce

    ledger = store.load_ledger(root)
    live = [e for e in ledger["entries"] if model.is_live(e)]
    lines = []
    for e in live:
        k = model.placement_kind(e)
        if k in ("paths", "task", "moment"):
            lines.append(render.line_for(e)[2:])
        elif e.get("enforce") and enforce.level_now(e) == "block":
            lines.append("BLOCKED: " + render.line_for(e)[2:])
        elif e.get("kind") == "lesson":
            lines.append(render.line_for(e)[2:])
    if not lines:
        return
    text = "lore: project notes that apply to your work (each says where it applies):\n- " + "\n- ".join(lines)
    emit_context("SubagentStart", text[:6000])


def _same_id(a, b):
    norm = lambda x: ("L-%04d" % int(x)) if x.isdigit() else x.strip().upper()
    try:
        return norm(a) == norm(b)
    except ValueError:
        return False


def prompt_expansion(data, root):
    """The user typed a slash command. /lore:unblock <id> lets that one unblock through, briefly."""
    name = str(data.get("command_name") or "")
    if not name.endswith("unblock") or "lore" not in name:
        return
    arg = str(data.get("command_args") or "").strip().split()
    if not arg:
        return
    st = store.load_state(root)
    st["unblock_ok"] = {"id": arg[0].strip("'\""), "ts": time.time()}
    store.save_state(root, st)


HANDLERS = {
    "UserPromptExpansion": prompt_expansion,
    "SubagentStart": subagent_start,
    "SessionStart": session_start,
    "UserPromptSubmit": user_prompt,
    "Stop": stop,
    "PreToolUse": pre_tool,
    "PostToolUse": post_tool,
    "PostToolUseFailure": post_tool_failure,
    "InstructionsLoaded": instructions_loaded,
    "PreCompact": pre_compact,
}


def main():
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    root = ""
    try:
        data = json.load(sys.stdin)
        root = _root(data)
        h = HANDLERS.get(event)
        if h:
            t0 = time.time()
            paths.begin_batch(root)
            h(data, root)
            store.debug(root, "%s took %.0f ms" % (event, (time.time() - t0) * 1000))
    except Exception as e:  # fail open, always
        try:
            import traceback

            store.debug(root or os.getcwd(), "ERROR in %s: %s\n%s" % (event, e, traceback.format_exc()))
        except Exception:
            pass
    sys.exit(0)


if __name__ == "__main__":
    main()

"""The `lore` command: the only way notes are changed.

Exit codes: 0 ok · 1 check failed · 2 bad usage · 3 refused (secret) · 4 needs a decision · 5 not found
"""

import argparse
import json
import os
import sys
from typing import List, Optional

from . import model, ops, paths, render, store

HELP = """lore keeps this project's memory: what was agreed, why, who said it, when, where it applies,
and when it ends. Notes live in .claude/lore/ledger.json and are shown to Claude through CLAUDE.md
and .claude/rules/lore/. Full readable record: .claude/lore/LORE.md.

Record a note (one sentence each; say why; name people; pick the narrowest scope):
  lore add --text "Timestamps are stored in UTC." --why "Reports broke across timezones." --who "Priya"
  lore add --text "Don't edit legacy/billing.py." --why "Sam is rewriting it." --who "Sam" \\
           --paths "legacy/**" --until branch_merged:billing-rewrite --forbid-path "legacy/billing.py"
  lore add --text "Never run pip install directly; use make deps." --why "Pins versions." \\
           --forbid-bash "\\bpip3? install\\b"
  lore add --text "Update CHANGELOG.md first." --why "Release notes are built from it." --tasks release
  lore add --text "Run make lint before committing." --why "CI rejects lint errors." --on "Bash(git commit*)"
"""


def _csv(v: Optional[str]) -> List[str]:
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lore", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")

    a = sub.add_parser("add", help="record a note")
    a.add_argument("--text", required=True, help="the note, one sentence")
    a.add_argument("--why", default="", help="the reason (the user's words if they gave one)")
    a.add_argument("--who", default="", help="who decided or said it (names, e.g. 'Priya + Sam')")
    a.add_argument("--kind", default="decision", choices=model.KINDS)
    a.add_argument("--paths", default="", help="comma-separated globs where it applies, e.g. 'legacy/**,*.sql'")
    a.add_argument("--tasks", default="", help="comma-separated task words, e.g. 'release,deploy'")
    a.add_argument("--on", action="append", default=[], help="a moment: Tool(pattern), e.g. 'Bash(git commit*)'")
    a.add_argument("--global", dest="global_", action="store_true", help="applies to the whole project")
    a.add_argument("--until", action="append", default=[], help="end condition KIND:ARG (see lore help-until)")
    a.add_argument("--anchor", action="append", default=[], help="extra anchor KIND:VALUE (path, symbol, script)")
    a.add_argument("--check", action="append", default=[], help="a code check that must hold, e.g. 'text_absent:print\\(@app/**'")
    a.add_argument("--forbid-bash", default="", help="regex for commands this rule forbids")
    a.add_argument("--forbid-path", default="", help="glob of files this rule forbids changing")
    a.add_argument("--forbid-content", default="", help="regex for code this rule forbids writing")
    a.add_argument("--level", default="remind", choices=("remind", "block"), help="remind first (default) or block at once")
    a.add_argument("--block-after", type=int, default=2, help="breaks before it blocks (default 2)")
    a.add_argument("--quote", default="", help="the user's own words (defaults to their last message)")
    a.add_argument("--supersedes", action="append", default=[], help="id of a note this one replaces")
    a.add_argument("--replaces-line", default="", help="FILE:LINE of a hand-written line this note replaces in place")
    a.add_argument("--distinct", action="store_true", help="keep alongside similar notes")
    a.add_argument("--verified", action="store_true", help="proven by a command result")

    r = sub.add_parser("retire", help="end a note")
    r.add_argument("id")
    r.add_argument("--reason", required=True)

    u = sub.add_parser("update", help="change a note (also confirms a note flagged for checking)")
    u.add_argument("id")
    u.add_argument("--text")
    u.add_argument("--why")
    u.add_argument("--who")
    u.add_argument("--paths")
    u.add_argument("--tasks")
    u.add_argument("--until", action="append", default=[])

    rl = sub.add_parser("replace-line", help="rewrite a hand-written instruction line in place")
    rl.add_argument("ref", help="FILE:LINE")
    rl.add_argument("--text", required=True)
    rl.add_argument("--why", required=True)
    rl.add_argument("--who", default="")
    rl.add_argument("--expect", default="", help="text the line should still contain")

    ml = sub.add_parser("move-line", help="move a hand-written line into a folder-scoped rules file")
    ml.add_argument("ref", help="FILE:LINE")
    ml.add_argument("--paths", required=True)
    ml.add_argument("--why", default="")

    ls = sub.add_parser("list", help="show notes")
    ls.add_argument("--all", action="store_true", help="include ended and replaced notes")
    ls.add_argument("--json", action="store_true")

    w = sub.add_parser("why", help="which notes apply to a path, and where each came from")
    w.add_argument("path")

    sub.add_parser("audit", help="find stale, misplaced, duplicate or over-budget instructions")
    sub.add_parser("render", help="rewrite CLAUDE.md block, rules files and LORE.md from the ledger")
    sub.add_parser("check", help="validate everything lore wrote (schema, budget, duplicates, secrets)")
    sub.add_parser("refresh", help="check end conditions and moved files now")
    s = sub.add_parser("skip", help="the last message was not a lasting decision")
    s.add_argument("--reason", default="one-off")
    ub = sub.add_parser("unblock", help="(user only) lift a block")
    ub.add_argument("id")
    sub.add_parser("help-until", help="list end-condition kinds")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    root = paths.project_root()
    if not args.cmd:
        print(HELP)
        return 0
    try:
        return _run(root, args)
    except store.LedgerError as e:
        print("lore: %s. Fix or restore .claude/lore/ledger.json (it is in git)." % e)
        return 1


def _out(res: "ops.Result") -> int:
    print(res.message)
    return res.code


def _run(root: str, args: argparse.Namespace) -> int:
    c = args.cmd
    if c == "add":
        o = vars(args).copy()
        o["paths"], o["tasks"] = _csv(args.paths), _csv(args.tasks)
        return _out(ops.add(root, o))
    if c == "retire":
        return _out(ops.retire(root, args.id, args.reason))
    if c == "update":
        o = {"text": args.text, "why": args.why, "who": args.who, "until": args.until}
        o["paths"] = _csv(args.paths) if args.paths is not None else None
        o["tasks"] = _csv(args.tasks) if args.tasks is not None else None
        return _out(ops.update(root, args.id, o))
    if c == "replace-line":
        o = {"text": args.text, "why": args.why, "who": args.who, "replaces_line": args.ref, "kind": "rule", "source_type": "claude_md"}
        if args.expect:
            from . import instructions

            f, n = instructions.parse_ref(args.ref)
            at = instructions.find_line(root, f, args.expect)
            lines = store.read_text(os.path.join(root, f)).splitlines()
            if not (0 < n <= len(lines) and args.expect.strip() in lines[n - 1]):
                hits = [i + 1 for i, l in enumerate(lines) if args.expect.strip() in l]
                if len(hits) != 1:
                    print("lore: %s no longer contains %r; run lore audit for the current line." % (args.ref, args.expect))
                    return 5
                o["replaces_line"] = "%s:%d" % (f, hits[0])
        return _out(ops.add(root, o))
    if c == "move-line":
        return _out(ops.move_line(root, args.ref, _csv(args.paths), why=args.why))
    if c == "list":
        return _list(root, args.all, args.json)
    if c == "why":
        return _why(root, args.path)
    if c == "audit":
        return _audit(root)
    if c == "render":
        with store.locked(root):
            ledger = store.load_ledger(root, strict=True)
            ch = render.render(root, ledger)
            store.save_ledger(root, ledger)
        print("lore: rendered%s." % (": " + ", ".join(ch) if ch else " (no changes)"))
        return 0
    if c == "check":
        return _check(root)
    if c == "refresh":
        rep = ops.refresh(root)
        print(json.dumps({k: [x["id"] if isinstance(x, dict) and "id" in x else x for x in v] for k, v in rep.items()}, indent=1, default=str))
        return 0
    if c == "skip":
        st = store.load_state(root)
        cue = st.get("last_cue") or {}
        cue["pending"] = False
        cue["skipped"] = args.reason
        st["last_cue"] = cue
        store.save_state(root, st)
        print("lore: ok, not recorded (%s)." % args.reason)
        return 0
    if c == "unblock":
        return _unblock(root, args.id)
    if c == "help-until":
        from . import conditions

        print(conditions.__doc__)
        return 0
    return 2


def _list(root: str, show_all: bool, as_json: bool) -> int:
    ledger = store.load_ledger(root)
    es = [e for e in ledger["entries"] if show_all or model.is_live(e)]
    if as_json:
        print(json.dumps(es, indent=1, ensure_ascii=False))
        return 0
    if not es:
        print("lore: no notes yet.")
        return 0
    for e in es:
        print(render.line_for(e) + ("" if model.is_live(e) else "  [%s]" % e["status"]))
    return 0


def _why(root: str, path: str) -> int:
    relp = paths.rel(root, path) if os.path.isabs(path) else path
    ledger = store.load_ledger(root)
    hits = []
    for e in ledger["entries"]:
        if not model.is_live(e):
            continue
        s = model.scope_of(e)
        if (not s["paths"] and not s["tasks"] and not s["on"]) or paths.any_glob_match(relp, s["paths"]):
            hits.append(e)
        elif e.get("enforce") and e["enforce"].get("path") and paths.glob_match(relp, e["enforce"]["path"]):
            hits.append(e)
    if not hits:
        print("lore: no notes apply to %s." % relp)
        return 0
    print("Notes that apply to %s:" % relp)
    for e in hits:
        print(render.line_for(e))
        src = e.get("source") or {}
        if src.get("quote"):
            print('    their words: "%s"' % model.short(src["quote"], 140))
    return 0


def _audit(root: str) -> int:
    rep = ops.refresh(root)
    ledger = store.load_ledger(root)
    problems = 0
    for e in rep["retired"]:
        print("ended   %s %s (%s)" % (e["id"], model.short(e["text"], 70), e["status_reason"]))
    for r in rep["repaired"]:
        print("fixed   %s `%s` → `%s` (%s)" % (r["entry"]["id"], r["fix"]["old"], r["fix"]["new"], r["fix"]["evidence"]))
    for e in [x for x in ledger["entries"] if x.get("status") == "suspect"]:
        problems += 1
        print("check   %s %s: %s" % (e["id"], model.short(e["text"], 60), e.get("status_reason")))
    for s in rep["stale_lines"]:
        problems += 1
        print("stale   %s mentions `%s`, which is gone. %s" % (s["ref"], s["anchor"], ("Fix: " + s["command"]) if s.get("command") else "Ask the user what replaced it."))
    for w in rep["wrong_folder"]:
        problems += 1
        print("place   %s only concerns %s/. Move it: %s" % (w["ref"], w["dir"], w["command"]))
    for f in rep.get("check_failed") or []:
        problems += 1
        print("broken  %s %s: the check %s:%s fails%s." % (f["entry"]["id"], model.short(f["entry"]["text"], 60), f["check"]["kind"], f["check"]["arg"], (" in " + f["where"]) if f["where"] else ""))
    for e in ops.unused(ledger):
        problems += 1
        print("unused  %s %s has not come up in %d days. If it no longer matters: lore retire %s --reason \"no longer relevant\"" % (e["id"], model.short(e["text"], 60), e["_age"], e["id"]))
    n = render.block_line_count(root)
    if n > render.BLOCK_BUDGET:
        problems += 1
        print("budget  the CLAUDE.md block has %d lines (limit %d): merge or end notes (/lore:tidy)." % (n, render.BLOCK_BUDGET))
    from . import textsim

    live = [e for e in ledger["entries"] if model.is_live(e)]
    for i, a in enumerate(live):
        for b in live[i + 1 :]:
            k, sc = textsim.classify(a["text"], b["text"])
            if k != textsim.UNRELATED and model.scope_of(a) == model.scope_of(b):
                problems += 1
                print("overlap %s and %s look %s (%.2f): merge with lore add --supersedes, or keep both." % (a["id"], b["id"], "the same" if k == textsim.DUPLICATE else "related or contradicting", sc))
    if not problems:
        print("lore: all clear (%d live notes, CLAUDE.md block %d lines)." % (len(live), n))
    return 0


def _check(root: str) -> int:
    bad = []
    try:
        ledger = store.load_ledger(root, strict=True)
    except store.LedgerError as e:
        print("lore check: FAIL %s" % e)
        return 1
    ids = set()
    for e in ledger["entries"]:
        for err in model.validate(e):
            bad.append("%s: %s" % (e.get("id"), err))
        if e.get("id") in ids:
            bad.append("duplicate id %s" % e.get("id"))
        ids.add(e.get("id"))
    bad += ["secret in " + h for h in render.scan_secrets(root)]
    n = render.block_line_count(root)
    if n > render.BLOCK_BUDGET:
        bad.append("CLAUDE.md block is %d lines (limit %d)" % (n, render.BLOCK_BUDGET))
    from . import textsim

    live = [e for e in ledger["entries"] if model.is_live(e)]
    for i, a in enumerate(live):
        for b in live[i + 1 :]:
            if textsim.classify(a["text"], b["text"])[0] == textsim.DUPLICATE and model.scope_of(a) == model.scope_of(b):
                bad.append("%s and %s are duplicates" % (a["id"], b["id"]))
    if bad:
        print("lore check: FAIL\n  " + "\n  ".join(bad))
        return 1
    print("lore check: ok (%d notes, %d live, CLAUDE.md block %d lines, no secrets)." % (len(ledger["entries"]), len(live), n))
    return 0


def _unblock(root: str, entry_id: str) -> int:
    with store.locked(root):
        ledger = store.load_ledger(root)
        e = store.find(ledger, entry_id)
        if not e or not e.get("enforce"):
            print("lore: %s is not an enforced note." % entry_id)
            return 5
        e["enforce"]["level"] = "remind"
        e["strikes"] = []
        model.add_history(e, "block lifted by the user")
        render.render(root, ledger)
        store.save_ledger(root, ledger)
    print("lore: %s is back to reminders only." % e["id"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

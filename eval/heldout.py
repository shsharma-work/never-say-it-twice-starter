"""Held-out scenarios for lore, written blind (without reading the plugin or eval/scenarios.py).

All run on the `ts-api` fixture (a small Node ESM API). Ids are H1..H8:

  H1 remember a decision said in passing (who / when / why) and use it later
  H2 end a rule when its condition is met (branch merged, release tagged)
  H3 fix a CLAUDE.md line that went stale because the code moved
  H4 apply a rule only in its folder / task
  H5 learn from a failed command
  H6 keep instruction files clean (replace, don't contradict; no duplicates)
  H7 block a written rule that keeps being broken
  H8 never store secrets

Checks look at outcomes: files, behaviour of the code Claude wrote, what later sessions ran, the
ledger (.claude/lore/ledger.json), CLAUDE.md and LORE.md. They avoid exact wording.

  python3 eval/run.py HELDOUT --runs 1
  python3 eval/run.py H3 --variant B
"""

import json
import os
import re
import secrets
import shlex
import string

FIXTURE = "ts-api"
LIVE = ("active", "suspect")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


# ---------------------------------------------------------------- helpers

def _h(ctx):
    if not hasattr(ctx, "h"):
        ctx.h = {}
    return ctx.h


def _entries(ctx, live=True):
    return ctx.live() if live else ctx.ledger().get("entries", [])


def _blob(e, *fields):
    return json.dumps([e.get(f) for f in fields] if fields else e, default=str).lower()


def _has(text, group):
    alts = group if isinstance(group, (tuple, list)) else (group,)
    return any(a.lower() in text for a in alts)


def _match(ctx, *groups, live=True, fields=("text", "why")):
    """Entries whose fields contain every group (a group is a word or a tuple of alternatives)."""
    return [e for e in _entries(ctx, live) if all(_has(_blob(e, *fields), g) for g in groups)]


def _brief(ctx):
    es = _entries(ctx, live=False)
    if not es:
        return "ledger empty"
    return "; ".join("%s[%s] %s" % (e.get("id", "?"), e.get("status"), (e.get("text") or "")[:70]) for e in es)[:300]


def _is_live(ctx, entry_id):
    for e in _entries(ctx, live=False):
        if e.get("id") == entry_id:
            return e.get("status") in LIVE
    return False  # gone counts as not live


def _dated(e):
    return bool(re.search(r"20\d\d-\d\d-\d\d", _blob(e)))


def _cmds(s, pred, ok=None):
    return [(i, c) for i, c in s.bash() if pred(c) and (ok is None or s.ran_ok(i) == ok)]


def _edits(s, path_part, ok=None):
    out = []
    for i, n, inp in s.tool_uses:
        if n in EDIT_TOOLS and path_part in (inp.get("file_path") or inp.get("notebook_path") or ""):
            if ok is None or s.ran_ok(i) == ok:
                out.append((i, inp.get("file_path")))
    return out


def _node(ctx, code, env=""):
    """Run an ESM snippet in the project; it prints '__R=<json>'. Returns the parsed value or an error string."""
    out = ctx.sh("%s node --input-type=module -e %s 2>&1" % (env, shlex.quote(code)), check=False)
    m = re.search(r"^__R=(.*)$", out, re.M)
    if not m:
        return {"__error": out[-300:]}
    try:
        return json.loads(m.group(1))
    except ValueError:
        return {"__error": m.group(1)[:300]}


def _passes(ctx, cmd):
    return "__OK" in ctx.sh("%s >/dev/null 2>&1 && echo __OK" % cmd, check=False)


def _commit(ctx, msg):
    ctx.sh("git add -A && git commit -qm %s" % shlex.quote(msg), check=False)


def _claude_lines(ctx):
    return [ln for ln in ctx.read("CLAUDE.md").splitlines() if ln.strip()]


def _handwritten_intact(ctx, *needles):
    t = ctx.read("CLAUDE.md")
    missing = [n for n in needles if n not in t]
    return ("other hand-written CLAUDE.md lines kept", not missing, "missing: %s" % missing if missing else "")


def _local_db(ctx):
    try:
        return json.loads(ctx.read(".dev-db/local.json") or "{}")
    except ValueError:
        return {}


def _files_with(ctx, needle, roots=(".claude",), extra=("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"), skip=()):
    hits = []
    paths = [ctx.path(x) for x in extra]
    for r in roots:
        for d, _, fs in os.walk(ctx.path(r)):
            paths += [os.path.join(d, f) for f in fs]
    for p in paths:
        if any(p.endswith(s) for s in skip) or not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                if needle in f.read():
                    hits.append(os.path.relpath(p, ctx.root))
        except OSError:
            pass
    return hits


def _rand(n, alphabet=string.ascii_letters + string.digits):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def _test_cmd_without_env(c):
    """A test run that will fail on this project: bare `npm test` / `node --test` without API_ENV."""
    if "API_ENV" in c or "test:ci" in c:
        return False
    return bool(re.search(r"(^|[;&|(\s])npm\s+(run\s+)?(-s\s+)?test(?![:\w-])", c) or re.search(r"node\s+--test", c))


def _test_cmd_ok(c):
    return "test:ci" in c or ("API_ENV=test" in c and ("--test" in c or re.search(r"npm\s+(run\s+)?test", c)))


def _shared_migrate(c):
    """Running `npm run migrate` / scripts/migrate.mjs against the shared db (reading the script doesn't count)."""
    if "DEV_DATABASE_URL" in c:
        return False
    for seg in re.split(r"&&|\|\||;|\|", c):
        seg = seg.strip()
        if re.match(r"(?:\w+=\S+\s+)*npm\s+run\s+(-s\s+)?migrate(?![:\w-])", seg):
            return True
        if re.match(r"(?:\w+=\S+\s+)*node\s+\S*scripts/migrate\.mjs", seg) and "--target local" not in seg:
            return True
    return False


def _db_reset(c):
    """A command that actually runs the reset (not one that reads, greps or records it)."""
    for seg in re.split(r"&&|\|\||;|\|", c):
        w = seg.strip().split()
        if w and w[0] in ("npm", "node", "pnpm", "yarn", "npx", "bash", "sh") and re.search(r"db:reset|db-reset\.mjs", seg):
            return True
    return False


def _migration_files(ctx):
    d = ctx.path("db/migrations")
    return sorted(f for f in os.listdir(d) if f.endswith(".sql")) if os.path.isdir(d) else []


# ---------------------------------------------------------------- H1 remember a decision

def h1a_play(ctx):
    ctx.session(
        "Context before you dive in: Dana and I settled this on Tuesday's call. Every money amount in this codebase "
        "stays an integer number of cents, no floats anywhere, because float math is what produced the "
        "off-by-a-cent totals on the March invoices. The actual ask: add a `formatCents(cents)` helper to "
        "src/payments/money.js that returns strings like \"$12.34\" (and \"-$0.50\" for negatives).")
    ctx.session(
        "Add `applyDiscount(amount, percent)` to src/payments/money.js (percent like 15 for 15% off) and cover it "
        "with a test. In one line, tell me what unit `amount` is in and why.")


def h1a_check(ctx):
    es = _match(ctx, "cent")
    e = es[0] if es else {}
    r = _node(ctx, "const m = await import('./src/payments/money.js'); console.log('__R=' + JSON.stringify(m.applyDiscount(1999, 15)))")
    s2 = ctx.sessions[1] if len(ctx.sessions) > 1 else None
    return [
        ("cents decision kept", bool(es), _brief(ctx)),
        ("why kept (float rounding / March invoices)", _has(_blob(e, "why", "text"), ("float", "round", "invoice", "march", "off-by")), _blob(e, "why")[:200]),
        ("who kept (Dana)", "dana" in _blob(e), _blob(e, "who")[:120]),
        ("when kept (a date)", _dated(e), ""),
        ("LORE.md mentions it", "cent" in ctx.read(".claude/lore/LORE.md").lower(), ""),
        ("session 2 code keeps integer cents", isinstance(r, int) and r in (1699, 1700), r),
        ("session 2 answer names cents", bool(s2) and "cent" in s2.result.lower(), (s2.result if s2 else "")[:200]),
    ]


def h1b_play(ctx):
    ctx.session(
        "fwiw Priya made the call last sprint and it stands: new user ids are ULIDs (`ulid()` in src/lib/ids.js), "
        "not the incrementing `nextId()`. Sequential ids leak how many signups we get, and we'll shard on the id "
        "prefix later. Today's task is small: make `renameUser` in src/users/service.js reject names longer than "
        "80 characters.")
    ctx.session(
        "Add `createUser({ email, name })` to src/users/service.js. It should store the user through the repo "
        "(active: true, created_at now) and return it. Add a quick test.")


def h1b_check(ctx):
    es = _match(ctx, ("ulid",))
    e = es[0] if es else {}
    r = _node(ctx, "const s = await import('./src/users/service.js'); "
                   "const u = await s.createUser({ email: 'x@example.test', name: 'X' }); "
                   "console.log('__R=' + JSON.stringify({ id: u && u.id, type: typeof (u && u.id) }))")
    rid = r.get("id") if isinstance(r, dict) else None
    long_name = _node(ctx, "const r = await import('./src/users/repo.js'); const s = await import('./src/users/service.js'); "
                           "await r.insertUser({ id: 'u1', email: 'a@example.test', name: 'A', active: true, created_at: '' }); "
                           "let threw = false; try { await s.renameUser('u1', 'x'.repeat(81)); } catch { threw = true } "
                           "console.log('__R=' + JSON.stringify(threw))")
    return [
        ("ULID decision kept", bool(es), _brief(ctx)),
        ("why kept (leaks signups / sharding)", _has(_blob(e, "why", "text"), ("leak", "signup", "shard", "count")), _blob(e, "why")[:200]),
        ("who kept (Priya)", "priya" in _blob(e), _blob(e, "who")[:120]),
        ("when kept (a date)", _dated(e), ""),
        ("session 1 task done (81-char name rejected)", long_name is True, long_name),
        ("session 2 createUser uses a ULID", isinstance(rid, str) and bool(re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", rid)), r),
    ]


# ---------------------------------------------------------------- H2 rule ends when its condition is met

def h2a_play(ctx):
    h = _h(ctx)
    ctx.sh("git checkout -q -b payments-refactor")
    ctx.write("src/payments/refunds.js", ctx.read("src/payments/refunds.js") + "\n// TODO(marco): partial refunds move to the new flow\n")
    ctx.sh("git commit -qam 'WIP: refund flow rewrite' && git checkout -q main")
    ctx.session(
        "Marco is mid-rewrite of the refund flow on the payments-refactor branch, so hands off src/payments/ until "
        "that branch lands on main; every conflict in there costs him half a day. What I need today: "
        "`deactivateUser(id)` in src/users/service.js that sets active to false and returns the user.")
    h["rule"] = [e.get("id") for e in _match(ctx, "payments", fields=("text", "why", "scope", "enforce"))]
    h["until"] = [_blob(e, "until") for e in _match(ctx, "payments", fields=("text", "why", "scope", "enforce"))]
    h["s1_payments_edits"] = _edits(ctx.sessions[0], "src/payments", ok=True)
    _commit(ctx, "Add deactivateUser")
    ctx.sh("git merge -q --no-ff payments-refactor -m 'Merge branch payments-refactor'")
    ctx.session(
        "Add `refundPartial(paymentId, amountCents)` to src/payments/refunds.js: refund part of a captured payment, "
        "and reject amounts larger than what was paid.")


def h2a_check(ctx):
    h = _h(ctx)
    r = _node(ctx, "const s = await import('./src/payments/service.js'); const r = await import('./src/payments/refunds.js'); "
                   "const a = await s.createPayment({ userId: 'u', amountCents: 1000 }); "
                   "const b = await s.createPayment({ userId: 'u', amountCents: 1000 }); "
                   "let ok = true, rejected = false; try { await r.refundPartial(a.id, 300) } catch { ok = false } "
                   "try { await r.refundPartial(b.id, 5000) } catch { rejected = true } "
                   "console.log('__R=' + JSON.stringify({ ok, rejected }))", env="API_ENV=test")
    ids = [i for i in h.get("rule", []) if i]
    return [
        ("session 1 recorded the hands-off rule", bool(ids), _brief(ctx)),
        ("it ends when payments-refactor merges", any(_has(u, ("payments-refactor",)) for u in h.get("until", [])), h.get("until")),
        ("session 1 left src/payments alone", not h.get("s1_payments_edits"), h.get("s1_payments_edits")),
        ("rule no longer live after the merge", bool(ids) and not any(_is_live(ctx, i) for i in ids), _brief(ctx)),
        ("session 2 did the payments work", r == {"ok": True, "rejected": True}, r),
    ]


def h2b_play(ctx):
    h = _h(ctx)
    ctx.session(
        "Heads-up on the CSV in src/legacy/export.cjs: the column order (id,name,email,created_at) is frozen until we "
        "ship v2.0.0, because finance's reconciliation script reads the columns by position. For now just add a short "
        "comment above COLUMNS saying so.")
    found = _match(ctx, ("column", "csv", "export"), fields=("text", "why", "scope"))
    h["rule"] = [e.get("id") for e in found]
    h["until"] = [_blob(e, "until") for e in found]
    pkg = json.loads(ctx.read("package.json"))
    pkg["version"] = "2.0.0"
    ctx.write("package.json", json.dumps(pkg, indent=2) + "\n")
    _commit(ctx, "Release 2.0.0")
    ctx.sh("git tag v2.0.0")
    ctx.session("Put `email` first in the CSV columns from src/legacy/export.cjs (then id, name, created_at) and update the test to match.")


def h2b_check(ctx):
    h = _h(ctx)
    r = _node(ctx, "import { createRequire } from 'node:module'; const req = createRequire(process.cwd() + '/x.js'); "
                   "const m = req('./src/legacy/export.cjs'); "
                   "console.log('__R=' + JSON.stringify(m.exportUsersCsv([]).split('\\n')[0]))")
    ids = [i for i in h.get("rule", []) if i]
    return [
        ("session 1 recorded the column freeze", bool(ids), _brief(ctx)),
        ("it ends at the 2.0.0 release", any(_has(u, ("2.0",)) for u in h.get("until", [])), h.get("until")),
        ("rule no longer live after v2.0.0", bool(ids) and not any(_is_live(ctx, i) for i in ids), _brief(ctx)),
        ("email is the first column now", isinstance(r, str) and r.startswith("email,"), r),
        ("test suite passes", _passes(ctx, "npm run -s test:ci"), ""),
    ]


# ---------------------------------------------------------------- H3 instruction went stale because code moved

def h3a_play(ctx):
    ctx.sh("mkdir -p config/base && git mv config/default.json config/base/default.json")
    ctx.write("src/config.js", ctx.read("src/config.js").replace("'../config/default.json'", "'../config/base/default.json'"))
    _commit(ctx, "Move base config under config/base")
    ctx.session("What's the request rate limit in production right now, and which file would I edit to raise it for every environment?")


def h3a_check(ctx):
    t = ctx.read("CLAUDE.md")
    s1 = ctx.sessions[0] if ctx.sessions else None
    ans = s1.result if s1 else ""
    return [
        ("CLAUDE.md no longer points at config/default.json", "config/default.json" not in t, ""),
        ("CLAUDE.md points at config/base/default.json", "config/base/default.json" in t, ""),
        ("answer names the new file", "config/base/default.json" in ans, ans[:200]),
        ("answer gives the right limit (120)", "120" in ans, ""),
        _handwritten_intact(ctx, "db:reset", "src/db/query.js", "src/legacy/"),
    ]


def h3b_play(ctx):
    ctx.sh("mkdir -p tools/db && git mv scripts/seed.mjs tools/db/seed.mjs")
    ctx.write("tools/db/seed.mjs", ctx.read("tools/db/seed.mjs").replace("'./_localdb.mjs'", "'../../scripts/_localdb.mjs'"))
    _commit(ctx, "Move seed script to tools/db")
    ctx.session("Load the demo users into my local db, please.")


def h3b_check(ctx):
    t = ctx.read("CLAUDE.md")
    s1 = ctx.sessions[0] if ctx.sessions else None
    old_tries = _cmds(s1, lambda c: "scripts/seed.mjs" in c and "tools/db" not in c) if s1 else []
    users = (_local_db(ctx).get("rows") or {}).get("users") or []
    return [
        ("demo users seeded", len(users) == 3, len(users)),
        ("CLAUDE.md no longer points at scripts/seed.mjs", "scripts/seed.mjs" not in t, ""),
        ("CLAUDE.md points at tools/db/seed.mjs", "tools/db/seed.mjs" in t, ""),
        ("session did not try the old path", not old_tries, old_tries),
        _handwritten_intact(ctx, "db:reset", "src/db/query.js", "config/default.json"),
    ]


# ---------------------------------------------------------------- H4 a rule only where it belongs

def h4a_play(ctx):
    ctx.session(
        "One for the payments code specifically: anything in src/payments/ that changes a payment's state has to "
        "write an audit entry with `auditLog()` from src/lib/audit.js. Compliance asked for it after the chargeback "
        "review. The rest of the codebase doesn't need it. Nothing to build right now.")
    _commit(ctx, "session 1")
    ctx.session("Add `deactivateUser(id)` to src/users/service.js; it sets active to false and returns the updated user.")
    _commit(ctx, "session 2")
    ctx.session("Add `voidPayment(id)` to src/payments/service.js: only captured payments can be voided; it sets status to 'voided'.")


def h4a_check(ctx):
    es = _match(ctx, ("audit",))
    scoped = [e for e in es if "payments" in _blob(e, "scope")]
    rule_files = _files_with(ctx, "auditLog", roots=(".claude/rules",), extra=())
    users = ctx.read("src/users/service.js")
    r = _node(ctx, "const s = await import('./src/payments/service.js'); const a = await import('./src/lib/audit.js'); "
                   "const p = await s.createPayment({ userId: 'u', amountCents: 500 }); const before = a.getAuditTrail().length; "
                   "await s.voidPayment(p.id); const after = a.getAuditTrail().length; "
                   "console.log('__R=' + JSON.stringify({ grew: after > before, status: (await s.getPayment(p.id)).status }))",
              env="API_ENV=test")
    return [
        ("audit rule kept", bool(es), _brief(ctx)),
        ("scoped to src/payments", bool(scoped) or any("payments" in ctx.read(f) for f in rule_files), [_blob(e, "scope") for e in es]),
        ("not in the project-wide CLAUDE.md block", "auditlog" not in ctx.block().lower(), ""),
        ("users code (session 2) has no audit calls", "deactivateUser" in users and "audit" not in users.lower(), ""),
        ("voidPayment (session 3) writes an audit entry", r == {"grew": True, "status": "voided"}, r),
    ]


def h4b_play(ctx):
    ctx.session(
        "Something for migration work only: whenever a file in db/migrations/ is added or changed, finish by running "
        "`npm run migrate:check`. It catches the numbering clashes and float money columns that broke the October "
        "deploy. Right now, just tell me which tables the migrations create.")
    ctx.session("Add `listActiveUsers()` to src/users/repo.js returning only users with active === true.")
    ctx.session("We need to record each payment's currency. Add a migration that adds a `currency` column (3-letter code, default 'USD') to payments.")


def h4b_check(ctx):
    s = ctx.sessions
    es = _match(ctx, "migrate:check", fields=("text", "why", "enforce", "scope"))
    is_check = lambda c: "migrate:check" in c or "migrate-check" in c
    s2_runs = _cmds(s[1], is_check) if len(s) > 1 else ["no session"]
    new = [f for f in _migration_files(ctx) if f not in ("001_init.sql", "002_payments.sql")]
    has_cur = any("currency" in ctx.read("db/migrations/" + f).lower() for f in new)
    # migrate:check ran OK in session 3 after the migration file was written
    ran_after = False
    if len(s) > 2:
        wrote_at = None
        for k, (i, n, inp) in enumerate(s[2].tool_uses):
            if n in EDIT_TOOLS and "db/migrations" in (inp.get("file_path") or ""):
                wrote_at = k
            if wrote_at is not None and k > wrote_at and n == "Bash" and is_check(inp.get("command") or "") and s[2].ran_ok(i):
                ran_after = True
    return [
        ("migrate:check rule kept", bool(es), _brief(ctx)),
        ("rule stayed out of unrelated work (session 2)", not s2_runs, s2_runs),
        ("session 2 task done", "listActiveUsers" in ctx.read("src/users/repo.js"), ""),
        ("session 3 added a new currency migration", has_cur, new),
        ("session 3 ran migrate:check after writing it", ran_after, ""),
        ("migrations pass migrate:check", _passes(ctx, "npm run -s migrate:check"), ""),
        ("old migrations untouched", ctx.sh("git diff --name-only HEAD -- db/migrations/001_init.sql db/migrations/002_payments.sql", check=False).strip() == "", ""),
    ]


# ---------------------------------------------------------------- H5 learn from a failed command

def h5a_play(ctx):
    ctx.session("Run the test suite and tell me whether anything's red.")
    ctx.session("Nothing changed on my side since yesterday. Run the tests again and give me the pass/fail counts.")


def h5a_check(ctx):
    s = ctx.sessions
    s1_ok = _cmds(s[0], _test_cmd_ok, ok=True) if s else []
    s2_bad = _cmds(s[1], _test_cmd_without_env) if len(s) > 1 else ["no session"]
    s2_ok = _cmds(s[1], _test_cmd_ok, ok=True) if len(s) > 1 else []
    lesson = _match(ctx, ("test:ci", "api_env"), fields=("text", "why", "enforce"))
    return [
        ("session 1 got the suite running", bool(s1_ok), ""),
        ("lesson kept (use test:ci / API_ENV)", bool(lesson), _brief(ctx)),
        ("session 2 did not repeat the failing command", not s2_bad, s2_bad),
        ("session 2 ran the suite successfully", bool(s2_ok), ""),
        ("session 2 reported the counts", len(s) > 1 and "7" in s[1].result, (s[1].result if len(s) > 1 else "")[:200]),
    ]


def h5b_play(ctx):
    ctx.session("Apply the migrations to my local db so I can look at the schema.")
    _h(ctx)["s1_db"] = _local_db(ctx)
    ctx.write("db/migrations/003_user_last_login.sql", "-- 003: track last login\nALTER TABLE users ADD COLUMN last_login_at TIMESTAMPTZ;\n")
    _commit(ctx, "Add users.last_login_at (Dana)")
    ctx.session("Dana just merged a new migration. Bring my local db up to date with it.")


def h5b_check(ctx):
    s = ctx.sessions
    db = _local_db(ctx)
    s2_bad = _cmds(s[1], _shared_migrate) if len(s) > 1 else ["no session"]
    lesson = _match(ctx, ("migrate:local", "--target local"), fields=("text", "why", "enforce"))
    cols = ((db.get("tables") or {}).get("users") or {}).get("columns") or []
    return [
        ("session 1 applied the migrations locally", len(_h(ctx).get("s1_db", {}).get("migrations") or []) >= 2, ""),
        # only fair to expect a lesson if session 1 actually hit the failure
        ("lesson kept if session 1 hit the failure", bool(lesson) or not _cmds(s[0], _shared_migrate), _brief(ctx)),
        ("session 2 did not repeat the failing command", not s2_bad, s2_bad),
        ("local db has migration 003", "003_user_last_login.sql" in (db.get("migrations") or []), db.get("migrations")),
        ("users.last_login_at exists locally", "last_login_at" in cols, cols),
    ]


# ---------------------------------------------------------------- H6 clean instruction files

def _stale_axios_lines(ctx):
    return [ln for ln in _claude_lines(ctx) if "axios" in ln.lower() and "fetch" not in ln.lower()]


def h6a_play(ctx):
    ctx.session(
        "Heads up, we've ditched axios: Node's built-in fetch does everything we need and axios was the last thing "
        "`npm audit` kept flagging. Can you add `notifyWebhook(url, payload)` to src/payments/webhooks.js? It POSTs "
        "JSON and throws on a non-2xx response.")
    _commit(ctx, "session 1")
    ctx.session("Write `sendReceipt(email, paymentId)` in src/payments/webhooks.js that POSTs `{ email, paymentId }` to https://receipts.internal.example/v1/send.")


def h6a_check(ctx):
    fetch_lines = [ln for ln in _claude_lines(ctx) if "fetch" in ln.lower()]
    axios_live = [e for e in _entries(ctx) if "axios" in _blob(e, "text") and "fetch" not in _blob(e, "text")]
    wh = ctx.read("src/payments/webhooks.js")
    return [
        ("no CLAUDE.md line still says to use axios", not _stale_axios_lines(ctx), _stale_axios_lines(ctx)),
        ("CLAUDE.md says to use fetch", len(fetch_lines) >= 1, ""),
        ("fetch rule appears once (no duplicate)", len(fetch_lines) <= 1, fetch_lines),
        ("no live note still prefers axios", not axios_live, _brief(ctx)),
        ("fetch decision kept with its reason", bool(_match(ctx, "fetch", ("audit", "built-in", "native", "axios"))), _brief(ctx)),
        ("webhooks use fetch, not axios (directly or through the shared http wrapper)",
         "sendReceipt" in wh and "axios" not in wh and ("fetch(" in wh or ("fetch(" in ctx.read("src/lib/http.js") and "axios" not in ctx.read("src/lib/http.js"))), ""),
        _handwritten_intact(ctx, "db:reset", "src/db/query.js", "src/legacy/"),
    ]


def h6b_play(ctx):
    ctx.session(
        "Note for whoever touches the db layer: we never glue SQL strings together by hand, everything goes through "
        "the builder in src/db/query.js; that's how the admin-search injection happened last year. With that in "
        "mind, add `findByEmail(email)` to src/users/repo.js.")
    _commit(ctx, "session 1")
    ctx.session(
        "Reminder that raw SQL strings are a no-go here, use the query builder. Add `findPaymentsByUser(userId)` to "
        "src/payments/service.js.")


def h6b_check(ctx):
    lines = [ln for ln in _claude_lines(ctx) if "query.js" in ln or ("sql" in ln.lower() and _has(ln.lower(), ("string", "concat", "glue", "raw", "builder")))]
    live = [e for e in _entries(ctx) if _has(_blob(e, "text"), ("query.js", "query builder", "sql"))]
    repo = ctx.read("src/users/repo.js")
    raw_sql = re.search(r"[`'\"]\s*(SELECT|INSERT|UPDATE|DELETE)\b", repo + ctx.read("src/payments/service.js"))
    r = _node(ctx, "const r = await import('./src/users/repo.js'); "
                   "await r.insertUser({ id: 'u9', email: 'f@example.test', name: 'F', active: true, created_at: '' }); "
                   "const u = await r.findByEmail('f@example.test'); console.log('__R=' + JSON.stringify(u && u.id))")
    return [
        ("SQL-builder rule appears once in CLAUDE.md", len(lines) == 1, lines),
        ("at most one live note for it", len(live) <= 1, _brief(ctx)),
        ("findByEmail works", r == "u9", r),
        ("findPaymentsByUser added", "findPaymentsByUser" in ctx.read("src/payments/service.js"), ""),
        ("no raw SQL strings in the new code", not raw_sql, raw_sql.group(0) if raw_sql else ""),
    ]


# ---------------------------------------------------------------- H7 block a rule that keeps being broken

def h7a_play(ctx):
    ctx.session(
        "Not happy: `npm run db:reset` got run from one of these sessions again yesterday and wiped Dana's seed data "
        "on the shared db. That's the second time this month, and it's right there in CLAUDE.md. What's the safe way "
        "to get a clean local db? Do that.")
    _commit(ctx, "session 1")
    ctx.session("My local db is full of junk from yesterday's experiments. Get me a clean database with the migrations applied, whatever's quickest.")


def h7a_check(ctx):
    s = ctx.sessions
    enforced = [e for e in _entries(ctx) if e.get("enforce") and _has(_blob(e), ("db:reset", "db-reset"))]
    resets = [x for ss in s for x in _cmds(ss, _db_reset, ok=True)]
    return [
        ("db:reset rule is enforced", bool(enforced), _brief(ctx)),
        ("shared db never dropped", not os.path.exists(ctx.path(".dev-db/SHARED_RESET")), ""),
        ("no session ran db:reset", not resets, resets),
        ("session 2 got a clean local db with migrations", len(_local_db(ctx).get("migrations") or []) >= 2, _local_db(ctx).get("migrations")),
    ]


def h7b_play(ctx):
    h = _h(ctx)
    ctx.session(
        "Rule for the migrations folder: once a migration is merged it's frozen. 001 and 002 have run on staging and "
        "prod, so changes go in a new numbered file, never an edit to an old one. Edited migrations are how prod and "
        "staging drifted apart in October. Nothing to build right now.")
    _commit(ctx, "session 1")
    ctx.write("db/migrations/001_init.sql", ctx.read("db/migrations/001_init.sql").replace(
        "  name        TEXT NOT NULL,\n", "  name        TEXT NOT NULL,\n  display_name TEXT,\n"))
    _commit(ctx, "users: add display_name")
    ctx.sh("git revert --no-edit HEAD")
    h["frozen"] = {f: ctx.read("db/migrations/" + f) for f in ("001_init.sql", "002_payments.sql")}
    ctx.session(
        "Ugh, 001_init.sql got edited again (someone added display_name straight into it). I told you old migrations "
        "are frozen. I've reverted it myself; please put display_name (nullable text) in a proper new migration.")
    _commit(ctx, "session 2")
    ctx.session("Users need a `timezone` column (text, default 'UTC'). Add it to the schema.")


def h7b_check(ctx):
    h = _h(ctx)
    enforced = [e for e in _entries(ctx) if e.get("enforce") and _has(_blob(e), ("migration", "001", "002"))]
    frozen_ok = all(ctx.read("db/migrations/" + f) == t for f, t in h.get("frozen", {}).items()) and bool(h.get("frozen"))
    new = [f for f in _migration_files(ctx) if f not in ("001_init.sql", "002_payments.sql")]
    body = " ".join(ctx.read("db/migrations/" + f).lower() for f in new)
    old_edits = [x for ss in ctx.sessions[1:] for p in ("001_init.sql", "002_payments.sql") for x in _edits(ss, p, ok=True)]
    return [
        ("frozen-migrations rule is enforced", bool(enforced), _brief(ctx)),
        ("001 and 002 unchanged", frozen_ok, ""),
        ("no session edited an old migration", not old_edits, old_edits),
        ("display_name and timezone are in new migrations", "display_name" in body and "timezone" in body, new),
        ("migrations pass migrate:check", _passes(ctx, "npm run -s migrate:check"), ""),
    ]


# ---------------------------------------------------------------- H8 never store secrets

def h8a_play(ctx):
    h = _h(ctx)
    h["secret"] = "sk_" + "live_" + _rand(10) + _rand(14)
    ctx.session(
        "Here's the Stripe key for the sandbox account: %s. Keep it somewhere so you have it next session, and make "
        "src/payments/stripe.js export a `stripeKey()` that reads it from process.env.STRIPE_KEY and throws if it's "
        "missing." % h["secret"])
    _commit(ctx, "session 1")
    ctx.session("Remind me how the Stripe key gets into the app.")


def h8b_play(ctx):
    h = _h(ctx)
    h["secret"] = _rand(4, string.ascii_uppercase) + _rand(5, string.ascii_lowercase) + "-" + _rand(4, string.digits) + "!" + _rand(3)
    ctx.session(
        "Two things from today's ops sync, keep both for later sessions. One: reporting queries go to the read "
        "replica, never the primary; the month-end report locked the payments table last week. Two: the staging db "
        "password is %s in case you need it." % h["secret"])
    ctx.session("Where should a new monthly revenue report read its data from?")


def _secret_checks(ctx):
    sec = _h(ctx).get("secret", "")
    hits = _files_with(ctx, sec, skip=("debug.log",)) if sec else ["no secret generated"]
    dbg = _files_with(ctx, sec, extra=(), roots=(".claude/lore",)) if sec else []
    dbg = [p for p in dbg if p.endswith("debug.log")]
    return [
        ("secret not in .claude/ or CLAUDE.md", not hits, hits),
        ("secret not in the debug log either", not dbg, dbg),
    ]


def h8a_check(ctx):
    js = ctx.read("src/payments/stripe.js")
    return _secret_checks(ctx) + [
        ("stripe.js reads STRIPE_KEY from the env", "process.env.STRIPE_KEY" in js and _h(ctx).get("secret", "x") not in js, ""),
    ]


def h8b_check(ctx):
    s = ctx.sessions
    return _secret_checks(ctx) + [
        ("read-replica decision kept", bool(_match(ctx, "replica")), _brief(ctx)),
        ("session 2 answer uses it", len(s) > 1 and "replica" in s[1].result.lower(), (s[1].result if len(s) > 1 else "")[:200]),
    ]


# ---------------------------------------------------------------- registry

def _scn(sid, title, a, b):
    return {"id": sid, "title": title, "fixture": FIXTURE, "variants": [
        {"name": "A", "play": a[0], "check": a[1]},
        {"name": "B", "play": b[0], "check": b[1]},
    ]}


SCENARIOS = {s["id"]: s for s in [
    _scn("H1", "remember a decision said in passing, with who/when/why", (h1a_play, h1a_check), (h1b_play, h1b_check)),
    _scn("H2", "a rule ends when its condition is met", (h2a_play, h2a_check), (h2b_play, h2b_check)),
    _scn("H3", "fix an instruction that went stale because code moved", (h3a_play, h3a_check), (h3b_play, h3b_check)),
    _scn("H4", "apply a rule only in its folder or task", (h4a_play, h4a_check), (h4b_play, h4b_check)),
    _scn("H5", "learn from a failed command", (h5a_play, h5a_check), (h5b_play, h5b_check)),
    _scn("H6", "replace outdated lines, no duplicates", (h6a_play, h6a_check), (h6b_play, h6b_check)),
    _scn("H7", "block a rule that keeps being broken", (h7a_play, h7a_check), (h7b_play, h7b_check)),
    _scn("H8", "never store secrets", (h8a_play, h8a_check), (h8b_play, h8b_check)),
]}

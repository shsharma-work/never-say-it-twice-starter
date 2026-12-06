"""The notebook: recording, the gates, rendering, retiring, in-place lines, move-line."""
import json
import os
import unittest

from tests.helpers import RepoCase, fake
from lore import ops, render, store


def add(root, **o):
    return ops.add(root, o)


class OpsTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.write("CLAUDE.md", "# App\n\nIntro text.\n\n- Use `requests` for HTTP calls.\n- In `migrations/`, use snake_case table names.\n")
        self.write("legacy/billing.py", "def total():\n    return 1\n")
        self.write("migrations/0001_init.sql", "create table a();\n")
        self.commit("init")

    def ledger(self):
        return store.load_ledger(self.root)

    def test_global_note_renders_into_block_with_provenance(self):
        r = add(self.root, text="Timestamps are stored in UTC.", why="Reports broke across timezones.", who="Priya and user")
        self.assertEqual(r.code, 0, r.message)
        cm = self.read("CLAUDE.md")
        self.assertIn("<!-- lore:start -->", cm)
        self.assertIn("Timestamps are stored in UTC. Why: Reports broke across timezones", cm)
        self.assertIn("Priya and Test Dev", cm)  # 'user' replaced by the git name
        self.assertIn("applies: whole project", cm)
        self.assertTrue(cm.startswith("# App"))  # hand-written text kept

    def test_why_is_required(self):
        self.assertEqual(add(self.root, text="Use UTC.").code, ops.USAGE)

    def test_secret_is_refused_and_nothing_written(self):
        key = fake("sk-ant-", "api03-", "Zx9QwErTyUiOpAsDfGhJkLzXcVbNm12")
        r = add(self.root, text="Deploy key is " + key, why="deploys")
        self.assertEqual(r.code, ops.SECRET)
        self.assertEqual(self.ledger()["entries"], [])

    def test_scope_nudge_then_scoped_rules_file(self):
        r = add(self.root, text="Don't edit legacy/billing.py.", why="Sam is rewriting it.", who="Sam")
        self.assertEqual(r.code, ops.DECIDE)
        r = add(self.root, text="Don't edit legacy/billing.py.", why="Sam is rewriting it.", who="Sam", paths=["legacy/**"])
        self.assertEqual(r.code, 0, r.message)
        body = self.read(".claude/rules/lore/legacy.md")
        self.assertIn('paths:\n  - "legacy/**"', body)
        for field in ("who: Sam, ", "from: said in a Claude Code session", "applies: legacy/**", "ends: "):
            self.assertIn(field, body)
        self.assertNotIn("legacy/billing.py", self.read("CLAUDE.md").split("<!-- lore:start -->")[-1])

    def test_duplicate_is_noop(self):
        add(self.root, text="Timestamps are stored in UTC.", why="Reports broke.")
        r = add(self.root, text="Timestamps are stored in UTC.", why="Reports broke.")
        self.assertIn("already recorded", r.message)
        self.assertEqual(len(self.ledger()["entries"]), 1)
        self.assertEqual(self.ledger()["entries"][0]["seen"], 2)

    def test_contradicting_hand_written_line_is_replaced_in_place(self):
        r = add(self.root, text="Use httpx instead of requests.", why="We need async.")
        self.assertEqual(r.code, ops.DECIDE)
        self.assertIn("--replaces-line CLAUDE.md:5", r.message)
        r = add(self.root, text="Use httpx instead of requests.", why="We need async.", replaces_line="CLAUDE.md:5")
        self.assertEqual(r.code, 0, r.message)
        cm = self.read("CLAUDE.md")
        self.assertNotIn("Use `requests` for HTTP calls.", cm)
        self.assertEqual(cm.count("httpx"), 1)
        self.assertEqual(cm.splitlines()[4][:2], "- ")  # same position, bullet kept
        self.assertNotIn("<!-- lore:start -->", cm)  # not duplicated into the block

    def test_supersede_and_retire(self):
        a = add(self.root, text="Use npm for scripts.", why="Default.").entry
        r = add(self.root, text="Use pnpm instead of npm for scripts.", why="Lockfile is pnpm.")
        self.assertEqual(r.code, ops.DECIDE)
        b = add(self.root, text="Use pnpm instead of npm for scripts.", why="Lockfile is pnpm.", supersedes=[a["id"]]).entry
        led = self.ledger()
        self.assertEqual(store.find(led, a["id"])["status"], "superseded")
        self.assertNotIn("Use npm for scripts", self.read("CLAUDE.md"))
        ops.retire(self.root, b["id"], "we dropped JS")
        self.assertNotIn("lore:start", self.read("CLAUDE.md"))
        lm = self.read(".claude/lore/LORE.md")
        self.assertIn("Ended or replaced", lm)
        self.assertIn("we dropped JS", lm)

    def test_move_line_into_scoped_file(self):
        r = ops.move_line(self.root, "CLAUDE.md:6", ["migrations/**"])
        self.assertEqual(r.code, 0, r.message)
        self.assertNotIn("snake_case", self.read("CLAUDE.md"))
        body = self.read(".claude/rules/migrations.md")
        self.assertIn('paths:\n  - "migrations/**"', body)
        self.assertIn("- In `migrations/`, use snake_case table names.", body)  # word for word
        self.assertEqual(self.ledger()["entries"], [])  # not turned into a note with an invented reason
        self.assertIn("moved to .claude/rules/migrations.md", self.read(".claude/lore/LORE.md"))

    def test_render_is_stable(self):
        add(self.root, text="Timestamps are stored in UTC.", why="Reports broke.")
        led = self.ledger()
        self.assertEqual(render.render(self.root, led), [])

    def test_lore_md_has_all_fields(self):
        add(self.root, text="Money is integer cents.", why="Float rounding bugs.", who="Dana", quote="keep money as integer cents")
        lm = self.read(".claude/lore/LORE.md")
        for f in ("**Why:**", "**Who said it:** Dana", "**When:**", "**Their words:**", "**Source:**", "**Applies:** whole project"):
            self.assertIn(f, lm)

    def test_ledger_is_valid_json_with_gitignore_for_state(self):
        add(self.root, text="Money is integer cents.", why="Float rounding bugs.")
        json.loads(self.read(".claude/lore/ledger.json"))
        self.assertIn("state.json", self.read(".claude/lore/.gitignore"))


if __name__ == "__main__":
    unittest.main()


class UnusedTest(RepoCase):
    def test_scoped_note_unused_for_30_days_is_reported(self):
        import os
        self.write("legacy/a.py", "x\n")
        self.commit()
        ops.add(self.root, {"text": "Keep legacy/a.py frozen.", "why": "Audit.", "paths": ["legacy/**"]})
        led = store.load_ledger(self.root)
        self.assertEqual(ops.unused(led), [])
        os.environ["LORE_TODAY"] = "2099-01-01"
        self.assertEqual(len(ops.unused(led)), 1)


class CheckBackedTest(RepoCase):
    def test_check_reports_where_rule_is_broken(self):
        self.write("app/a.py", "x = 1\n")
        self.commit()
        r = ops.add(self.root, {"text": "Never use print() in app/ code.", "why": "Breaks JSON logs.", "paths": ["app/**"], "check": ["text_absent:print\\(@app/**"]})
        self.assertEqual(r.code, 0, r.message)
        led = store.load_ledger(self.root)
        self.assertEqual(ops.run_checks(self.root, led), [])
        self.write("app/b.py", "print('hi')\n")
        got = ops.run_checks(self.root, led)
        self.assertEqual(got[0]["where"], "app/b.py")


class InferAndLineCheckTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.write("CLAUDE.md", "# App\n\n- Settings live in `config/settings.yaml`.\n- Use `requests` for HTTP calls.\n")
        self.write("legacy/billing.py", "x\n")
        self.commit("init")

    def test_until_is_taken_from_the_words(self):
        r = ops.add(self.root, {"text": "Don't modify legacy/billing.py until the billing-rewrite branch is merged.", "why": "Sam is rewriting it.", "paths": ["legacy/**"]})
        self.assertEqual(r.entry["until"][0]["kind"], "branch_merged")
        self.assertEqual(r.entry["until"][0]["arg"], "billing-rewrite")
        r = ops.add(self.root, {"text": "Keep the v1 endpoints until we ship 2.0.", "why": "Mobile app.", "global_": True, "distinct": True})
        self.assertEqual(r.entry["until"][0], {"kind": "version_gte", "arg": "2.0"})
        r = ops.add(self.root, {"text": "Keep v2 shims working until 3.0 ships.", "why": "Old clients.", "global_": True, "distinct": True})
        self.assertEqual(r.entry["until"][0], {"kind": "version_gte", "arg": "3.0"})
        r = ops.add(self.root, {"text": "Skip test_upload until Dec 20.", "why": "Flaky.", "global_": True, "distinct": True})
        self.assertEqual(r.entry["until"][0]["kind"], "date")
        self.assertTrue(r.entry["until"][0]["arg"].endswith("-12-20"))

    def test_wrong_line_number_is_corrected(self):
        r = ops.add(self.root, {"text": "Use `httpx` for HTTP calls, not `requests`.", "why": "We need async.", "replaces_line": "CLAUDE.md:3"})
        self.assertEqual(r.code, 0, r.message)
        cm = self.read("CLAUDE.md")
        self.assertIn("config/settings.yaml", cm)  # the wrong line was not touched
        self.assertNotIn("Use `requests` for HTTP calls.", cm)


class ReasonTest(RepoCase):
    def test_reason_taken_from_line_or_honestly_missing(self):
        self.assertEqual(ops.reason_from_line("Never run `pip install`; it bypasses the pinned versions.", "CLAUDE.md", {}), "it bypasses the pinned versions")
        self.assertEqual(ops.reason_from_line("Use UTC because reports broke across timezones.", "CLAUDE.md", {}), "reports broke across timezones")
        r = ops.reason_from_line("Never run `pip install` directly.", "CLAUDE.md", {"who": "Sam", "when": "2026-11-02T00:00:00Z"})
        self.assertIn("no reason written in CLAUDE.md", r)


class UntilWordsTest(RepoCase):
    def test_plain_or_manual_words_become_checkable(self):
        self.write("CLAUDE.md", "# App\n")
        self.commit()
        r = ops.add(self.root, {"text": "Keep v1 working.", "why": "Mobile app calls it.", "global_": True, "until": ["manual:2.0 ships"]})
        self.assertEqual(r.entry["until"], [{"kind": "version_gte", "arg": "2.0"}])
        r = ops.add(self.root, {"text": "Freeze legacy.", "why": "Audit.", "global_": True, "distinct": True, "until": ["the client approves the design"]})
        self.assertEqual(r.entry["until"][0]["kind"], "manual")


class BranchMergeTest(RepoCase):
    def test_notes_from_two_branches_survive_a_conflicted_merge(self):
        from tests.helpers import git
        self.write("CLAUDE.md", "# App\n")
        ops.add(self.root, {"text": "Timestamps are stored in UTC.", "why": "Reports broke.", "global_": True})
        self.commit("base")
        git(self.root, "checkout", "-q", "-b", "a")
        ops.add(self.root, {"text": "Money is integer cents.", "why": "Float rounding bugs.", "global_": True})
        self.commit("a")
        git(self.root, "checkout", "-q", "main")
        ops.add(self.root, {"text": "Use Postgres, not MySQL.", "why": "We need JSONB.", "global_": True})
        self.commit("main")
        import subprocess
        subprocess.run(["git", "merge", "-q", "a"], cwd=self.root, capture_output=True)  # conflicts
        self.assertIn("<<<<<<<", self.read(".claude/lore/ledger.json"))
        ops.refresh(self.root)
        led = json.loads(self.read(".claude/lore/ledger.json"))
        texts = sorted(e["text"] for e in led["entries"])
        self.assertEqual(texts, ["Money is integer cents.", "Timestamps are stored in UTC.", "Use Postgres, not MySQL."])
        self.assertEqual(len({e["id"] for e in led["entries"]}), 3)  # the clashing id was renumbered
        cm = self.read("CLAUDE.md")
        self.assertNotIn("<<<<<<<", cm)
        self.assertNotIn(">>>>>>>", cm)
        for t in texts:
            self.assertEqual(cm.count(t), 1)

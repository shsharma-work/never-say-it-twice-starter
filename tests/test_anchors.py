"""Stale detection: moved files, renamed symbols and scripts; refresh repairs notes and flags lines."""
import os
import unittest

from tests.helpers import RepoCase, git
from lore import anchors, ops, store


class AnchorsTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.write("config/settings.yaml", "port: 8080\n")
        self.write("app/util.py", "def format_date(d):\n    return d\n")
        self.write("package.json", '{"name":"x","scripts":{"test:unit":"node --test"}}\n')
        self.write("CLAUDE.md", "# App\n\n- Settings live in `config/settings.yaml`.\n- Run `npm run test:unit` for unit tests.\n- Create `docs/new.md` when adding a page.\n")
        self.commit("init")

    def test_extract(self):
        got = anchors.extract(self.root, "Edit `config/settings.yaml` and `app/util.py#format_date`; run npm run test:unit.")
        kinds = {(a["kind"], a["value"]) for a in got}
        self.assertIn(("path", "config/settings.yaml"), kinds)
        self.assertIn(("symbol", "app/util.py#format_date"), kinds)
        self.assertIn(("script", "package.json#test:unit"), kinds)

    def test_ledger_note_is_repaired_after_git_mv(self):
        r = ops.add(self.root, {"text": "Ports are set in config/settings.yaml only.", "why": "One source of truth.", "global_": True})
        self.assertEqual(r.code, 0, r.message)
        git(self.root, "mv", "config", "conf")
        self.commit("move config")
        rep = ops.refresh(self.root)
        self.assertEqual(len(rep["repaired"]), 1)
        e = store.load_ledger(self.root)["entries"][0]
        self.assertIn("conf/settings.yaml", e["text"])
        self.assertIn("conf/settings.yaml", self.read("CLAUDE.md"))
        self.assertTrue(any("git rename" in h["change"] for h in e["history"]))

    def test_hand_written_line_gets_exact_fix_command(self):
        git(self.root, "mv", "config/settings.yaml", "config/app.yaml")
        self.commit("rename settings")
        stale, _ = ops.audit_lines(self.root)
        refs = {s["ref"]: s for s in stale}
        self.assertIn("CLAUDE.md:3", refs)
        self.assertIn("config/app.yaml", refs["CLAUDE.md:3"]["command"])
        self.assertNotIn("CLAUDE.md:5", refs)  # docs/new.md never existed: not stale

    def test_renamed_script_and_symbol(self):
        self.write("package.json", '{"name":"x","scripts":{"test:fast":"node --test"}}\n')
        self.write("app/util.py", "def fmt_date(d):\n    return d\n")
        self.commit("renames")
        fix = anchors.repair(self.root, {"kind": "script", "value": "package.json#test:unit"})
        self.assertEqual(fix["new"], "test:fast")
        fix = anchors.repair(self.root, {"kind": "symbol", "value": "app/util.py#format_date"})
        self.assertEqual(fix["new"], "fmt_date")

    def test_deleted_file_makes_note_suspect(self):
        ops.add(self.root, {"text": "Ports are set in config/settings.yaml only.", "why": "One place.", "global_": True})
        git(self.root, "rm", "-q", "-r", "config")
        self.commit("drop config")
        rep = ops.refresh(self.root)
        self.assertEqual(len(rep["suspect"]), 1)
        self.assertIn("needs checking", self.read("CLAUDE.md"))


if __name__ == "__main__":
    unittest.main()


class AutoFixTest(RepoCase):
    def test_refresh_fixes_moved_path_and_moves_folder_line(self):
        self.write("config/settings.yaml", "port: 8080\n")
        self.write("migrations/0001.sql", "x\n")
        self.write("CLAUDE.md", "# App\n\n- Settings live in `config/settings.yaml`.\n- In `migrations/`, use snake_case table names.\n- Create `docs/new.md` for pages.\n")
        self.commit("init")
        git(self.root, "mv", "config", "conf")
        self.commit("move")
        rep = ops.refresh(self.root)
        cm = self.read("CLAUDE.md")
        self.assertIn("`conf/settings.yaml`", cm)
        self.assertNotIn("config/settings.yaml", cm)
        self.assertNotIn("snake_case", cm)
        self.assertIn("snake_case", self.read(".claude/rules/migrations.md"))
        self.assertIn("docs/new.md", cm)  # never existed: left alone
        self.assertEqual(len(rep["line_fixed"]), 1)
        self.assertEqual(len(rep["moved"]), 1)
        self.assertIn("kept up to date", self.read(".claude/lore/LORE.md"))
        # idempotent
        rep2 = ops.refresh(self.root)
        self.assertEqual(rep2["line_fixed"] + rep2["moved"], [])


class CommandPathTest(RepoCase):
    def test_path_inside_backticked_command_is_fixed(self):
        self.write("scripts/seed.mjs", "x\n")
        self.write("CLAUDE.md", "# App\n\n- Seed the database with `node scripts/seed.mjs`.\n")
        self.commit("init")
        git(self.root, "mkdir", "-p", "tools/db") if False else os.makedirs(os.path.join(self.root, "tools/db"), exist_ok=True)
        git(self.root, "mv", "scripts/seed.mjs", "tools/db/seed.mjs")
        self.commit("move seed")
        ops.refresh(self.root)
        self.assertIn("`node tools/db/seed.mjs`", self.read("CLAUDE.md"))


class WrongFolderTest(RepoCase):
    def test_file_inside_a_folder_is_not_misplaced(self):
        self.write("config/settings.yaml", "x\n")
        self.write("migrations/0001.sql", "x\n")
        self.write("CLAUDE.md", "# App\n\n- Settings live in `config/settings.yaml`.\n- In `migrations/`, use snake_case table names.\n")
        self.commit()
        _, wrong = ops.audit_lines(self.root)
        self.assertEqual([w["dir"] for w in wrong], ["migrations"])

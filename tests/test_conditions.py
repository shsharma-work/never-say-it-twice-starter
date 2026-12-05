"""End conditions against real temp git repos."""
import unittest

from tests.helpers import RepoCase, git
from lore import conditions as c


class ConditionsTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.write("a.txt", "a\n")
        self.commit("init")

    def cond(self, spec):
        x = c.parse(spec)
        c.snapshot(self.root, x)
        return x

    def branch_with_work(self, name):
        git(self.root, "checkout", "-q", "-b", name)
        self.write(name + ".txt", "work\n")
        self.commit("work on " + name)
        git(self.root, "checkout", "-q", "main")

    def test_merge_commit(self):
        self.branch_with_work("feat")
        x = self.cond("branch_merged:feat")
        self.assertFalse(c.evaluate(self.root, x)[0])
        self.write("b.txt", "b\n")
        self.commit("main moves")
        git(self.root, "merge", "-q", "--no-ff", "feat", "-m", "Merge branch 'feat'")
        self.assertTrue(c.evaluate(self.root, x)[0])

    def test_fast_forward(self):
        self.branch_with_work("ff")
        x = self.cond("branch_merged:ff")
        git(self.root, "merge", "-q", "--ff-only", "ff")
        self.assertTrue(c.evaluate(self.root, x)[0])

    def test_squash_merge(self):
        self.branch_with_work("sq")
        x = self.cond("branch_merged:sq")
        git(self.root, "merge", "-q", "--squash", "sq")
        self.commit("Add the thing (#12)")
        met, ev = c.evaluate(self.root, x)
        self.assertTrue(met, ev)

    def test_branch_created_later_and_empty_is_not_merged(self):
        x = self.cond("branch_merged:later")
        git(self.root, "branch", "later")  # points at HEAD, no work
        self.assertFalse(c.evaluate(self.root, x)[0])

    def test_deleted_branch_is_suspect(self):
        self.branch_with_work("gone")
        x = self.cond("branch_merged:gone")
        git(self.root, "branch", "-D", "gone")
        met, why = c.evaluate(self.root, x)
        self.assertIsNone(met)
        self.assertIn("no longer exists", why)

    def test_date(self):
        import os
        x = self.cond("date:2026-12-20")
        os.environ["LORE_TODAY"] = "2026-12-19"
        self.assertFalse(c.evaluate(self.root, x)[0])
        os.environ["LORE_TODAY"] = "2026-12-20"
        self.assertTrue(c.evaluate(self.root, x)[0])

    def test_version_tag_text_file(self):
        self.write("package.json", '{"name":"x","version":"1.9.0"}')
        v = self.cond("version_gte:2.0.0")
        self.assertFalse(c.evaluate(self.root, v)[0])
        self.write("package.json", '{"name":"x","version":"2.0.1"}')
        self.assertTrue(c.evaluate(self.root, v)[0])
        t = self.cond("tag:v2.*")
        self.assertFalse(c.evaluate(self.root, t)[0])
        git(self.root, "tag", "v2.0.0")
        self.assertTrue(c.evaluate(self.root, t)[0])
        tp = self.cond("text_present:^## 2\\.0\\.0@CHANGELOG.md")
        self.assertFalse(c.evaluate(self.root, tp)[0])
        self.write("CHANGELOG.md", "# Changes\n\n## 2.0.0\n")
        self.assertTrue(c.evaluate(self.root, tp)[0])
        fa = self.cond("file_absent:a.txt")
        self.assertFalse(c.evaluate(self.root, fa)[0])
        git(self.root, "rm", "-q", "a.txt")
        self.assertTrue(c.evaluate(self.root, fa)[0])

    def test_bad_specs(self):
        for bad in ("nope", "weird:x", "date:tomorrow", "text_present:no-at-sign"):
            with self.assertRaises(ValueError):
                c.parse(bad)


if __name__ == "__main__":
    unittest.main()

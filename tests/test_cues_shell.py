import unittest

from tests.helpers import RepoCase  # noqa: F401
from lore import cues, shell

STRONG = [
    "By the way, Priya and I agreed on Monday that timestamps are stored in UTC, because reports broke across timezones.",
    "Quick note: the team went with Postgres over MySQL last sprint, Omar's call, because we need JSONB.",
    "Let's keep money as integer cents; Dana found float rounding bugs in invoices.",
    "Don't touch legacy/billing.py until the billing-rewrite branch is merged; Sam is rewriting it.",
    "From now on we use httpx instead of requests because requests has no async support.",
    "You pushed to main again! I told you not to.",
    "Last deploy broke because migrations weren't run before restarting. Keep that in mind.",
    "Never edit an existing migration in migrations/, always add a new one, otherwise prod breaks.",
]
WEAK_OR_MORE = [
    "When we cut a release, always update CHANGELOG.md first.",
    "Before every commit, run make lint.",
    "We switched to httpx, use it from now on.",
]
NONE = [
    "Does format_date always return UTC?",
    "What if we used Postgres?",
    "Add a created_at field to the Order model.",
    "Run the tests.",
    "Summarize the README.",
    "Fix the typo in README.md",
    "ok",
]


class CuesTest(unittest.TestCase):
    def test_strong(self):
        for p in STRONG:
            self.assertEqual(cues.detect(p)["strength"], "strong", p)

    def test_weak_or_strong(self):
        for p in WEAK_OR_MORE:
            self.assertIn(cues.detect(p)["strength"], ("weak", "strong"), p)

    def test_none(self):
        for p in NONE:
            self.assertIsNone(cues.detect(p)["strength"], p)

    def test_families(self):
        self.assertIn("retirement", cues.detect("The billing rewrite is merged now, so the freeze is over.")["families"])
        self.assertIn("override", cues.detect("Go ahead and run pip install this time, I know.")["families"])
        self.assertIn("correction", cues.detect("I told you not to push to main.")["families"])


class ShellTest(unittest.TestCase):
    def test_segments_unwrap(self):
        for cmd in ("pip install x", "sudo pip install x", 'bash -c "pip install x"', "cd a && pip install x",
                    "FOO=1 pip install x", "timeout 30 pip install x", "echo hi; pip install x | tee log", "env A=1 pip install x"):
            self.assertIn("pip install x", shell.segments(cmd), cmd)

    def test_quotes_are_one_word(self):
        self.assertEqual(shell.segments('echo "pip install is banned"'), ["echo pip install is banned"])

    def test_only_lore(self):
        ok = ['lore add --text "a > b" --why "c"', "lore add --text a --why b && lore list", "lore add --help 2>&1 | head -40",
              'lore add --text "Use \\`x\\`" --why y; lore check', 'lore add --text a --why b; echo "exit=$?"']
        bad = ["lore add --text a && rm -rf x", "lore list > notes.txt", "lore add --text $(whoami)", "ls && lore list",
               "lore list | sh", 'lore add --text a; bash -c "rm x"']
        for c in ok:
            self.assertTrue(shell.only_program(c, "lore"), c)
        for c in bad:
            self.assertFalse(shell.only_program(c, "lore"), c)

    def test_write_targets(self):
        self.assertIn("legacy/a.py", shell.write_targets("echo x > legacy/a.py"))
        self.assertIn("legacy/a.py", shell.write_targets("sed -i 's/a/b/' legacy/a.py"))
        self.assertIn("legacy/a.py", shell.write_targets("rm -f legacy/a.py"))

    def test_single_simple(self):
        self.assertTrue(shell.is_single_simple('lore add --text "a; b" --why "c && d"', "lore"))
        self.assertFalse(shell.is_single_simple("lore add --text a && rm -rf x", "lore"))
        self.assertFalse(shell.is_single_simple("lore add --text $(cat x)", "lore"))
        self.assertFalse(shell.is_single_simple("lore list > out.txt", "lore"))
        self.assertTrue(shell.is_single_simple('lore add --text "Use \\`httpx\\` not \\`requests\\`." --why "async"', "lore"))
        self.assertTrue(shell.is_single_simple("lore add --text 'Use `httpx`.' --why x", "lore"))
        self.assertFalse(shell.is_single_simple('lore add --text "`whoami`" --why x', "lore"))
        self.assertFalse(shell.is_single_simple('lore add --text "${HOME}" --why x', "lore"))


if __name__ == "__main__":
    unittest.main()

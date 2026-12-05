import unittest

from tests.helpers import RepoCase  # noqa: F401
from lore import textsim as t


class TextSimTest(unittest.TestCase):
    def test_same_rule_other_words_needs_decision_or_is_duplicate(self):
        k, _ = t.classify("Use pnpm for packages.", "We use pnpm, not npm, for packages.")
        self.assertIn(k, (t.DUPLICATE, t.SIMILAR))

    def test_exact_restatement_is_duplicate(self):
        k, _ = t.classify("Timestamps are stored in UTC.", "Timestamps are stored in UTC")
        self.assertEqual(k, t.DUPLICATE)

    def test_contradiction_is_caught(self):
        self.assertTrue(t.contradicts("Use `requests` for HTTP calls.", "Use httpx instead of requests."))
        k, _ = t.classify("Use `requests` for HTTP calls.", "We switched to httpx; use httpx instead of requests.")
        self.assertEqual(k, t.SIMILAR)

    def test_unrelated(self):
        k, _ = t.classify("Timestamps are stored in UTC.", "Use pnpm, not npm.")
        self.assertEqual(k, t.UNRELATED)

    def test_negation_is_not_duplicate(self):
        k, _ = t.classify("Run the migrations before restarting.", "Don't run the migrations before restarting.")
        self.assertNotEqual(k, t.DUPLICATE)


if __name__ == "__main__":
    unittest.main()

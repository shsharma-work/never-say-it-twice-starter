import unittest

from tests.helpers import RepoCase, fake  # noqa: F401  (sets sys.path)
from lore import secrets

SECRETS = [
    fake("sk-ant-", "api03-", "Zx9QwErTyUiOpAsDfGhJkLzXcVbNm1234567"),
    fake("sk_", "live_", "51HxAbCdEfGhIjKlMnOpQrStUv"),
    fake("gh", "p_", "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"),
    fake("AKIA", "IOSFODNN7EXAMPLE"),
    fake("xox", "b-", "123456789012-abcdefghijkl"),
    fake("AIza", "SyA1234567890abcdefghijklmnopqrstuv"),
    fake("eyJhbGciOiJIUzI1NiJ9", ".", "eyJzdWIiOiIxMjM0NTY3ODkwIn0", ".", "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"),
    fake("-----BEGIN RSA ", "PRIVATE KEY-----"),
    fake("postgres://admin:", "S3cretPw", "@db.internal:5432/app"),
    fake("Bearer ", "abcdefghijklmnopqrstuvwxyz123456"),
    fake("API_KEY=", "abc123def456ghi"),
    fake("password: ", "hunter22x"),
    fake("the staging password is ", "adam111"),
    fake("token was ", "qwerty9876"),
    fake("use this: ", "Q2x9vR7tLm3pZ8wN4kY6hB1cD5fG0jS"),
]
HARMLESS = [
    "Commit 3f2a9c1d4e5b6a7c8d9e0f1a2b3c4d5e6f7a8b9c fixed it.",
    "Request id 123e4567-e89b-12d3-a456-426614174000 failed.",
    "The password is stored in .env as DB_PASSWORD.",
    "Tokens are rotated weekly by the platform team.",
    "Use src/components/forms/inputs/TextField.tsx for inputs.",
    "Run npm run test:unit before pushing.",
    "API keys are never committed; they live in the vault.",
    "The secret is kept in 1Password under Staging.",
    "Set PASSWORD=${DB_PASSWORD} in compose files.",
    "Use pnpm instead of npm because of the lockfile.",
    "Timestamps are stored in UTC.",
    "The token is required for the deploy step.",
    "Read the API key from process.env.STRIPE_KEY.",
    "Build artifacts go to dist/assets/images/icons/.",
    "Never run pip install directly; use make deps.",
]


class SecretsTest(RepoCase):
    def test_every_secret_is_caught(self):
        missed = [s for s in SECRETS if not secrets.find(s)]
        self.assertEqual(missed, [], "missed secrets")

    def test_harmless_text_passes(self):
        flagged = [(h, secrets.find(h)) for h in HARMLESS if secrets.find(h)]
        self.assertLessEqual(len(flagged), 1, flagged)

    def test_env_values_are_caught_and_masked(self):
        val = fake("pr0d-", "Db-", "V4lue")
        self.write(".env", "DB_PASSWORD=%s\nDEBUG=true\n" % val)
        text = "connect with %s please" % val
        self.assertIn("a value from your .env file", secrets.find(text, self.root))
        self.assertNotIn(val, secrets.mask(text, self.root))

    def test_mask_removes_values(self):
        for s in SECRETS:
            self.assertFalse(secrets.find(secrets.mask("x " + s + " y")), s)


if __name__ == "__main__":
    unittest.main()

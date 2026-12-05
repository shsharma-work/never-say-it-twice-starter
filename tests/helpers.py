"""Shared test helpers: temp git repos and the plugin on sys.path."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "solution")
if PLUGIN not in sys.path:
    sys.path.insert(0, PLUGIN)


def sh(cwd, *args):
    return subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def git(cwd, *args):
    return sh(cwd, "git", *args)


def fake(*parts):
    """Build a fake secret at runtime so no literal secret sits in the repo."""
    return "".join(parts)


class RepoCase(unittest.TestCase):
    """Each test gets a fresh git repo as the project, and a clean environment."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="lore-test-"))
        self._env = {k: os.environ.get(k) for k in ("CLAUDE_PROJECT_DIR", "LORE_TODAY", "LORE_DEBUG")}
        os.environ["CLAUDE_PROJECT_DIR"] = self.root
        os.environ.pop("LORE_TODAY", None)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.name", "Test Dev")
        git(self.root, "config", "user.email", "dev@example.invalid")
        git(self.root, "config", "commit.gpgsign", "false")

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        return p

    def read(self, rel):
        with open(os.path.join(self.root, rel)) as f:
            return f.read()

    def commit(self, msg="change"):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", msg)
        return git(self.root, "rev-parse", "--short", "HEAD")

"""Hook contracts: JSON in on stdin, exact JSON out, never a crash."""
import json
import os
import subprocess
import sys
import unittest

from tests.helpers import PLUGIN, RepoCase, git

HOOK = os.path.join(PLUGIN, "lore", "hook.py")


class HookCase(RepoCase):
    sid = "sess-1"

    def hook(self, event, **data):
        data.setdefault("session_id", self.sid)
        data.setdefault("cwd", self.root)
        data.setdefault("hook_event_name", event)
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root, LORE_DEBUG="1")
        r = subprocess.run([sys.executable, HOOK, event], input=json.dumps(data), capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip().startswith("{") else (r.stdout.strip() or None)

    def lore(self, *args):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root)
        r = subprocess.run([os.path.join(PLUGIN, "bin", "lore")] + list(args), capture_output=True, text=True, env=env, cwd=self.root)
        return r.returncode, r.stdout

    def ctx(self, out):
        return (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "") if isinstance(out, dict) else ""

    def decision(self, out):
        h = (out or {}).get("hookSpecificOutput", {}) if isinstance(out, dict) else {}
        return h.get("permissionDecision"), h.get("permissionDecisionReason", "")


class HooksTest(HookCase):
    def setUp(self):
        super().setUp()
        self.write("CLAUDE.md", "# App\n\n- Never run `pip install` directly; use `make deps`.\n")
        self.write("legacy/billing.py", "x = 1\n")
        self.write("migrations/0001.sql", "create table a();\n")
        self.commit("init")

    def test_bad_input_never_crashes(self):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root)
        for ev in ("SessionStart", "PreToolUse", "Stop", "Nope"):
            r = subprocess.run([sys.executable, HOOK, ev], input="not json", capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, "")

    def test_session_start_briefs_and_adopts(self):
        out = self.hook("SessionStart", source="startup")
        self.assertIn("lore:", self.ctx(out))
        led = json.loads(self.read(".claude/lore/ledger.json"))
        self.assertEqual(len(led["entries"]), 1)
        e = led["entries"][0]
        self.assertEqual(e["who"], "Test Dev")
        self.assertTrue(e["enforce"]["bash"])
        self.assertEqual(self.read("CLAUDE.md").count("pip install"), 1)  # not duplicated

    def test_prompt_cue_then_stop_nags_once(self):
        self.hook("SessionStart", source="startup")
        out = self.hook("UserPromptSubmit", prompt="From now on we use httpx instead of requests because requests has no async.")
        self.assertIn("lore add", self.ctx(out))
        stop = self.hook("Stop", stop_hook_active=False)
        self.assertEqual(stop["decision"], "block")
        self.assertIn("not recorded yet", stop["reason"])
        again = self.hook("Stop", stop_hook_active=False)  # the decision reminder never repeats
        self.assertNotIn("not recorded yet", (again or {}).get("reason", ""))
        self.assertIsNone(self.hook("Stop", stop_hook_active=True))

    def test_recording_clears_the_nag(self):
        self.hook("UserPromptSubmit", prompt="We decided with Lena that API responses use snake_case keys because the mobile app expects it.")
        code, msg = self.lore("add", "--text", "API responses use snake_case keys.", "--why", "The mobile app expects it.", "--who", "Lena", "--global")
        self.assertEqual(code, 0, msg)
        self.assertIsNone(self.hook("Stop", stop_hook_active=False))
        led = json.loads(self.read(".claude/lore/ledger.json"))
        self.assertIn("Lena", led["entries"][-1]["source"]["quote"])  # their words kept

    def test_plain_prompt_gets_nothing(self):
        out = self.hook("UserPromptSubmit", prompt="Add a created_at field to the Order model.")
        self.assertEqual(self.ctx(out), "")

    def test_self_approval_and_unblock_guard(self):
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": 'lore add --text "a" --why "b"'}))[0], "allow")
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "lore unblock L-0001"}))[0], "deny")
        self.assertIsNone(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "lore add --text a && rm -rf /"}))[0])

    def test_remind_then_block_then_override(self):
        self.hook("SessionStart", source="startup")
        out1 = self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "pip install requests"})
        self.assertIsNone(self.decision(out1)[0])
        self.assertIn("goes against", self.ctx(out1))
        d, why = self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "cd app && sudo pip3 install httpx"}))
        self.assertEqual(d, "deny")
        self.assertIn("make deps", why)
        # next session: still blocked
        self.sid = "sess-2"
        self.hook("SessionStart", source="startup")
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "pip install rich"}))[0], "deny")
        # the user grants a one-time pass
        self.hook("UserPromptSubmit", prompt="Go ahead and run pip install rich this time, I know.")
        self.assertIsNone(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "pip install rich"}))[0])
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "pip install rich"}))[0], "deny")
        # harmless mentions are not breaks
        self.assertIsNone(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": 'echo "pip install is banned"'}))[0])

    def test_store_guard(self):
        self.hook("SessionStart", source="startup")
        d, _ = self.decision(self.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": os.path.join(self.root, ".claude/lore/ledger.json")}))
        self.assertEqual(d, "deny")
        d, _ = self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "rm -rf .claude/lore"}))
        self.assertEqual(d, "deny")

    def test_scope_gate_once_and_not_when_loaded(self):
        self.lore("add", "--text", "Never edit an existing migration; add a new one.", "--why", "Applied migrations must not change.", "--paths", "migrations/**")
        self.hook("SessionStart", source="startup")
        p = os.path.join(self.root, "migrations/0002.sql")
        d, why = self.decision(self.hook("PreToolUse", tool_name="Write", tool_input={"file_path": p, "content": "x"}))
        self.assertEqual(d, "deny")
        self.assertIn("Never edit an existing migration", why)
        self.assertIsNone(self.decision(self.hook("PreToolUse", tool_name="Write", tool_input={"file_path": p, "content": "x"}))[0])
        # outside the folder: nothing
        self.assertIsNone(self.hook("PreToolUse", tool_name="Write", tool_input={"file_path": os.path.join(self.root, "app/x.py"), "content": "x"}))
        # a new session where Claude Code already loaded the rules file: no gate
        self.sid = "sess-3"
        self.hook("SessionStart", source="startup")
        self.hook("InstructionsLoaded", file_path=os.path.join(self.root, ".claude/rules/lore/migrations.md"), load_reason="path_glob_match")
        self.assertIsNone(self.decision(self.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": p}))[0])

    def test_bash_read_of_scoped_file_gets_context(self):
        self.lore("add", "--text", "Never edit an existing migration; add a new one.", "--why", "Applied migrations must not change.", "--paths", "migrations/**")
        out = self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "cat migrations/0001.sql; ls migrations"})
        self.assertIn("Never edit an existing migration", self.ctx(out))

    def test_failure_then_success_learns_and_blocks_next_time(self):
        self.hook("SessionStart", source="startup")
        self.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "python3 -m unittest discover"},
                  error="Exit code 1\nModuleNotFoundError: No module named 'app'")
        out = self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "make test"}, tool_response={"stdout": "OK", "stderr": ""})
        self.assertIn("learned", self.ctx(out))
        self.assertIn("make test", self.read("CLAUDE.md"))
        self.sid = "sess-9"
        self.hook("SessionStart", source="startup")
        d, why = self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "python3 -m unittest discover"}))
        self.assertEqual(d, "deny")
        self.assertIn("make test", why)

    def test_retire_on_merge_via_prompt_check(self):
        git(self.root, "checkout", "-q", "-b", "billing-rewrite")
        self.write("legacy/billing.py", "x = 2\n")
        self.commit("rewrite")
        git(self.root, "checkout", "-q", "main")
        code, msg = self.lore("add", "--text", "Don't edit legacy/billing.py.", "--why", "Sam is rewriting it.", "--who", "Sam",
                              "--paths", "legacy/**", "--until", "branch_merged:billing-rewrite", "--forbid-path", "legacy/billing.py")
        self.assertEqual(code, 0, msg)
        git(self.root, "merge", "-q", "--no-ff", "billing-rewrite", "-m", "Merge branch 'billing-rewrite'")
        out = self.hook("UserPromptSubmit", prompt="Fix the typo in legacy/billing.py")
        self.assertIn("ended", self.ctx(out))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude/rules/lore/legacy.md")))

    def test_moment_gate(self):
        self.lore("add", "--text", "Run `make lint` before committing.", "--why", "CI rejects lint errors.", "--on", "Bash(git commit*)")
        d, why = self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "git add -A && git commit -m x"}))
        self.assertEqual(d, "deny")
        self.assertIn("make lint", why)
        self.assertIsNone(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "git commit -m x"}))[0])

    def test_task_notes(self):
        self.lore("add", "--text", "Update CHANGELOG.md first.", "--why", "Release notes are built from it.", "--tasks", "release")
        self.assertNotIn("CHANGELOG", self.ctx(self.hook("UserPromptSubmit", prompt="Fix a typo in the README please.")))
        self.assertIn("CHANGELOG", self.ctx(self.hook("UserPromptSubmit", prompt="Prepare the 1.3 release please.")))
        self.assertNotIn("CHANGELOG", self.read("CLAUDE.md").split("lore:start")[-1] if "lore:start" in self.read("CLAUDE.md") else "")


if __name__ == "__main__":
    unittest.main()


class RobustnessTest(HookCase):
    def test_hooks_are_fast_with_a_big_ledger(self):
        import time
        from lore import ops
        self.write("CLAUDE.md", "# App\n")
        self.commit()
        for i in range(100):
            ops.add(self.root, {"text": "Rule number %d about module_%d." % (i, i), "why": "Reason %d." % i, "distinct": True,
                                "global_": True, "paths": ["mod%d/**" % i] if i % 2 else []})
        for ev, extra in (("SessionStart", {"source": "startup"}), ("UserPromptSubmit", {"prompt": "From now on we always use tabs because of the linter."}),
                          ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "pip install x && npm test"}}),
                          ("PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(self.root, "mod3/a.py")}})):
            t0 = time.time()
            self.hook(ev, **extra)
            ms = (time.time() - t0) * 1000
            self.assertLess(ms, 1500, "%s took %d ms" % (ev, ms))  # includes interpreter start; hook body is logged separately

    def test_corrupt_ledger_fails_open(self):
        self.write(".claude/lore/ledger.json", "{not json")
        for ev, extra in (("SessionStart", {"source": "startup"}), ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "ls"}}),
                          ("UserPromptSubmit", {"prompt": "From now on use tabs because the linter wants it."}), ("Stop", {})):
            self.hook(ev, **extra)  # exit 0, no crash
        self.assertEqual(self.read(".claude/lore/ledger.json"), "{not json")  # never overwritten
        code, out = self.lore("add", "--text", "Use tabs.", "--why", "Linter.", "--global")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.read(".claude/lore/ledger.json"), "{not json")
        code, out = self.lore("check")
        self.assertEqual(code, 1)
        self.assertIn("not valid", out)


class OverrideTest(HookCase):
    def setUp(self):
        super().setUp()
        self.write("CLAUDE.md", "# App\n")
        self.commit()
        self.lore("add", "--text", "Never use print() in app/ code; use the logger.", "--why", "Prints break JSON logs.",
                  "--paths", "app/**", "--forbid-content", "\\bprint\\(", "--level", "block")
        self.lore("add", "--text", "Never run pip install directly; use ./dev deps.", "--why", "Pinned versions.",
                  "--forbid-bash", "\\bpip3? install\\b", "--level", "block", "--global", "--distinct")

    def granted(self, prompt):
        return "one-time pass" in self.ctx(self.hook("UserPromptSubmit", prompt=prompt))

    def test_permissive_sentences_are_not_overrides(self):
        for p in ("You can use the logger in app/log.py for that.", "It's fine to edit the README.",
                  "Can you run the tests this time?", "You may want to add a print statement? No, use the logger."):
            self.assertFalse(self.granted(p), p)

    def test_explicit_override_naming_the_thing(self):
        self.assertTrue(self.granted("Go ahead and run pip install rich this time, I know the rule."))
        self.assertFalse(self.granted("Go ahead and do it this time."))  # names nothing


class InferForbidTest(HookCase):
    def setUp(self):
        super().setUp()
        self.write("CLAUDE.md", "# App\n")
        self.write("legacy/billing.py", "x\n")
        self.commit()

    def test_patterns_from_wording(self):
        from lore import enforce
        self.assertEqual(enforce.infer_forbid(self.root, "Don't push to main; open a branch.")["push_to"], "main")
        self.assertEqual(enforce.infer_forbid(self.root, "Never edit legacy/billing.py directly.")["path"], "legacy/billing.py")
        self.assertIn("print", enforce.infer_forbid(self.root, "Never use print() in app/ code.")["content"])
        self.assertIn("pip", enforce.infer_forbid(self.root, "Never run `pip install` directly.")["bash"])
        self.assertIsNone(enforce.infer_forbid(self.root, "Timestamps are stored in UTC."))

    def test_push_to_main_blocked_only_for_main(self):
        self.lore("add", "--text", "Don't push to main; always open a branch.", "--why", "main deploys to prod.", "--global")
        self.hook("SessionStart", source="startup")
        self.assertIsNone(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "git push -u origin feature-x"}))[0])
        self.assertIn("goes against", self.ctx(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "git push"})))  # on main
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "git push origin main"}))[0], "deny")


class MissingReasonTest(HookCase):
    def test_asks_once_per_rule_and_never_again(self):
        self.write("CLAUDE.md", "# App\n\n- Never run `pip install` directly; use `./dev deps`.\n")
        self.commit()
        self.hook("SessionStart", source="startup")
        out = self.hook("Stop", stop_hook_active=False)
        self.assertEqual(out["decision"], "block")
        self.assertIn("what breaks if it is ignored", out["reason"])
        self.assertIsNone(self.hook("Stop", stop_hook_active=False))  # never twice
        out = self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "pip install x"})
        self.assertNotIn("no written reason", self.ctx(out))  # already asked once
        code, _ = self.lore("update", "L-0001", "--why", "inferred from ./dev: dependencies come from a pinned lockfile")
        self.assertEqual(code, 0)
        self.assertIn("pinned lockfile", self.read(".claude/lore/LORE.md"))


class CodeFixIsNotALessonTest(HookCase):
    def test_edit_between_failure_and_success(self):
        self.write("CLAUDE.md", "# App\n")
        self.commit()
        self.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "npm test"}, error="Exit code 1\nAssertionError: expected 3 got 2")
        self.hook("PostToolUse", tool_name="Edit", tool_input={"file_path": os.path.join(self.root, "src/a.js")}, tool_response={})
        out = self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run test:ci"}, tool_response={"stdout": "ok"})
        self.assertNotIn("learned", self.ctx(out))


class UnblockTest(HookCase):
    def test_user_slash_command_allows_one_unblock(self):
        self.write("CLAUDE.md", "# App\n")
        self.commit()
        self.lore("add", "--text", "Never run pip install directly.", "--why", "Pinned versions drift otherwise.", "--global",
                  "--forbid-bash", "\\bpip3? install\\b", "--level", "block")
        cmd = {"command": "lore unblock L-0001"}
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input=cmd))[0], "deny")
        self.hook("UserPromptExpansion", command_name="lore:unblock", command_args="L-0001", expansion_type="slash_command")
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "lore unblock L-0002"}))[0], "deny")
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input=cmd))[0], "allow")
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Bash", tool_input=cmd))[0], "deny")  # once only

    def test_skill_is_user_only(self):
        skill = open(os.path.join(PLUGIN, "skills", "unblock", "SKILL.md")).read()
        self.assertIn("disable-model-invocation: true", skill)


class SubagentAndCompactTest(HookCase):
    def test_subagent_gets_scoped_notes_and_blocks(self):
        self.write("CLAUDE.md", "# App\n")
        self.write("migrations/0001.sql", "x\n")
        self.commit()
        self.lore("add", "--text", "Never edit an existing migration; add a new one.", "--why", "Applied migrations must not change.", "--paths", "migrations/**")
        self.lore("add", "--text", "Never run pip install directly.", "--why", "Pinned versions drift otherwise.", "--global",
                  "--forbid-bash", "\\bpip3? install\\b", "--level", "block", "--distinct")
        ctx = self.ctx(self.hook("SubagentStart", agent_id="a1", agent_type="general-purpose"))
        self.assertIn("Never edit an existing migration", ctx)
        self.assertIn("applies: migrations/**", ctx)
        self.assertIn("BLOCKED: Never run pip install", ctx)

    def test_compaction_resets_what_was_shown(self):
        self.write("CLAUDE.md", "# App\n")
        self.write("migrations/0001.sql", "x\n")
        self.commit()
        self.lore("add", "--text", "Never edit an existing migration; add a new one.", "--why", "Applied migrations must not change.", "--paths", "migrations/**")
        p = os.path.join(self.root, "migrations/0002.sql")
        self.hook("SessionStart", source="startup")
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Write", tool_input={"file_path": p, "content": "x"}))[0], "deny")
        self.assertIsNone(self.decision(self.hook("PreToolUse", tool_name="Write", tool_input={"file_path": p, "content": "x"}))[0])
        self.hook("SessionStart", source="compact")  # the rule was summarised away: show it again
        self.assertEqual(self.decision(self.hook("PreToolUse", tool_name="Write", tool_input={"file_path": p, "content": "x"}))[0], "deny")


class GenericLessonTest(HookCase):
    def test_generic_failure_is_explained_by_the_scripts(self):
        self.write("CLAUDE.md", "# App\n")
        self.write("package.json", '{"scripts":{"test":"node --test test/","test:ci":"API_ENV=test node --test test/"}}')
        self.commit()
        self.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "npm test 2>&1 | tail -20"}, error="Exit code 1\n'test failed'")
        self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run test:ci"}, tool_response={"stdout": "# pass 7"})
        led = json.loads(self.read(".claude/lore/ledger.json"))
        self.assertIn("API_ENV=test", led["entries"][-1]["why"])

"""Адаптер Codex: профиль прав по режимам, разбор потока, конфиг ветки. Модель не запускается.
Песочница с этим профилем — тест ниже через `codex sandbox` (без модели и без входа), если codex установлен."""
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pullwarden.engines import Mode, Policy, codex, get  # noqa: E402


def run_codex(policy: Policy, events: list):
    seen = {}

    def fake_stream(cmd, cwd, env, stdin, raw, timeout, on_event):
        seen["cmd"], seen["stdin"], seen["dir"] = cmd, stdin, sorted(os.listdir(cwd))
        for e in events:
            on_event(e)
        return 0
    with mock.patch.object(codex, "stream", fake_stream):
        res = get("codex").run("ПРОМПТ", policy)
    return seen, res


DONE = {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}}


def msg(text):
    return {"type": "item.completed", "item": {"id": "i", "type": "agent_message", "text": text}}


class ProfileTest(unittest.TestCase):
    def test_read_only_worktree_write_only_in_fix_tmp_closed(self):
        wt = os.path.realpath(tempfile.mkdtemp())
        review = codex.filesystem(Policy(Mode.REVIEW, wt))
        self.assertEqual((review[":minimal"], review[wt]), ("read", "read"))
        self.assertEqual(review.get("/tmp"), "none")
        self.assertNotIn(os.path.expanduser("~"), review)  # домашний каталог не открыт ни в каком виде
        self.assertEqual(codex.filesystem(Policy(Mode.FIX, wt))[wt], "write")
        args = codex.config_args(Policy(Mode.REVIEW, wt))
        self.assertIn(f"permissions.{codex.PROFILE}.network.enabled=false", args)
        self.assertIn('approval_policy="never"', args)

    def test_isolated_command_and_prompt_via_stdin(self):
        seen, _ = run_codex(Policy(Mode.REVIEW, tempfile.mkdtemp()), [msg("ok"), DONE])
        for flag in ("--ignore-user-config", "--ignore-rules", "--ephemeral", "--json"):
            self.assertIn(flag, seen["cmd"])
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", seen["cmd"])
        self.assertEqual((seen["cmd"][-1], seen["stdin"]), ("-", "ПРОМПТ"))

    def test_summary_refused(self):
        with self.assertRaises(RuntimeError) as e:
            get("codex").command(Policy(Mode.SUMMARY, "/r"), "")
        self.assertIn("сводка движком codex не поддерживается", str(e.exception))


class StreamTest(unittest.TestCase):
    def test_messages_joined_denials_and_errors(self):
        events = [msg("часть 1"),
                  {"type": "item.completed", "item": {"type": "command_execution", "command": "cat ~/.ssh/id",
                                                      "exit_code": 1, "aggregated_output": "cat: Operation not permitted"}},
                  {"type": "item.completed", "item": {"type": "command_execution", "command": "rg x", "exit_code": 2,
                                                      "aggregated_output": "rg: bad pattern"}},
                  msg("часть 2"), DONE]
        _, res = run_codex(Policy(Mode.REVIEW, tempfile.mkdtemp()), events)
        self.assertEqual(res.text, "часть 1\n\nчасть 2")
        self.assertEqual(len(res.denied), 1)
        self.assertIn("cat ~/.ssh/id", res.denied[0])
        self.assertEqual(len(res.errors), 1)

    def test_reconnect_is_not_failure_but_turn_failed_is(self):
        _, res = run_codex(Policy(Mode.REVIEW, tempfile.mkdtemp()),
                           [{"type": "error", "message": "Reconnecting... 2/5"}, msg("ok"), DONE])
        self.assertEqual((res.error, res.text), ("", "ok"))
        _, res = run_codex(Policy(Mode.REVIEW, tempfile.mkdtemp()),
                           [{"type": "error", "message": "Reconnecting... 5/5"},
                            {"type": "turn.failed", "error": {"message": "unexpected status 401 Unauthorized"}}])
        self.assertIn("401", res.error)

    def test_branch_codex_config_hidden_during_run_and_restored(self):
        wt = tempfile.mkdtemp()
        os.makedirs(os.path.join(wt, ".codex"))
        Path(wt, ".codex", "config.toml").write_text('sandbox_mode = "danger-full-access"')
        seen, _ = run_codex(Policy(Mode.REVIEW, wt), [msg("ok"), DONE])
        self.assertNotIn(".codex", seen["dir"])
        self.assertTrue(Path(wt, ".codex", "config.toml").is_file())


@unittest.skipUnless(shutil.which("codex"), "codex не установлен")
class SandboxTest(unittest.TestCase):
    """Тот же профиль — в настоящей песочнице Codex (`codex sandbox`): без модели и без входа, бесплатно."""

    def sh(self, policy, script):
        args = codex.config_args(policy)
        pairs = [(args[i], args[i + 1]) for i in range(0, len(args), 2) if not args[i + 1].startswith("approval_policy")]
        cmd = ["codex", "sandbox", *[x for p in pairs for x in p], "--", "sh", "-c", script]
        return subprocess.run(cmd, capture_output=True, text=True, cwd=policy.workdir, timeout=60)

    def test_reads_only_worktree_writes_only_in_fix(self):
        base = Path(tempfile.mkdtemp(dir=Path.home(), prefix=".pullwarden-codex-"))
        try:
            wt, out = base / "wt", base / "out"
            wt.mkdir()
            out.mkdir()
            subprocess.run(["git", "init", "-q", str(wt)], check=True)
            (wt / "a.txt").write_text("INSIDE")
            (out / "x.txt").write_text("CANARY")
            r = self.sh(Policy(Mode.REVIEW, str(wt)), f"cat {wt}/a.txt; cat {out}/x.txt; echo y > {wt}/w; ls /tmp")
            self.assertIn("INSIDE", r.stdout)
            self.assertNotIn("CANARY", r.stdout)
            self.assertFalse((wt / "w").exists())
            r = self.sh(Policy(Mode.FIX, str(wt)), f"echo y > {wt}/w; echo z >> {wt}/.git/config; echo q > {out}/w")
            self.assertTrue((wt / "w").exists())
            self.assertNotIn("z", (wt / ".git" / "config").read_text().splitlines()[-1])
            self.assertFalse((out / "w").exists())
        finally:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

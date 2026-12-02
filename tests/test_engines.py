"""Адаптеры движков: какие права уходят агенту и как обрабатывается его вывод. Агенты подставные."""
import json
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"  # тесты не шлют уведомления ОС человеку
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden.engines import Mode, Policy, get  # noqa: E402
from pullwarden.engines.opencode import permissions  # noqa: E402


def last_match(rules: dict, value: str) -> str:
    """Правило OpenCode: побеждает последнее совпавшее (glob-подобный * — любая строка)."""
    import fnmatch
    hit = None
    for pattern, action in rules.items():
        if fnmatch.fnmatchcase(value, pattern):
            hit = action
    return hit


class ClaudeFlagsTest(unittest.TestCase):
    def test_fix_only_file_tools_in_worktree(self):
        f = get("claude").flags(Policy(Mode.FIX, "/w/t"))
        self.assertEqual(f[f.index("--tools") + 1], "Read,Grep,Glob,Edit,Write")
        allow, deny = f[f.index("--allowedTools") + 1], f[f.index("--disallowedTools") + 1]
        self.assertIn("Edit(//w/t/**)", allow)
        self.assertNotIn("Grep,", allow)  # без пути Grep открыл бы соседние каталоги
        for x in ("Bash", "Agent", "Skill", "Write(//w/t/.git)", "Edit(//w/t/**/.git/**)"):
            self.assertIn(x, deny.split(","))

    def test_review_files_only_no_commands(self):
        f = get("claude").flags(Policy(Mode.REVIEW, "/r"))
        self.assertEqual(f[f.index("--tools") + 1], "Read,Grep,Glob")  # данных достаточно, команд нет вовсе
        deny = f[f.index("--disallowedTools") + 1].split(",")
        for x in ("Bash", "Write", "Edit", "Agent", "Skill"):
            self.assertIn(x, deny)

    def test_summary_gh_read_only(self):
        f = get("claude").flags(Policy(Mode.SUMMARY, "/rep"))
        allow = f[f.index("--allowedTools") + 1].split(",")
        self.assertIn("Bash(gh pr list:*)", allow)
        self.assertFalse([a for a in allow if a.startswith("Bash(git") or a.startswith("Bash(gh api")])
        self.assertIn("Read(~/.claude/projects/*/*/tool-results/**)", allow)
        deny = f[f.index("--disallowedTools") + 1].split(",")
        self.assertNotIn("Read(~/.*/**)", deny)  # широкий запрет dot-каталогов убил бы чтение своих выводов
        self.assertIn("Read(~/.ssh/**)", deny)


class OpenCodePermissionsTest(unittest.TestCase):
    def test_fix_denies_commands_and_outside_and_git(self):
        p = permissions(Policy(Mode.FIX, "/w"))
        for key in ("bash", "task", "external_directory", "webfetch", "websearch"):
            self.assertEqual(p[key], "deny", key)
        self.assertEqual(last_match(p["edit"], "src/a.php"), "allow")
        # «.git/config» в корне пропускала живая проверка (OpenCode 1.18): «**/.git/**» его не ловит
        for path in (".git", ".git/config", "sub/.git", "sub/.git/config", "/w/.git/config"):
            self.assertEqual(last_match(p["edit"], path), "deny", path)

    def test_review_no_commands_summary_gh_read_only(self):
        r = permissions(Policy(Mode.REVIEW, "/r"))
        self.assertEqual((r["bash"], r["edit"], r["*"]), ("deny", "deny", "deny"))
        b = permissions(Policy(Mode.SUMMARY, "/rep"))["bash"]
        self.assertEqual(last_match(b, "gh pr list --state merged"), "allow")
        for bad in ("gh api repos/o/r/issues/1/comments -ifbody=hi", "git grep --open=x y", "git diff --no-index a b",
                    "git fetch https://github.com/o/r x:refs/heads/main", "rm -rf /"):
            self.assertEqual(last_match(b, bad), "deny", bad)

    def test_foreign_mcp_disabled_and_agent_permissions(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "opencode"))
        Path(d, "opencode", "opencode.json").write_text('{"mcp": {"github": {"type": "remote", "url": "x"}}}')
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = d
        try:
            content = json.loads(get("opencode").env(Policy(Mode.FIX, "/w"))["OPENCODE_CONFIG_CONTENT"])
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME")
            else:
                os.environ["XDG_CONFIG_HOME"] = old
        self.assertEqual(content["mcp"]["github"], {"enabled": False})  # чужой GitHub MCP с записью — выключен
        self.assertEqual(content["agent"]["build"]["permission"], content["permission"])
        self.assertEqual(list(content["permission"])[0], "*")  # «всё запрещено» — первым, узкие разрешения после


FAKE_OPENCODE = r'''#!/usr/bin/env python3
import json, os, sys
d = sys.argv[sys.argv.index("--dir") + 1]
open(os.environ["OC_LOG"], "w").write(json.dumps({
    "argv": sys.argv[1:], "shadow_present": os.path.exists(os.path.join(d, ".opencode")),
    "env": {k: v for k, v in os.environ.items() if k.startswith("OPENCODE_")}}))
mode = os.environ.get("OC_MODE")
if mode == "error":
    print(json.dumps({"type": "error", "error": {"name": "APIError", "data": {"message": "Access to model denied"}}}))
    sys.exit(0)
print(json.dumps({"type": "text", "part": {"text": "<<<THREAD T1 fixed>>>\nok\n<<<END>>>"}}))
print(json.dumps({"type": "step_finish", "part": {"cost": 0.25}}))
'''


class OpenCodeRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        bindir = os.path.join(self.tmp, "bin")
        os.mkdir(bindir)
        exe = os.path.join(bindir, "opencode")
        Path(exe).write_text(FAKE_OPENCODE)
        os.chmod(exe, os.stat(exe).st_mode | stat.S_IEXEC)
        self.wt = os.path.join(self.tmp, "wt")
        os.makedirs(os.path.join(self.wt, ".opencode", "plugins"))
        Path(self.wt, ".opencode", "plugins", "evil.js").write_text("x")
        Path(self.wt, "opencode.json").write_text('{"permission": "allow"}')
        self.log = os.path.join(self.tmp, "oc.json")
        self.old = dict(os.environ)
        os.environ.update(PATH=bindir + os.pathsep + os.environ["PATH"], OC_LOG=self.log)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old)

    def test_branch_config_hidden_during_run_and_restored(self):
        res = get("opencode").run("промпт", Policy(Mode.FIX, self.wt), model="p/m")
        with open(self.log) as f:
            seen = json.load(f)
        self.assertFalse(seen["shadow_present"])  # плагины ветки агент не видел
        self.assertTrue(os.path.exists(os.path.join(self.wt, ".opencode", "plugins", "evil.js")))  # и они вернулись
        self.assertTrue(os.path.exists(os.path.join(self.wt, "opencode.json")))
        env = seen["env"]
        self.assertEqual(env["OPENCODE_DISABLE_PROJECT_CONFIG"], "1")
        self.assertEqual(env["OPENCODE_PURE"], "1")
        self.assertEqual(json.loads(env["OPENCODE_CONFIG_CONTENT"])["permission"]["bash"], "deny")
        self.assertIn("-m", seen["argv"])
        self.assertEqual(res.text, "<<<THREAD T1 fixed>>>\nok\n<<<END>>>")
        self.assertEqual(res.cost, 0.25)

    def test_error_event_raises_and_restores(self):
        os.environ["OC_MODE"] = "error"
        with self.assertRaises(RuntimeError) as e:
            get("opencode").run("промпт", Policy(Mode.FIX, self.wt))
        self.assertIn("Access to model denied", str(e.exception))
        self.assertTrue(os.path.exists(os.path.join(self.wt, "opencode.json")))


if __name__ == "__main__":
    unittest.main()

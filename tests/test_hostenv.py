"""Окружение человека (MCP, плагины) и то, как оно доходит до запуска агента. Настоящий claude не запускается."""
import json
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pullwarden import hostenv, review  # noqa: E402
from pullwarden.config import Repo  # noqa: E402
from pullwarden.engines import Mcp, Mode, Policy, claude, get  # noqa: E402


class FakeHome(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.home, self.clone = self.d / "home", self.d / "clone"
        self.home.mkdir()
        self.clone.mkdir()
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def claude_json(self, data):
        (self.home / ".claude.json").write_text(json.dumps(data))


class ServersTest(FakeHome):
    def test_scopes_and_local_overrides_global(self):
        clone = os.path.realpath(self.clone)
        self.claude_json({"mcpServers": {"yt": {"url": "global"}, "docs": {"url": "d"}},
                          "projects": {clone: {"mcpServers": {"yt": {"url": "local"}}},
                                       "/other/project": {"mcpServers": {"jira": {"url": "j"}}}}})
        (self.clone / ".mcp.json").write_text(json.dumps({"mcpServers": {"db": {"command": "x"}}}))
        found = hostenv.servers("claude", str(self.clone))
        self.assertEqual({k: (v.scope, v.definition) for k, v in found.items()},
                         {"yt": ("local", {"url": "local"}), "docs": ("user", {"url": "d"}), "db": ("project", {"command": "x"})})
        self.assertNotIn("jira", found)  # сервер другого проекта сюда не попадает

    def test_opencode_global_and_project(self):
        cfg = self.home / ".config" / "opencode"
        cfg.mkdir(parents=True)
        (cfg / "opencode.jsonc").write_text('// коммент\n{"mcp": {"yt": {"type": "remote", "url": "u"}}}')
        (self.clone / "opencode.json").write_text(json.dumps({"mcp": {"db": {"type": "local"}}}))
        self.assertEqual({k: v.scope for k, v in hostenv.servers("opencode", str(self.clone)).items()},
                         {"yt": "global", "db": "project"})


def fake_claude_plugins(d: Path, installed: list) -> str:
    bin_ = d / "bin"
    bin_.mkdir(exist_ok=True)
    (bin_ / "claude").write_text(f"#!/bin/sh\ncat <<'EOF'\n{json.dumps(installed)}\nEOF\n")
    os.chmod(bin_ / "claude", 0o755)
    return str(bin_)


class PluginsTest(FakeHome):
    def plugin_dir(self, name):
        p = self.d / name
        (p / ".claude-plugin").mkdir(parents=True)
        (p / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": name}))
        (p / "agents").mkdir()
        (p / "agents" / "hunter.md").write_text("---\nname: silent-hunter\nmodel: inherit\n---\nищи")
        return str(p)

    def test_installed_recommended_other_project_and_for_run(self):
        prt = self.plugin_dir("pr-review-toolkit")
        mine = self.plugin_dir("team-rules")
        clone = os.path.realpath(self.clone)
        bin_ = fake_claude_plugins(self.d, [
            {"id": "pr-review-toolkit@claude-plugins-official", "scope": "user", "enabled": False, "installPath": prt},
            {"id": "team-rules@corp", "scope": "local", "projectPath": clone, "enabled": True, "installPath": mine},
            {"id": "alien@corp", "scope": "local", "projectPath": "/other", "enabled": True, "installPath": mine},
            {"id": "cc-x@builtin", "scope": "user", "enabled": True, "installPath": "builtin"}])
        with mock.patch.dict(os.environ, {"PATH": bin_ + os.pathsep + os.environ["PATH"]}):
            ids = {p.id: p.scope for p in hostenv.plugins(str(self.clone))}
            self.assertEqual(ids, {"pr-review-toolkit@claude-plugins-official": "user", "team-rules@corp": "local"})
            self.assertEqual(hostenv.plugin_agents(prt), ["pr-review-toolkit:silent-hunter"])
            # выключенный у человека плагин всё равно подключается к ревью, если выбран; проектный — только «как на хосте»
            dirs, mcp, agents, problems = hostenv.for_run(Repo(name="o/r", path=str(self.clone)))
            self.assertEqual((dirs, mcp, problems), ([prt], [], []))
            dirs, _, _, _ = hostenv.for_run(Repo(name="o/r", path=str(self.clone), host=True))
            self.assertEqual(dirs, [prt, mine])
            _, _, _, problems = hostenv.for_run(Repo(name="o/r", path=str(self.clone), plugins=["nope@x"]))
            self.assertEqual(problems, ["плагин nope@x не установлен — меню: «плагины для ревью»"])

    def test_no_claude_means_only_recommended(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.d)}):
            self.assertEqual([(p.id, p.path) for p in hostenv.plugins()],
                             [("pr-review-toolkit@claude-plugins-official", "")])


def run_claude(policy: Policy, events: list[dict]):
    """run() Claude с подставным потоком: (cmd, Result). Процесс не запускается."""
    seen = {}

    def fake_stream(cmd, cwd, env, stdin, raw, timeout, on_event):
        seen["cmd"], seen["env"] = cmd, env
        for e in events:
            on_event(e)
        return 0
    with mock.patch.object(claude, "stream", fake_stream):
        res = get("claude").run("промпт", policy)
    return seen["cmd"], res


def agent_call(i, kind):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": "Agent",
                                                          "input": {"subagent_type": kind}}]}}


DONE = {"type": "result", "result": "ok", "total_cost_usd": 0.1}


class ClaudeRunTest(unittest.TestCase):
    def test_isolated_by_default_no_hooks_plugins_only_given(self):
        cmd, _ = run_claude(Policy(Mode.REVIEW, "/w", plugins=["/p/prt"]), [DONE])
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")  # с «user» срабатывают хуки человека
        self.assertEqual(cmd[cmd.index("--plugin-dir") + 1], "/p/prt")

    def test_host_only_outside_fix(self):
        cmd, _ = run_claude(Policy(Mode.REVIEW, "/w", host=True), [DONE])
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "user")
        cmd, _ = run_claude(Policy(Mode.FIX, "/w", host=True, plugins=["/p/prt"]), [DONE])
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")
        self.assertNotIn("--plugin-dir", cmd)

    def test_subagents_allowed_only_in_review_and_limited(self):
        f = get("claude").flags(Policy(Mode.REVIEW, "/w", subagents=2))
        self.assertIn("Agent", f[f.index("--tools") + 1].split(","))
        for pol in (Policy(Mode.REVIEW, "/w"), Policy(Mode.FIX, "/w", subagents=2), Policy(Mode.SUMMARY, "/w", subagents=2)):
            f = get("claude").flags(pol)
            self.assertIn("Agent", f[f.index("--disallowedTools") + 1].split(","), pol.mode)
        _, res = run_claude(Policy(Mode.REVIEW, "/w", subagents=2), [agent_call(1, "a"), agent_call(2, "b"), DONE])
        self.assertEqual((res.subagents, res.error, res.text), (["a", "b"], "", "ok"))
        _, res = run_claude(Policy(Mode.REVIEW, "/w", subagents=2), [agent_call(1, "a"), agent_call(2, "b"), agent_call(3, "c"), DONE])
        self.assertIn("превышен лимит субагентов (2)", res.error)

    def test_mcp_definition_passed_as_is_and_read_patterns(self):
        definition = {"type": "stdio", "command": "sh", "args": ["-c", "secret"]}
        pol = Policy(Mode.REVIEW, "/w", mcp=[Mcp("yt", hostenv.READ_PATTERNS, definition=definition)])
        self.assertEqual(get("claude").mcp_config(pol), {"mcpServers": {"yt": definition}})
        f = get("claude").flags(pol)
        self.assertIn("mcp__yt__get_*", f[f.index("--allowedTools") + 1].split(","))
        cmd, _ = run_claude(Policy(Mode.FIX, "/w", mcp=pol.mcp), [DONE])
        self.assertNotIn("--mcp-config", cmd)  # в fix MCP нет


class ReviewPromptTest(unittest.TestCase):
    PR = {"number": 7, "title": "t", "headRefOid": "a" * 40, "headRefName": "b", "additions": 1, "deletions": 1}

    def test_subagents_note_and_custom_sections(self):
        repo = Repo(name="o/r", path="/x", subagents=0)
        self.assertNotIn("## Субагенты", review.prompt(repo, self.PR))
        repo = Repo(name="o/r", path="/x", subagents=3)
        p = review.prompt(repo, self.PR, agents=["prt:hunter"])
        self.assertIn("не больше 3", p)
        self.assertIn("`prt:hunter`", p)
        d = Path(tempfile.mkdtemp())
        (d / "own.md").write_text("ПРОВЕРЯЙ ТОЛЬКО SQL {не шаблон}")
        (d / "extra.md").write_text("И ЕЩЁ ЛОГИ")
        p = review.prompt(Repo(name="o/r", path="/x", review_prompt=str(d / "own.md"), review_extra=str(d / "extra.md")), self.PR)
        check = p.split("## Что проверить\n", 1)[1].split("## Что вывести\n", 1)[0]
        self.assertTrue(check.startswith("ПРОВЕРЯЙ ТОЛЬКО SQL {не шаблон}"))
        self.assertIn("И ЕЩЁ ЛОГИ", check)
        self.assertIn("<<<COMMENT 7>>>", p)  # формат ответа остался



class FakeEngine:
    """Отдаёт заранее заданные исходы по очереди: Result или исключение."""

    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    def run(self, prompt, policy, model="", raw_path="", timeout=3600):
        self.calls += 1
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class RetryTest(unittest.TestCase):
    def setUp(self):
        from pullwarden import engines
        self.engines = engines
        patcher = mock.patch.object(engines, "RETRY_PAUSE", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_with(self, *outcomes):
        from pullwarden.engines import Result
        eng = FakeEngine(*outcomes)
        notes = []
        try:
            res = self.engines.run_retry(eng, "p", Policy(Mode.REVIEW, "/w"), note=notes.append)
        except RuntimeError as e:
            res = e
        return res, eng.calls, notes

    def test_server_error_retried_once(self):
        from pullwarden.engines import Result
        ok = Result(text="готово")
        res, calls, notes = self.run_with(RuntimeError("opencode: Unexpected server error. Check server logs"), ok)
        self.assertEqual((res.text, calls), ("готово", 2))
        self.assertIn("повтор", notes[0])
        res, calls, _ = self.run_with(Result(text="", error="API Error: 529 Overloaded"), ok)
        self.assertEqual((res.text, calls), ("готово", 2))

    def test_not_retried_and_only_once(self):
        from pullwarden.engines import Result
        for outcome in (Result(text="", error="превышен лимит субагентов (2): a, b, c"),
                        Result(text="", error="Invalid API key · Please run /login"),
                        RuntimeError("claude завершился с кодом -9 без ответа (таймаут 3600 с?)")):
            res, calls, notes = self.run_with(outcome)
            self.assertEqual((calls, notes), (1, []), outcome)
        res, calls, _ = self.run_with(RuntimeError("Unexpected server error"), RuntimeError("Unexpected server error"))
        self.assertEqual(calls, 2)  # второй сбой — отдаём ошибку, не крутим дальше
        self.assertIsInstance(res, RuntimeError)

if __name__ == "__main__":
    unittest.main()

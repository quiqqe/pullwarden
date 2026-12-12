"""Полный прогон, трекер и проверка окружения. Движок и ревью подставные, GitHub и трекер не трогаются."""
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"  # тесты не шлют уведомления ОС человеку
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import config, engines, github, morning, preflight, results, review, util  # noqa: E402
from pullwarden.engines import Mcp, Mode, Policy, Result  # noqa: E402


def cfg_with(text: str) -> config.Config:
    d = tempfile.mkdtemp()
    p = Path(d) / "config.toml"
    p.write_text('[[repo]]\nname = "o/r"\npath = "' + d + '"\n' + text, encoding="utf-8")
    return config.load(p)


class TrackerConfigTest(unittest.TestCase):
    def test_default_none_and_validation(self):
        self.assertEqual(cfg_with("").tracker.kind, "none")
        with self.assertRaises(ValueError) as e:
            cfg_with('[tracker]\nkind = "jira"\n')
        self.assertIn("можно none, youtrack, mcp", str(e.exception))
        # недозаполненный трекер загружается (меню заполняет поля по одному), но прогон его не пускает
        from pullwarden import preflight
        for text, what in (('[tracker]\nkind = "youtrack"\n', "MCP-сервер"),
                           ('[tracker]\nkind = "mcp"\nurl = "https://x/mcp"\n', "read_tools")):
            bad = [c.what for c in preflight.tracker_checks(cfg_with(text)) if not c.ok]
            self.assertTrue(any(what in b for b in bad), bad)

    def test_token(self):
        self.assertEqual(morning.tracker_token(cfg_with("")), ("", "трекер не используется"))
        c = cfg_with('[tracker]\nkind = "youtrack"\nurl = "https://x/mcp"\ntoken_cmd = ["echo", "secret-123"]\n')
        path, note = morning.tracker_token(c)
        self.assertEqual((Path(path).read_text(), note), ("secret-123", ""))
        self.assertEqual(oct(os.stat(path).st_mode)[-3:], "600")
        os.unlink(path)
        bad = cfg_with('[tracker]\nkind = "youtrack"\nurl = "https://x/mcp"\ntoken_cmd = ["false"]\n')
        self.assertIn("токен трекера не получен", morning.tracker_token(bad)[1])


class SummaryPromptTest(unittest.TestCase):
    def test_steps_included_only_when_needed(self):
        c = cfg_with('[tracker]\nkind = "youtrack"\nurl = "https://x/mcp"\ntoken_cmd = ["echo", "t"]\n')
        p = morning.summary_prompt(c, "РЕЗУЛЬТАТЫ", weekly=False, tracker_note="")
        self.assertIn("РЕЗУЛЬТАТЫ", p)
        self.assertIn("## Шаг: YouTrack", p)
        self.assertNotIn("недельные метрики", p)
        self.assertIn('kind = "youtrack"', p)  # конфиг целиком в промпте
        p = morning.summary_prompt(c, "x", weekly=True, tracker_note="токен не получен")
        self.assertNotIn("## Шаг: YouTrack", p)
        self.assertIn("Трекер задач в этом прогоне недоступен: токен не получен", p)
        self.assertIn("недельные метрики", p)

    def test_custom_tracker_instruction(self):
        d = tempfile.mkdtemp()
        Path(d, "jira.md").write_text("## Шаг: Jira\nИщи зависшие.")
        c = cfg_with(f'[tracker]\nkind = "mcp"\nname = "jira"\nurl = "https://j/mcp"\nread_tools = ["search"]\n'
                     f'prompt_file = "{d}/jira.md"\ntoken_cmd = ["echo", "t"]\n')
        self.assertIn("## Шаг: Jira", morning.summary_prompt(c, "x", False, ""))


class FakeEngine:
    def __init__(self):
        self.policies = []

    def run(self, prompt, policy, model="", raw_path="", timeout=3600):
        self.policies.append(policy)
        self.token_seen = [Path(m.token_file).exists() for m in policy.mcp]
        return Result(text="# Утро\n\nсводка, слей o/r#7", cost=0.7)


class MorningRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = dict(os.environ)
        os.environ["XDG_STATE_HOME"] = self.tmp
        self.orig = (engines.get, review.run)
        self.engine = FakeEngine()
        engines.get = lambda name: self.engine

        def fake_review(repos, prs, dry, stamp="", **kw):
            p = Path(self.tmp) / "review.md"
            p.write_text("# Ревью\n\n## o/r#7\n| комментарий #7 | OK | url |\n", encoding="utf-8")
            self.review_args = (prs, dry)
            return results.ReviewRun(report=p)
        review.run = fake_review

    def tearDown(self):
        engines.get, review.run = self.orig
        os.environ.clear()
        os.environ.update(self.old)

    def test_with_tracker(self):
        c = cfg_with('[tracker]\nkind = "youtrack"\nname = "youtrack"\nurl = "https://x/mcp"\ntoken_cmd = ["echo", "t"]\n')
        reports = review.state_dir("reports")
        report = util.guarded("morning", reports, lambda stamp: morning.run(c, weekly=None, dry=True, stamp=stamp)).report
        body = report.read_text(encoding="utf-8")
        pol = self.engine.policies[0]
        self.assertEqual(pol.mode, Mode.SUMMARY)
        self.assertEqual([(m.name, m.url) for m in pol.mcp], [("youtrack", "https://x/mcp")])
        self.assertIn("search_issues", pol.mcp[0].read_tools)
        self.assertNotIn("update_issue", pol.mcp[0].read_tools)
        self.assertEqual(self.engine.token_seen, [True])
        self.assertFalse(Path(pol.mcp[0].token_file).exists())  # токен убран после прогона
        self.assertEqual(self.review_args, (None, True))  # ревью по отбору, сухой режим передан
        self.assertTrue(body.startswith("# Утро"))
        self.assertIn("## 7. Журнал ревью", body)
        self.assertIn("| комментарий #7 | OK | url |", body)
        self.assertIn("слей [o/r#7](https://github.com/o/r/issues/7)", body)  # PR из сводки модели кликается
        self.assertIn(f"Полный отчёт ревью: [`{self.tmp}/review.md`](file://", body)
        progress = next(Path(self.tmp, "pullwarden", "reports").glob("morning-*.progress.log")).read_text()
        self.assertTrue(progress.rstrip().endswith("== END =="))

    def test_without_tracker_and_engine_failure(self):
        c = cfg_with("")
        self.engine.run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("модель недоступна"))
        with self.assertRaises(util.Failed) as e:  # сбой сводки — неудача прогона, а не тихий успех
            morning.run(c, weekly=False, dry=True)
        body = e.exception.report.read_text(encoding="utf-8")
        self.assertIn("ПРОГОН СВОДКИ УПАЛ", body)
        self.assertIn("| комментарий #7 | OK | url |", body)  # ревью при этом не потерялось

    def test_summary_without_heading_is_failure(self):
        # модель закончила словами «жду ещё пять» без отчёта — это сбой
        self.engine.run = lambda *a, **k: Result(text="Ревью готово, жду ещё пять.")
        with self.assertRaises(util.Failed) as e:
            morning.run(cfg_with(""), weekly=False, dry=True)
        self.assertIn("без заголовка", str(e.exception))

    def test_guarded_notifies_start_before_work_and_end(self):
        reports = review.state_dir("reports")
        sent, orig = [], util.notify
        util.notify = lambda title, text: sent.append(text)
        try:
            util.guarded("morning", reports, lambda stamp: sent.append("работа") or reports / "x.md")
        finally:
            util.notify = orig
        self.assertEqual(sent[:2], ["Прогон morning запущен", "работа"])
        self.assertTrue(sent[-1].startswith("Отчёт morning"))

    def test_guarded_failure_report_lock_and_end(self):
        reports = review.state_dir("reports")
        boom = lambda stamp: (_ for _ in ()).throw(RuntimeError("отбор PR упал"))  # noqa: E731
        report = util.guarded("review", reports, boom).report
        body = report.read_text(encoding="utf-8")
        self.assertTrue(body.startswith("# ПРОГОН УПАЛ (review"))
        self.assertIn("отбор PR упал", body)
        progress = sorted(reports.glob("review-*.progress.log"))[-1].read_text()
        self.assertTrue(progress.endswith("== END ==\n"))  # watch не повиснет
        # второй прогон, пока идёт первый, не стартует
        lock = util.RunLock(reports.parent / "run.lock")
        self.assertTrue(lock.acquire())
        try:
            with self.assertRaises(RuntimeError) as e:
                util.guarded("review", reports, lambda stamp: reports / "x.md")
            self.assertIn("уже идёт", str(e.exception))
            self.assertTrue(util.running(reports.parent / "run.lock"))
        finally:
            lock.release()
        self.assertFalse(util.running(reports.parent / "run.lock"))


class ClaudeMcpFlagsTest(unittest.TestCase):
    def test_only_read_tools_and_token_hidden(self):
        pol = Policy(Mode.SUMMARY, "/r", mcp=[Mcp("youtrack", ["search_issues"], url="https://x/mcp", token_file="/tmp/tok")])
        f = engines.get("claude").flags(pol)
        allow, deny = f[f.index("--allowedTools") + 1].split(","), f[f.index("--disallowedTools") + 1].split(",")
        self.assertIn("mcp__youtrack__search_issues", allow)
        self.assertFalse([a for a in allow if a.startswith("mcp__") and a != "mcp__youtrack__search_issues"])
        self.assertIn("Read(//tmp/tok)", deny)
        cfg = engines.get("claude").mcp_config(pol)["mcpServers"]["youtrack"]
        self.assertEqual(cfg["args"][2:], ["/tmp/tok", "https://x/mcp"])  # в аргументах путь к файлу, не сам токен
        self.assertNotIn("sh", cfg["command"])  # без sh: работает и на Windows

    def test_mcp_launcher_reads_token_and_passes_header(self):
        d = tempfile.mkdtemp()
        tok = Path(d, "tok")
        tok.write_text("secret-42\n")
        npx = Path(d, "npx")  # подставной npx: печатает свои аргументы
        npx.write_text("#!/usr/bin/env python3\nimport sys\nprint(sys.argv[1:])\n")
        npx.chmod(0o755)
        cfg = engines.get("claude").mcp_config(Policy(Mode.SUMMARY, "/r", mcp=[Mcp("yt", [], url="https://x/mcp", token_file=str(tok))]))
        srv = cfg["mcpServers"]["yt"]
        import subprocess
        out = subprocess.run([srv["command"], *srv["args"]], capture_output=True, text=True,
                             env=dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"])).stdout
        self.assertIn("'Authorization: Bearer secret-42'", out)
        self.assertIn("'https://x/mcp'", out)

    def test_windows_paths_in_rules(self):
        from pullwarden.engines.claude import _path
        self.assertEqual(_path(r"C:\Users\me\wt"), "//c/Users/me/wt")
        self.assertEqual(_path("/Users/me/wt"), "//Users/me/wt")
        self.assertEqual(_path("~/.ssh/**"), "~/.ssh/**")


class PreflightTest(unittest.TestCase):
    def test_reports_whats_missing(self):
        c = cfg_with('[tracker]\nkind = "mcp"\nurl = "https://j/mcp"\nread_tools = ["s"]\nprompt_file = "/nope.md"\n'
                     'token_cmd = ["/nope/secret"]\n')
        c.repos[0].path = "/nonexistent/clone"
        old, patient = os.environ["PATH"], github.patient
        os.environ["PATH"] = "/nonexistent"
        try:
            with self.assertRaises(RuntimeError) as e:
                preflight.require("morning", c, c.repos)  # без gh ожидание сети не задерживает отчёт о нехватке
        finally:
            os.environ["PATH"], github.patient = old, patient
        msg = str(e.exception)
        for part in ("нет `git`", "нет `gh`", "нет каталога", "движок claude", "нет `npx`", "команда токена", "нет файла prompt_file"):
            self.assertIn(part, msg)

    def test_review_does_not_need_tracker(self):
        c = cfg_with('[tracker]\nkind = "mcp"\nurl = "https://j/mcp"\nread_tools = ["s"]\nprompt_file = "/nope.md"\n')
        self.assertFalse([x for x in preflight.need("review", c, c.repos) if "трекер" in x.what])


if __name__ == "__main__":
    unittest.main()

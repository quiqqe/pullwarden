"""CLI как API: исход прогона, коды выхода, reports/<id>.json. Модель, GitHub и окружение подставные."""
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import cli, config, preflight, prs, results, review, util  # noqa: E402


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        p = Path(self.tmp) / "config.toml"
        p.write_text(f'[[repo]]\nname = "o/r"\npath = "{self.tmp}"\n', encoding="utf-8")
        self.env = {k: os.environ.get(k) for k in ("XDG_STATE_HOME", "PULLWARDEN_CONFIG")}
        os.environ.update(XDG_STATE_HOME=self.tmp, PULLWARDEN_CONFIG=str(p))
        self.reports = review.state_dir("reports")
        self.orig = preflight.require, review.run
        preflight.require = lambda *a: None

    def tearDown(self):
        preflight.require, review.run = self.orig
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def saved(self, o) -> dict:
        return json.loads((self.reports / f"{o.id}.json").read_text(encoding="utf-8"))


class OutcomeTest(Env):
    def test_partial_result_is_data_without_internal_fields(self):
        bad = results.Review("o/r", 7, status="engine_error", _lines=["# внутреннее"])
        o = util.guarded("review", self.reports, lambda s: results.ReviewRun([bad], report=self.reports / "r.md"))
        d = self.saved(o)
        self.assertEqual((o.status, d["exit_code"], d["ok"]), ("partial", 1, False))
        self.assertEqual(d["result"]["reviews"][0]["number"], 7)
        self.assertNotIn("_lines", d["result"]["reviews"][0])
        self.assertEqual(d["run"]["id"], o.id)
        self.assertEqual(d["report"], str(self.reports / "r.md"))

    def test_crash_and_interrupt_are_recorded_not_raised(self):
        for exc, status, code in ((RuntimeError("упал"), "failed", 3), (KeyboardInterrupt(), "interrupted", 130)):
            o = util.guarded("fix", self.reports, lambda s, e=exc: (_ for _ in ()).throw(e))
            d = self.saved(o)
            self.assertEqual((o.status, d["exit_code"]), (status, code))
            self.assertTrue(Path(d["report"]).name.endswith("-crash.md"))
            self.assertFalse(util.running(self.reports.parent / "run.lock"))  # замок отпущен

    def test_wait_takes_lock_after_other_run(self):
        lock = util.RunLock(self.reports.parent / "run.lock")
        self.assertTrue(lock.acquire())
        with self.assertRaises(util.Busy):
            util.guarded("review", self.reports, lambda s: self.reports / "x.md")
        threading.Timer(0.3, lock.release).start()
        o = util.guarded("review", self.reports, lambda s: self.reports / "x.md", wait=10)
        self.assertEqual(o.status, "done")


class ExitCodeTest(Env):
    def test_bad_call_is_2_before_any_run(self):
        review.run = lambda *a, **k: self.fail("прогон не должен стартовать")
        self.assertEqual(cli.main(["review", "--prs", "x"]), 2)
        self.assertEqual(cli.main(["review"]), 2)  # ни --prs, ни --all
        self.assertEqual(list(self.reports.glob("*.json")) if self.reports.exists() else [], [])

    def test_busy_is_5(self):
        lock = util.RunLock(self.reports.parent / "run.lock")
        self.assertTrue(lock.acquire())
        try:
            self.assertEqual(cli.main(["review", "--prs", "1"]), 5)
        finally:
            lock.release()

    def test_partial_run_is_1(self):
        review.run = lambda repos, prs, dry, stamp="", **k: results.ReviewRun(
            [results.Review("o/r", 1, status="failed")], report=self.reports / "r.md")
        self.assertEqual(cli.main(["review", "--prs", "1"]), 1)


class ResultsTest(unittest.TestCase):
    def test_verdict(self):
        self.assertEqual(results.verdict("## Итог\n**Вердикт:** ❌ не мержить"), "block")
        self.assertEqual(results.verdict("Verdict: ✅"), "merge")
        self.assertEqual(results.verdict("вердикта нет"), "none")

    def test_findings_levels_and_origin(self):
        from pullwarden.blocks import Inline
        found = results.findings([Inline(7, "abc", "a.php", 2, 3, "### 🔴 SQL-инъекция\n**Блокер** · в этом PR · a.php")],
                                 [(7, "### странное без уровня")])
        self.assertEqual([(f.level, f.title, f.origin, f.path, f.start) for f in found],
                         [("blocker", "SQL-инъекция", "в этом PR", "a.php", 2), ("unknown", "странное без уровня", "", "", 0)])


class AddressTest(unittest.TestCase):
    def cfg(self, *names):
        d = tempfile.mkdtemp()
        p = Path(d) / "config.toml"
        p.write_text("".join(f'[[repo]]\nname = "{n}"\npath = "{d}"\n\n' for n in names), encoding="utf-8")
        return config.load(p)

    def test_forms(self):
        one = self.cfg("o/r")
        self.assertEqual(prs.parse(one, ["12", "#13,14", "12"]), {"o/r": [12, 13, 14]})  # дубли убраны
        two = self.cfg("o/r", "Org/App")
        self.assertEqual(prs.parse(two, ["org/app#5", "https://github.com/o/r/pull/7/files", "o/r#7"]),
                         {"Org/App": [5], "o/r": [7]})  # регистр имени — как в конфиге
        self.assertEqual(prs.parse(two, ["3"], repo="o/r"), {"o/r": [3]})

    def test_rejects(self):
        two = self.cfg("o/r", "o/s")
        for bad, repo in ((["5"], ""), (["x/y#5"], ""), (["abc"], ""), (["https://gitlab.com/o/r/pull/1"], ""), (["1"], "x/y"),
                          (["12/34"], "o/r"), (["o/r#5#9"], ""), (["o/r#5x"], ""), (["#0"], "o/r"), (["o/r#0"], "")):
            with self.assertRaises(ValueError, msg=bad):
                prs.parse(two, bad, repo)


class JsonTest(Env):
    def call(self, *argv) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def test_run_prints_only_json(self):
        review.run = lambda repos, found, dry, stamp="", if_new=False: results.ReviewRun(
            [results.Review("o/r", 1, verdict="block")], report=self.reports / "r.md")
        code, out = self.call("review", "o/r#1", "--json")
        d = json.loads(out)  # весь stdout — один JSON
        self.assertEqual((code, d["exit_code"], d["command"]), (0, 0, "review"))
        self.assertEqual(d["result"]["reviews"][0]["verdict"], "block")  # ❌ — успешное ревью, не сбой
        self.assertEqual(self.call("report", d["run"]["id"], "--json")[1].strip(), (self.reports / f"{d['run']['id']}.json").read_text().strip())
        code, out = self.call("runs", "--json")
        self.assertEqual([(x["id"], x["status"], x["exit_code"]) for x in json.loads(out)["result"]["runs"]],
                         [(d["run"]["id"], "done", 0)])

    def test_errors_as_json(self):
        code, out = self.call("review", "nope", "--json")
        self.assertEqual((code, json.loads(out)["error"]["code"]), (2, "bad_request"))
        os.environ["PULLWARDEN_CONFIG"] = str(Path(self.tmp) / "missing.toml")
        code, out = self.call("prs", "--json")
        self.assertEqual((code, json.loads(out)["error"]["code"]), (2, "bad_config"))
        code, out = self.call("report", "../etc", "--json")
        self.assertEqual((code, json.loads(out)["error"]["code"]), (2, "bad_request"))

    def test_config_show_hides_token_arguments(self):
        p = Path(os.environ["PULLWARDEN_CONFIG"])
        p.write_text(p.read_text() + '\n[tracker]\nkind = "youtrack"\nurl = "https://x/mcp"\ntoken_cmd = ["pass", "show", "secret-id"]\n')
        code, out = self.call("config", "show", "--json")
        self.assertEqual(code, 0)
        self.assertNotIn("secret-id", out)
        self.assertEqual(json.loads(out)["result"]["tracker"]["token_cmd"], ["pass"])


class CallTest(JsonTest):
    """Неверный вызов — код 2 до всякого прогона; с --json в stdout всегда ровно один JSON."""

    def test_wait_needs_unit(self):  # иначе `review --wait 123` принял бы номер PR за время ожидания
        review.run = lambda *a, **k: self.fail("прогон не должен стартовать")
        for argv in (["review", "--wait", "123"], ["review", "1", "--wait", "0x"]):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                cli.main(argv)
            self.assertEqual(e.exception.code, 2, argv)
        self.assertEqual(cli._duration("30m"), 1800)

    def test_bad_values_are_2(self):
        self.assertEqual(self.call("report", "20200101-000000")[0], 2)  # такого прогона нет — ошибка вызова, а не «частично»
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            cli.main(["runs", "--limit", "0"])
        self.assertEqual(e.exception.code, 2)

    def test_prompt_json(self):
        code, out = self.call("prompt", "summary", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["result"]["text"].strip())  # stdout — JSON, а не голый текст промпта

    def test_interrupt_outside_run_is_json(self):
        def stop(*a, **k):
            raise KeyboardInterrupt
        orig = util.acquire
        util.acquire = stop  # Ctrl+C, пока --wait ждёт чужой прогон
        try:
            code, out = self.call("review", "1", "--wait", "1m", "--json")
        finally:
            util.acquire = orig
        d = json.loads(out)
        self.assertEqual((code, d["exit_code"], d["error"]["code"]), (130, 130, "interrupted"))

    def test_token_cmd_hidden_in_get_and_options(self):
        p = Path(os.environ["PULLWARDEN_CONFIG"])
        p.write_text(p.read_text() + '\n[tracker]\nkind = "youtrack"\nurl = "https://x/mcp"\ntoken_cmd = ["pass", "show", "secret-id"]\n')
        for argv in (("config", "get", "tracker.token_cmd", "--json"), ("config", "options", "tracker.token_cmd", "--json")):
            code, out = self.call(*argv)
            self.assertEqual(code, 0, argv)
            self.assertNotIn("secret-id", out, argv)

    def test_morning_busy_leaves_day_unmarked(self):
        from datetime import datetime
        from pullwarden import missed
        lock = util.RunLock(self.reports.parent / "run.lock")
        self.assertTrue(lock.acquire())
        try:
            self.assertEqual(self.call("morning")[0], 5)
        finally:
            lock.release()
        self.assertEqual(missed.state(datetime.now()), "")  # при входе в систему о прогоне ещё спросят


class WaitTest(Env):
    def test_waits_for_lock_of_another_process(self):
        review.run = lambda repos, found, dry, stamp="", if_new=False: results.ReviewRun(report=self.reports / "r.md")
        holder = subprocess.Popen([sys.executable, "-c", (
            "import sys, time; sys.path.insert(0, sys.argv[1]); from pullwarden import util; from pathlib import Path\n"
            "l = util.RunLock(Path(sys.argv[2])); assert l.acquire(); print('locked', flush=True); time.sleep(1.5)"),
            str(Path(__file__).resolve().parents[1] / "src"), str(self.reports.parent / "run.lock")], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "locked")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["review", "1"]), 5)
                self.assertEqual(cli.main(["review", "1", "--wait", "30s"]), 0)
            self.assertEqual(holder.wait(10), 0)  # дождались конца того прогона, а не отобрали замок
        finally:
            holder.kill()
            holder.stdout.close()


class ParityTest(unittest.TestCase):
    """CLI — полноценная замена меню: каждое действие меню — команда, каждая команда — в справке."""

    def subcommands(self):
        import argparse
        ap = cli.parser()
        return next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction)).choices

    def test_every_command_is_in_help_once(self):
        grouped = [n for _, names in cli.HELP_GROUPS for n in names]
        self.assertEqual(sorted(grouped), sorted(self.subcommands()))

    def test_every_menu_action_is_a_command(self):
        from pullwarden import menu
        picks = {"pick-review": ["review", "o/r#1"], "pick-fix": ["fix", "o/r#1"], "pick-fix-dry": ["fix", "o/r#1", "--dry"],
                 "pick-auto": ["auto", "o/r#1"]}
        for title, action in menu.ACTIONS:
            argv = action if isinstance(action, list) else picks[action]
            args = cli.parser().parse_args(argv)  # не разобралась — SystemExit, тест упадёт
            self.assertIn(args.cmd, self.subcommands(), title)


if __name__ == "__main__":
    unittest.main()

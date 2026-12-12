"""Автономный режим: круги «ревью → решение», выход из цикла, команда и вопрос о кругах. review.run и fix.run подставные:
они ходят в GitHub и движок и проверены в своих тестах; цикл между ними — настоящий."""
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import auto, cli, fix, preflight, review  # noqa: E402
from pullwarden.config import Repo  # noqa: E402
from pullwarden.results import Fix, FixRun, Review, ReviewRun  # noqa: E402


class Script:
    """Подставные review.run и fix.run: verdicts[n] и fixes[n] — что вернуть по кругам для PR n."""

    def __init__(self, verdicts: dict, fixes: dict | None = None, reports: Path = Path("/tmp")):
        self.verdicts, self.fixes, self.reports = verdicts, fixes or {}, reports
        self.reviewed, self.fixed = [], []

    def review(self, repos, prs, dry, stamp="", **k):
        nums = prs[repos[0].name]
        self.reviewed.append(nums)
        out = []
        for n in nums:
            v = self.verdicts[n].pop(0)
            if v != "gone":
                out.append(Review("o/r", n, f"PR {n}", status="failed" if v == "failed" else "done",
                                  verdict="none" if v == "failed" else v))
        return ReviewRun(out, report=self.reports / f"review-{stamp}.md")

    def fix(self, repo, numbers, dry, stamp=""):
        self.fixed.append(list(numbers))
        out = []
        for n in numbers:
            plan = self.fixes.get(n)
            status, commit, reason = plan.pop(0) if plan else ("done", f"{n}" * 40, "")
            out.append(Fix("o/r", n, status=status, commit=commit, reason=reason))
        return FixRun(out, report=self.reports / f"fix-{stamp}.md")


class LoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        patcher = mock.patch.dict(os.environ, XDG_STATE_HOME=self.tmp)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = Repo(name="o/r", path=self.tmp)

    def go(self, script, numbers=(7,), limit=0, dry=False):
        with mock.patch.object(review, "run", script.review), mock.patch.object(fix, "run", script.fix):
            return auto.run(self.repo, list(numbers), limit, dry, "s")

    def test_block_fix_then_merge_is_ready(self):
        s = Script({7: ["block", "merge"]})
        r = self.go(s)
        p = r.prs[0]
        self.assertEqual((p.outcome, p.rounds, p.verdict, len(p.commits)), ("ready", 2, "merge", 1))
        self.assertEqual((s.reviewed, s.fixed), ([[7], [7]], [[7]]))  # после ✅ fix не запускается
        self.assertFalse(r.failed)
        text = r.report.read_text(encoding="utf-8")
        self.assertIn("review-s-r2.md", text)
        self.assertIn("fix-s-r1.md", text)

    def test_round_limit_stops_endless_block(self):
        s = Script({7: ["block"] * 5})
        r = self.go(s, limit=2)
        self.assertEqual((r.prs[0].outcome, r.prs[0].rounds, len(s.reviewed), len(s.fixed)), ("rounds_exhausted", 2, 2, 2))

    def test_until_ready_has_ceiling(self):
        s = Script({7: ["block"] * 20})
        with mock.patch.object(auto, "MAX_ROUNDS", 3):
            r = self.go(s, limit=0)
        self.assertEqual((r.prs[0].outcome, len(s.reviewed)), ("rounds_exhausted", 3))

    def test_fix_without_commit_is_stuck(self):
        for status in ("done", "nothing"):
            s = Script({7: ["block", "block"]}, {7: [(status, "", "")]})
            r = self.go(s)
            self.assertEqual((r.prs[0].outcome, len(s.reviewed)), ("stuck", 1), status)  # новый круг дал бы то же

    def test_stop_reasons(self):
        cases = [(["wait"], None, "waiting"), (["none"], None, "no_verdict"), (["failed"], None, "review_failed"),
                 (["gone"], None, "closed"), (["block"], [("skipped", "", "closed_or_fork")], "closed"),
                 (["block"], [("checks_failed", "", "")], "fix_failed"), (["block"], [("rejected", "", "push_rejected")], "fix_failed")]
        for verdicts, fixes, want in cases:
            s = Script({7: list(verdicts)}, {7: fixes} if fixes else None)
            r = self.go(s)
            self.assertEqual(r.prs[0].outcome, want, (verdicts, fixes))
            self.assertEqual(len(s.reviewed), 1)

    def test_each_pr_leaves_on_its_own(self):
        s = Script({7: ["merge"], 8: ["block", "block", "merge"]})
        r = self.go(s, numbers=(7, 8, 7))
        self.assertEqual(s.reviewed, [[7, 8], [8], [8]])  # готовый PR в следующий круг не берётся, дубль убран
        self.assertEqual([(p.number, p.outcome, p.rounds) for p in r.prs], [(7, "ready", 1), (8, "ready", 3)])

    def test_dry_is_one_round(self):
        s = Script({7: ["block", "block"]}, {7: [("done", "", "")]})
        r = self.go(s, limit=5, dry=True)
        self.assertEqual((r.prs[0].outcome, len(s.reviewed)), ("rounds_exhausted", 1))  # сухой fix без коммита — не «stuck»

    def test_interrupt_keeps_done_rounds(self):
        s = Script({7: ["block", "block"]})

        def stop(*a, **k):
            raise KeyboardInterrupt
        calls = iter([s.review, stop])
        with mock.patch.object(review, "run", lambda *a, **k: next(calls)(*a, **k)), mock.patch.object(fix, "run", s.fix):
            with self.assertRaises(KeyboardInterrupt) as e:
                auto.run(self.repo, [7], 3, False, "s")
        part = e.exception.partial
        self.assertEqual((len(part.rounds), part.prs[0].commits), (1, ["7" * 40]))  # запушенное не потерялось
        self.assertTrue(part.report.exists())


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        p = Path(self.tmp) / "config.toml"
        p.write_text(f'[[repo]]\nname = "o/r"\npath = "{self.tmp}"\n', encoding="utf-8")
        patcher = mock.patch.dict(os.environ, XDG_STATE_HOME=self.tmp, PULLWARDEN_CONFIG=str(p))
        patcher.start()
        self.addCleanup(patcher.stop)
        m = mock.patch.object(preflight, "require", lambda *a: None)
        m.start()
        self.addCleanup(m.stop)
        self.calls = []
        m = mock.patch.object(auto, "run", lambda repo, nums, limit, dry, stamp: self.calls.append((nums, limit, dry)) or
                              auto.AutoRun(limit, report=Path(self.tmp) / "a.md"))
        m.start()
        self.addCleanup(m.stop)

    def call(self, *argv, stdin_tty=False, answers=()):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(sys.stdin, "isatty", return_value=stdin_tty), \
                mock.patch("builtins.input", side_effect=list(answers)):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def test_rounds_from_flags(self):
        self.assertEqual(self.call("auto", "7", "--rounds", "3")[0], 0)
        self.assertEqual(self.call("auto", "o/r#8", "--until-ready", "--dry")[0], 0)
        self.assertEqual(self.calls, [([7], 3, False), ([8], 0, True)])

    def test_without_rounds_asks_in_terminal_only(self):
        code, out = self.call("auto", "7", "--json")
        self.assertEqual((code, json.loads(out)["error"]["code"]), (2, "bad_request"))  # скрипт не повиснет на вопросе
        self.assertEqual(self.call("auto", "7")[0], 2)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.call("auto", "7", stdin_tty=True, answers=["0", "abc", "4"])[0], 0)  # плохой ответ — переспросить
        self.assertEqual(self.call("auto", "7", stdin_tty=True, answers=[""])[0], 0)  # Enter — до готовности
        self.assertEqual([c[1] for c in self.calls], [4, 0])

    def test_bad_calls(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for argv in (["auto", "7", "--rounds", "0"], ["auto", "7", "--rounds", "2", "--until-ready"]):
                with self.assertRaises(SystemExit) as e:
                    cli.main(argv)
                self.assertEqual(e.exception.code, 2, argv)
        self.assertEqual(self.call("auto", "--rounds", "2")[0], 2)  # без PR
        self.assertEqual(self.calls, [])

    def test_json_result(self):
        code, out = self.call("auto", "7", "--rounds", "1", "--json")
        d = json.loads(out)
        self.assertEqual((code, d["command"], d["result"]["limit"], d["result"]["cost_usd"]), (0, "auto", 1, 0))

    def test_run_limit_scales_with_rounds(self):
        seen = []
        orig = cli._run
        with mock.patch.object(cli, "_run", lambda kind, args, body, limit=0: seen.append(limit) or orig(kind, args, body, limit)):
            self.call("auto", "7", "--rounds", "3")
            self.call("auto", "7", "--until-ready")
        self.assertEqual(seen, [3 * cli.RUN_TIMEOUT, auto.MAX_ROUNDS * cli.RUN_TIMEOUT])


if __name__ == "__main__":
    unittest.main()

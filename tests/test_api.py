"""CLI как API: исход прогона, коды выхода, reports/<id>.json. Модель, GitHub и окружение подставные."""
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import cli, config, preflight, results, review, util  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()

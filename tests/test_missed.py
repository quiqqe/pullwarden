"""Пропущенный прогон по расписанию: отметка дня, один вопрос в день, задачи входа в планировщике. Окно, полный прогон
и launchctl подставные: тест ничего не показывает человеку и ничего не ставит."""
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"  # тесты не шлют уведомления ОС человеку
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import cli, config, missed, morning, preflight, schedule, util  # noqa: E402

THU_NOON = datetime(2026, 12, 3, 12, 0)  # четверг


def cfg(time="12:00", days='["mon", "tue", "wed", "thu", "fri", "sat"]') -> config.Config:
    d = tempfile.mkdtemp()
    p = Path(d) / "config.toml"
    p.write_text(f'[schedule]\ntime = "{time}"\ndays = {days}\n\n[[repo]]\nname = "o/r"\npath = "{d}"\n', encoding="utf-8")
    return config.load(p)


class StateTest(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp()

    def tearDown(self):
        if self.old is None:
            del os.environ["XDG_STATE_HOME"]
        else:
            os.environ["XDG_STATE_HOME"] = self.old

    def test_due_only_after_time_on_schedule_day_without_mark(self):
        c = cfg()
        self.assertTrue(missed.due(c, THU_NOON))
        self.assertTrue(missed.due(c, THU_NOON.replace(hour=23, minute=59)))
        self.assertFalse(missed.due(c, THU_NOON.replace(hour=11, minute=59)))  # до времени: в 12:00 запустит launchd
        self.assertFalse(missed.due(c, datetime(2026, 12, 6, 13, 0)))  # воскресенье — не день расписания
        self.assertFalse(missed.due(cfg(time=""), THU_NOON))  # расписания нет

    def test_mark_is_per_day(self):
        c = cfg()
        for value in ("ran", "asked"):
            missed.mark(value, THU_NOON)
            self.assertFalse(missed.due(c, THU_NOON.replace(hour=15)))
        self.assertTrue(missed.due(c, datetime(2026, 12, 4, 12, 30)))  # вчерашняя отметка сегодня не действует

    def test_broken_mark_means_no_mark(self):
        missed.mark_path().parent.mkdir(parents=True, exist_ok=True)
        for text in ("{", "[]", '{"date": 1}'):
            missed.mark_path().write_text(text, encoding="utf-8")
            self.assertTrue(missed.due(cfg(), THU_NOON))


class MissedCommandTest(unittest.TestCase):
    """cli morning --missed целиком, кроме окна и самого прогона. Расписание каждый день с 00:00 — «пропущено» в любой
    момент запуска теста, пока нет отметки."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        c = cfg(time="00:00", days='["mon", "tue", "wed", "thu", "fri", "sat", "sun"]')
        self.env = {k: os.environ.get(k) for k in ("XDG_STATE_HOME", "PULLWARDEN_CONFIG")}
        os.environ.update(XDG_STATE_HOME=self.tmp, PULLWARDEN_CONFIG=str(c.path))
        self.orig = missed.ask, morning.run, preflight.require, util.open_file
        self.asked, self.runs, self.opened = [], [], []
        self.answer = False
        missed.ask = lambda time: self.asked.append(time) or self.answer
        preflight.require = lambda *a: None
        util.open_file = self.opened.append

        def fake_run(c, weekly, dry, stamp):
            self.runs.append(dry)
            report = Path(self.tmp) / f"morning-{stamp}.md"
            report.write_text("# ok\n", encoding="utf-8")
            return report
        morning.run = fake_run

    def tearDown(self):
        missed.ask, morning.run, preflight.require, util.open_file = self.orig
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_no_means_no_run_and_no_second_question(self):
        self.assertEqual(cli.main(["morning", "--missed"]), 0)
        self.assertEqual((len(self.asked), self.runs), (1, []))
        self.answer = True  # даже если бы ответили «да» — второго вопроса сегодня нет
        self.assertEqual(cli.main(["morning", "--missed"]), 0)
        self.assertEqual((len(self.asked), self.runs), (1, []))

    def test_yes_runs_once_and_opens_report(self):
        self.answer = True
        self.assertEqual(cli.main(["morning", "--missed"]), 0)
        self.assertEqual((len(self.asked), self.runs, len(self.opened)), (1, [False], 1))
        self.assertEqual(missed.state(datetime.now()), "ran")
        cli.main(["morning", "--missed"])
        self.assertEqual((len(self.asked), len(self.runs)), (1, 1))

    def test_nothing_to_show_window_with_counts_as_asked(self):
        self.answer = None
        cli.main(["morning", "--missed"])
        cli.main(["morning", "--missed"])
        self.assertEqual((len(self.asked), self.runs), (1, []))

    def test_run_today_means_no_question_but_dry_run_does_not_count(self):
        cli.main(["morning", "--dry"])
        cli.main(["morning", "--missed"])
        self.assertEqual(len(self.asked), 1)  # сухой прогон ничего не опубликовал — прогоном дня не считается
        os.unlink(missed.mark_path())
        cli.main(["morning"])  # обычный прогон: по расписанию в 12:00 или вручную
        cli.main(["morning", "--missed"])
        self.assertEqual((len(self.asked), self.runs), (1, [True, False]))


class ScheduleTest(unittest.TestCase):
    cmd, miss = ["/bin/pw", "morning", "--open"], ["/bin/pw", "morning", "--missed"]

    def test_launchd_login_agent(self):
        p = schedule.plan(self.cmd, "12:00", ["mon"], platform="darwin", home=Path("/h"))
        self.assertEqual(len(p.files), 1)  # без missed — как раньше, одна задача по времени
        p = schedule.plan(self.cmd, "12:00", ["mon"], platform="darwin", home=Path("/h"), missed=self.miss)
        body = p.files[Path(f"/h/Library/LaunchAgents/{schedule.MISSED_LABEL}.plist")]
        self.assertIn("<key>RunAtLoad</key><true/>", body)
        self.assertNotIn("StartCalendarInterval", body)
        self.assertIn("<string>--missed</string>", body)
        self.assertNotIn("RunAtLoad", p.files[Path(f"/h/Library/LaunchAgents/{schedule.LABEL}.plist")])
        self.assertEqual(sum(c[:2] == ["launchctl", "bootstrap"] for c in p.commands), 2)
        self.assertEqual(len(p.remove_files), 2)

    def test_install_without_login_agent_removes_its_file(self):
        home = Path(tempfile.mkdtemp())
        stale = home / f"Library/LaunchAgents/{schedule.MISSED_LABEL}.plist"
        stale.parent.mkdir(parents=True)
        stale.write_text("old", encoding="utf-8")
        orig = schedule.plan, subprocess.run
        real = orig[0]
        schedule.plan = lambda c, t, d, missed=None: real(c, t, d, platform="darwin", home=home, missed=missed)
        subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
        try:
            schedule.install(self.cmd, "12:00", ["mon"])
            self.assertFalse(stale.exists())  # иначе launchd загрузил бы её при следующем входе
            schedule.install(self.cmd, "12:00", ["mon"], self.miss)
            self.assertTrue(stale.exists())
        finally:
            schedule.plan, subprocess.run = orig

    def test_schtasks_logon_task(self):
        p = schedule.plan(self.cmd, "12:00", ["mon"], platform="win32", missed=self.miss)
        logon = [c for c in p.commands if "ONLOGON" in c]
        self.assertEqual(len(logon), 1)
        self.assertIn("--missed", logon[0][-1])
        self.assertEqual(len(p.remove), 2)


if __name__ == "__main__":
    unittest.main()

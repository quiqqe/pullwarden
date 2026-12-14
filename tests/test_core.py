"""Конфиг, разбор блоков, расписание. Запуск: python3 -m unittest discover -s tests"""
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"  # тесты не шлют уведомления ОС человеку
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import blocks, config, schedule  # noqa: E402


class ConfigTest(unittest.TestCase):
    def write(self, text):
        d = tempfile.mkdtemp()
        p = Path(d) / "config.toml"
        p.write_text(text, encoding="utf-8")
        return p

    def test_example_is_valid(self):
        cfg = config.load(self.write(config.example()))
        self.assertEqual(cfg.repos[0].name, "owner/repo")
        self.assertEqual(cfg.repos[0].path, str(Path("~/projects/repo").expanduser()))
        self.assertEqual(cfg.schedule.time, "12:00")

    def test_several_repos_and_engines(self):
        cfg = config.load(self.write('[[repo]]\nname="a/b"\npath="/x"\n[[repo]]\nname="c/d"\npath="/y"\nengine="opencode"\n'))
        self.assertEqual([(r.name, r.engine) for r in cfg.repos], [("a/b", "claude"), ("c/d", "opencode")])
        self.assertEqual(cfg.schedule.time, "")

    def test_errors_are_explicit(self):
        cases = {
            "": "хотя бы один",
            '[[repo]]\nname="ab"\npath="/x"\n': "owner/name",
            '[[repo]]\nname="a/b"\n': "нужен ключ path",
            '[[repo]]\nname="a/b"\npath="/x"\nengine="gpt"\n': "не поддерживается",
            '[[repo]]\nname="a/b"\npath="/x"\ntypo=1\n': "неизвестные ключи",
            '[[repo]]\nname="a/b"\npath="/x"\n[[repo]]\nname="a/b"\npath="/y"\n': "дважды",
        }
        for text, msg in cases.items():
            with self.assertRaises(ValueError, msg=text) as e:
                config.load(self.write(text))
            self.assertIn(msg, str(e.exception))

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            config.load(Path("/nonexistent/pullwarden.toml"))

    def test_path_from_env(self):
        old = os.environ.get("PULLWARDEN_CONFIG")
        os.environ["PULLWARDEN_CONFIG"] = "/tmp/x.toml"
        try:
            self.assertEqual(config.config_path(), Path("/tmp/x.toml"))
        finally:
            if old is None:
                del os.environ["PULLWARDEN_CONFIG"]
            else:
                os.environ["PULLWARDEN_CONFIG"] = old


class BlocksTest(unittest.TestCase):
    def test_all_kinds(self):
        p = blocks.parse("# Отчёт\n\n<<<COMMENT 5>>>\nсводка\n<<<END>>>\n<<<INLINE 5@abcdef0 a.php:3-4>>>\nстрока\n<<<END>>>\n"
                         "<<<THREAD T1 fixed>>>\nсделано\n<<<END>>>\n<<<LABEL 5: Есть доработки>>>\n")
        self.assertEqual(p.comments, {5: "сводка\n"})
        self.assertEqual([(i.pr, i.sha, i.path, i.start, i.end, i.body) for i in p.inline], [(5, "abcdef0", "a.php", 3, 4, "строка")])
        self.assertEqual(p.threads, {"T1": ("fixed", "сделано")})
        self.assertEqual(p.labels, {5: "Есть доработки"})
        self.assertEqual(p.text, "# Отчёт\n")
        self.assertEqual(p.broken, [])

    def test_empty_body_does_not_swallow_next(self):
        p = blocks.parse("<<<THREAD A fixed>>>\n<<<END>>>\n<<<THREAD B not_fixed>>>\nпричина\n<<<END>>>")
        self.assertEqual(p.threads, {"A": ("fixed", ""), "B": ("not_fixed", "причина")})

    def test_comment_without_end_is_broken_not_merged(self):
        p = blocks.parse("<<<COMMENT 1>>>\nбез конца\n<<<INLINE 1@abcdef0 a.php:3>>>\nстрока\n<<<END>>>\n")
        self.assertEqual(p.comments, {})
        self.assertEqual([i.body for i in p.inline], ["строка"])
        self.assertEqual(p.broken, ["COMMENT 1"])
        self.assertNotIn("<<<", p.text)

    def test_php_heredoc_inside_block_is_fine(self):
        p = blocks.parse("<<<INLINE 1@abcdef0 a.php:3>>>\n```php\n$x = <<<EOT\nтекст\nEOT;\n```\n<<<END>>>")
        self.assertIn("<<<EOT", p.inline[0].body)

    def test_bad_inline_header_is_broken(self):
        p = blocks.parse("<<<INLINE 1 a.php:3>>>\nбез sha\n<<<END>>>")
        self.assertEqual(p.inline, [])
        self.assertEqual(p.broken, ["INLINE 1 a.php:3", "END"])

    def test_coverage_lists_unread_paths(self):
        p = blocks.parse("отчёт\n<<<COVERAGE 5>>>\n- `a/b.php` — с 400-й строки\nc.php\n<<<END>>>\n<<<COVERAGE 6>>>\nвсё\n<<<END>>>")
        self.assertEqual(p.unread, {5: ["a/b.php", "c.php"], 6: []})
        self.assertEqual(p.text, "отчёт\n")  # блок не попадает в отчёт
        # «всё» узнаётся по первому слову, путь — без кавычек и двоеточия после них
        p = blocks.parse("x\n<<<COVERAGE 5>>>\nВсё.\n<<<END>>>\n<<<COVERAGE 6>>>\nвсё прочитано\n<<<END>>>\n"
                         "<<<COVERAGE 7>>>\nEverything\n<<<END>>>\n<<<COVERAGE 8>>>\n`src/a.py`: с 200-й строки\n<<<END>>>")
        self.assertEqual(p.unread, {5: [], 6: [], 7: [], 8: ["src/a.py"]})
        self.assertEqual(blocks.parse("без блока").unread, {})  # не сказала — неизвестно, а не «всё прочитано»


class ScheduleTest(unittest.TestCase):
    cmd = ["/usr/bin/python3", "-m", "pullwarden", "review", "--all"]

    def test_launchd(self):
        p = schedule.plan(self.cmd, "09:05", ["mon", "sun"], platform="darwin", home=Path("/h"))
        body = next(iter(p.files.values()))
        self.assertIn("<key>Weekday</key><integer>1</integer><key>Hour</key><integer>9</integer>", body)
        self.assertIn("<key>Weekday</key><integer>0</integer>", body)  # воскресенье в launchd — 0
        self.assertIn("<string>review</string>", body)
        self.assertEqual(next(iter(p.files)), Path(f"/h/Library/LaunchAgents/{schedule.LABEL}.plist"))

    def test_launchd_escapes_xml(self):
        p = schedule.plan(["/a&b/py"], "09:05", ["mon"], platform="darwin", home=Path("/h"))
        self.assertIn("<string>/a&amp;b/py</string>", next(iter(p.files.values())))

    def test_systemd(self):
        home = Path(tempfile.mkdtemp())
        (home / ".config").mkdir()
        orig = schedule.shutil.which
        schedule.shutil.which = lambda x: "/bin/systemctl" if x == "systemctl" else orig(x)
        try:
            p = schedule.plan(self.cmd, "21:30", ["fri", "mon"], platform="linux", home=home)
        finally:
            schedule.shutil.which = orig
        self.assertEqual(p.kind, "systemd")
        timer = p.files[home / ".config/systemd/user/pullwarden.timer"]
        self.assertIn("OnCalendar=Mon,Fri *-*-* 21:30:00", timer)
        self.assertIn("ExecStart=/usr/bin/python3 -m pullwarden review --all", p.files[home / ".config/systemd/user/pullwarden.service"])

    def test_cron_fallback_and_line(self):
        orig = schedule.shutil.which
        schedule.shutil.which = lambda x: None
        try:
            self.assertEqual(schedule.plan(self.cmd, "07:00", ["mon"], platform="linux", home=Path("/h")).kind, "cron")
        finally:
            schedule.shutil.which = orig
        line = schedule.cron_line(self.cmd, "07:00", ["sun", "sat"])
        self.assertTrue(line.startswith("0 7 * * 6,0 PATH="), line)  # у cron урезанный PATH — передаём свой
        self.assertTrue(line.endswith("/usr/bin/python3 -m pullwarden review --all # pullwarden"), line)

    def test_schtasks(self):
        p = schedule.plan(self.cmd, "08:15", ["tue", "thu"], platform="win32")
        c = p.commands[0]
        self.assertEqual(c[c.index("/D") + 1], "TUE,THU")
        self.assertEqual(c[c.index("/ST") + 1], "08:15")

    def test_bad_time_and_days(self):
        for t in ("24:00", "9", "12:60", ""):
            with self.assertRaises(ValueError):
                schedule.plan(self.cmd, t, ["mon"], platform="darwin", home=Path("/h"))
        with self.assertRaises(ValueError):
            schedule.plan(self.cmd, "09:00", ["пн"], platform="darwin", home=Path("/h"))


if __name__ == "__main__":
    unittest.main()


class LinkifyTest(unittest.TestCase):
    def test_refs_become_links(self):
        from pullwarden.util import linkify
        self.assertEqual(linkify("см. #12, a/b#3 и коммит abc1234f.", "o/r"),
                         "см. [#12](https://github.com/o/r/issues/12), [a/b#3](https://github.com/a/b/issues/3) и коммит "
                         "[`abc1234f`](https://github.com/o/r/commit/abc1234f).")
        # без репозитория #N и хэш не к чему привязать; owner/name#N — можно
        self.assertEqual(linkify("#12 abc1234f a/b#3"), "#12 abc1234f [a/b#3](https://github.com/a/b/issues/3)")

    def test_leaves_code_links_and_lookalikes(self):
        from pullwarden.util import linkify
        same = ["`#12` и `abc1234f`", "```\n#9 abc1234f\n```", "[#5](https://x) и [текст](https://github.com/o/r/pull/5)",
                "https://github.com/o/r/pull/5#issuecomment-7", "<https://x/#1>", "&#123; ## 1. Итог", "issue#5 path/x#5x",
                "deadbeef 1234567 abcdef0123456789abcdef0123456789abcdef0123"]
        for text in same:
            self.assertEqual(linkify(text, "o/r"), text)

    def test_second_pass_changes_nothing(self):
        from pullwarden.util import linkify
        once = linkify("PR #12, a/b#3, abc1234f, `x` #4", "o/r")
        self.assertEqual(linkify(once, "o/r"), once)

    def test_file_link(self):
        from pullwarden.util import file_link
        self.assertEqual(file_link("/tmp/a b.diff"), "[`/tmp/a b.diff`](file:///tmp/a%20b.diff)")


class RobustnessTest(unittest.TestCase):
    def test_tomledit_hash_in_string_and_multiline(self):
        from pullwarden import tomledit
        s = '[[repo]]\nlabel = "a #b"  # коммент\nrules = [\n  "CLAUDE.md",  # главный\n  "AGENTS.md",\n]\nmax_prs = 3\n'
        o = tomledit.set_value(s, "repo", "label", "z", 0)
        self.assertIn('label = "z"  # коммент', o)
        o = tomledit.set_value(o, "repo", "rules", ["X.md"], 0)
        import tomllib
        self.assertEqual(tomllib.loads(o)["repo"][0], {"label": "z", "rules": ["X.md"], "max_prs": 3})

    def test_config_types(self):
        cases = {'comment = "false"': "true/false", 'max_prs = "6"': "целое", 'skip_labels = "x"': "список строк",
                 'checks = [{cmd = "php -l"}]': "checks[0].cmd", 'max_prs = true': "целое"}
        for body, msg in cases.items():
            p = Path(tempfile.mkdtemp()) / "c.toml"
            p.write_text(f'[[repo]]\nname = "a/b"\npath = "/x"\n{body}\n', encoding="utf-8")
            with self.assertRaises(ValueError, msg=body) as e:
                config.load(p)
            self.assertIn(msg, str(e.exception), body)

    def test_menu_save_keeps_symlink_and_mode(self):
        from pullwarden import menu
        d = Path(tempfile.mkdtemp())
        real = d / "dotfiles" / "pullwarden.toml"
        real.parent.mkdir()
        real.write_text('[[repo]]\nname = "a/b"\npath = "/x"\n', encoding="utf-8")
        real.chmod(0o644)
        link = d / "config.toml"
        link.symlink_to(real)
        menu.save(config.load(link), "repo", "max_prs", 3, 0)
        self.assertTrue(link.is_symlink())
        self.assertIn("max_prs = 3", real.read_text(encoding="utf-8"))
        self.assertEqual(oct(real.stat().st_mode & 0o777), "0o644")

    def test_schedule_failure_is_not_success(self):
        import subprocess
        orig = schedule.plan, subprocess.run
        schedule.plan = lambda *a, **k: schedule.Plan("systemd", {}, [["false"]], [], [])
        try:
            with self.assertRaises(RuntimeError) as e:
                schedule.install(["x"], "09:00", ["mon"])
            self.assertIn("не прошла", str(e.exception))
        finally:
            schedule.plan = orig[0]

    @unittest.skipUnless(sys.platform == "darwin", "osascript только на macOS")
    def test_notify_passes_text_as_args(self):
        import subprocess
        from pullwarden import util
        calls = []
        orig = subprocess.Popen
        subprocess.Popen = lambda cmd, **k: calls.append(cmd)  # настоящее уведомление из теста ушло бы на экран
        old = os.environ.pop("PULLWARDEN_NO_NOTIFY", None)
        try:
            util.notify("pullwarden", "упал: KeyError: 'x' \"y\"")
        finally:
            subprocess.Popen = orig
            if old:
                os.environ["PULLWARDEN_NO_NOTIFY"] = old
        self.assertEqual(calls[0][-1], "упал: KeyError: 'x' \"y\"")  # текст аргументом, скрипт не трогает

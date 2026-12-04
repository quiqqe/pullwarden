"""Настройки командами: те же проверки и запись, что в меню. Конфиг временный, GitHub и движки не трогаются."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import cli, config, settings  # noqa: E402

BASE = '# мой конфиг\n[schedule]\ntime = "12:00"  # в обед\n\n[[repo]]\nname = "o/r"\npath = "{d}"\nmodel = "opus"\n'


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = Path(self.d) / "config.toml"
        self.path.write_text(BASE.format(d=self.d), encoding="utf-8")
        self.old = os.environ.get("PULLWARDEN_CONFIG")
        os.environ["PULLWARDEN_CONFIG"] = str(self.path)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("PULLWARDEN_CONFIG", None)
        else:
            os.environ["PULLWARDEN_CONFIG"] = self.old

    def cli(self, *argv) -> int:
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return cli.main(list(argv))

    def test_set_get_unset_keep_comments(self):
        self.assertEqual(self.cli("config", "set", "schedule.time", "9:05"), 0)
        self.assertEqual(self.cli("config", "set", "--repo", "O/R", "skip_labels", "wip, hold"), 0)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn('time = "09:05"  # в обед', text)
        self.assertTrue(text.startswith("# мой конфиг"))
        self.assertEqual(config.load(self.path).repos[0].skip_labels, ["wip", "hold"])
        self.assertEqual(self.cli("config", "unset", "--repo", "o/r", "model"), 0)
        self.assertEqual(config.load(self.path).repos[0].model, "")  # умолчание
        self.assertNotIn("model", self.path.read_text(encoding="utf-8"))

    def test_bad_values_are_2_and_file_untouched(self):
        before = self.path.read_bytes()
        for argv in (("schedule.time", "25:00"), ("--repo", "o/r", "max_prs", "0"), ("--repo", "o/r", "engine", "nope"),
                     ("--repo", "o/r", "comment", "maybe"), ("--repo", "o/r", "skip_labels", "[1, 2]"), ("schedule.nope", "1"),
                     ("--repo", "x/y", "model", "opus"), ("--repo", "o/r", "checks", "{")):
            self.assertEqual(self.cli("config", "set", *argv), 2, argv)
        self.assertEqual(self.path.read_bytes(), before)

    def test_parallel_edits_keep_both(self):
        real = settings.write_checked

        def slow(path, text):  # между чтением и записью — окно, в которое без замка влезет вторая правка
            time.sleep(0.2)
            real(path, text)
        settings.write_checked = slow
        try:
            cfg = config.load(self.path)
            a = threading.Thread(target=lambda: settings.set_value(cfg, settings.lookup(cfg, "team.me"), "me"))
            b = threading.Thread(target=lambda: settings.set_value(cfg, settings.lookup(cfg, "model", "o/r"), "sonnet"))
            a.start(), b.start(), a.join(), b.join()
        finally:
            settings.write_checked = real
        got = config.load(self.path)
        self.assertEqual((got.team.me, got.repos[0].model), ("me", "sonnet"))

    def test_stale_repo_index_edits_the_named_repo(self):
        two = BASE.format(d=self.d) + f'\n[[repo]]\nname = "o/s"\npath = "{self.d}"\n'
        self.path.write_text(two, encoding="utf-8")
        cfg = config.load(self.path)  # o/s — второй [[repo]]
        self.path.write_text(two.replace('[[repo]]\nname = "o/r"', '[[repo]]\nname = "o/q"'), encoding="utf-8")
        self.path.write_text(self.path.read_text().replace(f'[[repo]]\nname = "o/q"\npath = "{self.d}"\nmodel = "opus"\n', ""))
        settings.set_value(cfg, settings.lookup(cfg, "model", "o/s"), "sonnet")  # другой процесс убрал первый [[repo]]
        self.assertEqual([(r.name, r.model) for r in config.load(self.path).repos], [("o/s", "sonnet")])

    def test_unset_of_subtable_is_2_and_file_untouched(self):
        self.path.write_text(self.path.read_text() + '\n[[repo.checks]]\nglob = "*.php"\ncmd = ["php", "-l", "{file}"]\n',
                             encoding="utf-8")
        before = self.path.read_bytes()
        self.assertTrue(config.load(self.path).repos[0].checks)
        self.assertEqual(self.cli("config", "unset", "--repo", "o/r", "checks"), 2)  # а не «убрано», когда не убрано
        self.assertEqual(self.path.read_bytes(), before)

    def test_repo_add_remove(self):
        clone = Path(self.d) / "app"
        subprocess.run(["git", "init", "-q", str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "remote", "add", "origin", "https://github.com/acme/app.git"], check=True)
        (clone / "AGENTS.md").write_text("x")
        self.assertEqual(self.cli("repo", "add", str(clone)), 0)
        r = config.load(self.path).repos[1]
        self.assertEqual((r.name, r.rules), ("acme/app", ["AGENTS.md"]))
        self.assertEqual(self.cli("repo", "add", str(clone)), 2)  # второй раз — уже есть
        self.assertEqual(self.cli("repo", "remove", "acme/app"), 2)  # без --yes не удаляет
        self.assertEqual(len(config.load(self.path).repos), 2)
        self.assertEqual(self.cli("repo", "remove", "acme/app", "--yes"), 0)
        self.assertEqual([r.name for r in config.load(self.path).repos], ["o/r"])
        self.assertTrue(clone.exists())

    def test_prompt_init_creates_template_once(self):
        self.assertEqual(self.cli("prompt", "init", "review_extra"), 0)
        p = Path(config.load(self.path).repos[0].review_extra).expanduser()
        self.assertTrue(p.read_text(encoding="utf-8"))
        p.write_text("моё", encoding="utf-8")
        self.cli("prompt", "init", "review_extra")
        self.assertEqual(p.read_text(encoding="utf-8"), "моё")  # свой текст не затирается


class ParityTest(unittest.TestCase):
    def test_every_menu_setting_is_a_command_key(self):
        """Строка меню без команды — настройка, которую нельзя задать из скрипта."""
        d = tempfile.mkdtemp()
        p = Path(d) / "config.toml"
        p.write_text(BASE.format(d=d), encoding="utf-8")
        cfg = config.load(p)
        for _, section, key, _ in settings.GLOBAL_ROWS:
            self.assertEqual(settings.lookup(cfg, f"{section}.{key}").key, key)
        for _, key, _ in settings.PER_REPO:
            self.assertEqual(settings.lookup(cfg, key, "o/r").key, key)


if __name__ == "__main__":
    unittest.main()

"""Меню в настоящем терминале (pty) и редактор TOML. Конфиг временный, GitHub не трогается."""
import fcntl
import json
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"  # тесты не шлют уведомления ОС человеку
import pty
import select
import struct
import sys
import tempfile
import termios
import time
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pullwarden import menu, tomledit  # noqa: E402

DOWN, UP, ENTER = "\x1bOB", "\x1bOA", "\r"
CONFIG = """# мой конфиг
[schedule]
time = "12:00"   # пн–сб
days = ["mon", "tue"]

[[repo]]
name = "o/r"          # главный
path = "/tmp"
comment = true
status_labels = ["На ревью", "Готово"]
"""


def _positions(text=CONFIG):
    """Позиция строки меню по подписи — из того же rows_for, что рисует меню: новый пункт не сдвинет тесты молча."""
    from pullwarden import config
    d = tempfile.mkdtemp()
    path = Path(d, "c.toml")
    path.write_text(text, encoding="utf-8")
    rows = [r for r in menu.rows_for(config.load(path, need_repos=False)) if r[0] != "head"]
    return {title: i for i, (_, title, _) in reversed(list(enumerate(rows)))}, len(rows)


POS, N_ROWS = _positions()
TIME, DAYS_ = POS["Время запуска по расписанию"], POS["Дни запуска"]
MODEL = POS["модель"]
ENGINE, COMMENT, SKIP, MAXPR = POS["движок"], POS["писать в GitHub"], POS["не брать PR с лейблами"], POS["лимит PR за прогон"]
MERGE_OK, ADD = POS["лейбл, если можно мержить"], POS["Добавить репозиторий"]

class TomlEditTest(unittest.TestCase):
    def test_keeps_comments_and_order(self):
        out = tomledit.set_value(CONFIG, "schedule", "time", "09:05")
        self.assertIn('time = "09:05"   # пн–сб', out)
        self.assertEqual(out.replace('"09:05"', '"12:00"'), CONFIG)  # больше ничего не тронуто

    def test_array_of_tables_and_missing_key(self):
        text = CONFIG + '\n[[repo]]\nname = "x/y"\npath = "/tmp"\n'
        out = tomledit.set_value(text, "repo", "max_prs", 3, index=1)
        data = tomllib.loads(out)
        self.assertEqual([r.get("max_prs") for r in data["repo"]], [None, 3])
        out = tomledit.set_value(out, "repo", "comment", False, index=0)
        self.assertIn("comment = false", out)

    def test_missing_table_created_and_types(self):
        out = tomledit.set_value(CONFIG, "tracker", "kind", "youtrack")
        self.assertEqual(tomllib.loads(out)["tracker"]["kind"], "youtrack")
        out = tomledit.set_value(out, "repo", "skip_labels", ["Готово"], index=0)
        self.assertEqual(tomllib.loads(out)["repo"][0]["skip_labels"], ["Готово"])
        with self.assertRaises(KeyError):
            tomledit.set_value(CONFIG, "repo", "x", 1, index=5)

    def test_commented_key_not_taken_for_real(self):
        out = tomledit.set_value('[[repo]]\nname = "a/b"\n# max_prs = 9\n', "repo", "max_prs", 4, index=0)
        self.assertEqual(tomllib.loads(out)["repo"][0]["max_prs"], 4)
        self.assertIn("# max_prs = 9", out)

    def test_inline_tables_and_remove_repo(self):
        out = tomledit.set_value(CONFIG, "team", "people", [{"github": "a", "tracker": "a.b", "name": "Аня"}])
        out = tomledit.set_value(out, "tracker", "statuses", {"active": ["В работе"], "ready-to": []})
        data = tomllib.loads(out)
        self.assertEqual(data["team"]["people"], [{"github": "a", "tracker": "a.b", "name": "Аня"}])
        self.assertEqual(data["tracker"]["statuses"], {"active": ["В работе"], "ready-to": []})
        two = CONFIG + '\n[[repo]]\nname = "x/y"\npath = "/tmp"\n'
        out = tomledit.remove_table(two, "repo", 0)
        self.assertEqual([r["name"] for r in tomllib.loads(out)["repo"]], ["x/y"])
        self.assertIn("# мой конфиг", out)
        self.assertEqual(tomllib.loads(out)["schedule"]["time"], "12:00")


class Ui:
    """Настоящее меню в псевдотерминале: клавиши пишутся в pty сразу (копятся в буфере, меню читает их по порядку),
    ждём только нужную строку в выводе (expect) и выход процесса (finish). Внешнего нет: gh и opencode — подставные,
    сеть (models.dev) — через мёртвый прокси."""

    def __init__(self, rows=40, cols=110, text=CONFIG, cwd=None, home_files=None, start="pullwarden —"):
        self.d = tempfile.mkdtemp(prefix="pullwarden menu ")
        self.cfg = os.path.join(self.d, "config.toml")
        if text is not None:
            Path(self.cfg).write_text(text, encoding="utf-8")
        for rel, body in (home_files or {}).items():
            Path(self.d, "home", rel).parent.mkdir(parents=True, exist_ok=True)
            Path(self.d, "home", rel).write_text(body, encoding="utf-8")
        bin_ = Path(self.d, "bin")
        bin_.mkdir()
        claude = ('if [ "$2" = install ]; then echo "$@" >> "$(dirname "$0")/installed.log"; echo ok; '
                  'else echo "[]"; fi')
        for name, body in (("gh", "exit 1"), ("opencode", "printf 'acme/big-1\\nacme/small\\nother/x\\n'"),
                           ("claude", claude)):
            Path(bin_, name).write_text(f"#!/bin/sh\n{body}\n")
            os.chmod(bin_ / name, 0o755)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            # свой HOME и PATH без launchctl/systemctl/crontab: меню не должно ничего ставить в систему (17:44 поставило)
            os.makedirs(os.path.join(self.d, "home"), exist_ok=True)
            os.environ.update(TERM="xterm-256color", PULLWARDEN_CONFIG=self.cfg, PYTHONPATH=str(ROOT / "src"),
                              XDG_STATE_HOME=os.path.join(self.d, "state"), HOME=os.path.join(self.d, "home"),
                              XDG_CONFIG_HOME=os.path.join(self.d, "home", ".config"), PULLWARDEN_NO_NOTIFY="1",
                              PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}",
                              https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", EDITOR="", VISUAL="")
            if cwd:
                os.chdir(cwd)
            os.execvp(sys.executable, [sys.executable, "-m", "pullwarden", "menu"])
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.out, self.alive, self.seen = b"", True, 0
        self.expect(start)  # до первого кадра не пишем: curses при старте сбрасывает ввод

    def _pump(self, timeout):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if r:
            try:
                chunk = os.read(self.fd, 65536)
            except OSError:
                chunk = b""
            self.out += chunk
            self.alive = bool(chunk)

    def expect(self, text, timeout=15):
        """Ждать text в выводе после прошлого expect; нет за timeout — падение с хвостом вывода."""
        end = time.time() + timeout
        while self.alive and time.time() < end:
            at = self.out.decode("utf-8", "replace").find(text, self.seen)
            if at >= 0:
                self.seen = at + len(text)
                return
            self._pump(0.05)
        at = self.out.decode("utf-8", "replace").find(text, self.seen)
        if at < 0:
            raise AssertionError(f"нет «{text}» в выводе меню:\n{self.tail()}")
        self.seen = at + len(text)

    def keys(self, *ks):
        for k in ks:
            os.write(self.fd, k.encode())
            self._pump(0)  # pty не переполнится: вывод меню вычитывается по ходу

    def tail(self, n=2500):
        return self.out.decode("utf-8", "replace")[-n:]

    def finish(self, timeout=20, key="q"):
        os.write(self.fd, key.encode())
        end = time.time() + timeout
        while self.alive and time.time() < end:
            self._pump(0.05)
        _, status = os.waitpid(self.pid, 0)
        return os.waitstatus_to_exitcode(status)

    def config(self):
        return Path(self.cfg).read_text(encoding="utf-8")


def go(n):
    return [DOWN] * n


class MenuUiTest(unittest.TestCase):
    def test_edits_write_only_their_values(self):
        ui = Ui()
        ui.keys(*go(COMMENT), " ")                                    # comment: true → false
        ui.keys(*go(MAXPR - COMMENT), ENTER, "abc" + ENTER)           # неверное число — не пишется
        ui.expect("нужно целое")
        ui.keys(ENTER, "7" + ENTER)
        ui.keys(*[UP] * (MAXPR - ENGINE), " ")                         # движок по кругу: claude → opencode
        ui.keys(*[UP] * (ENGINE - TIME), ENTER, "9:05" + ENTER)        # время → "09:05"
        self.assertEqual(ui.finish(), 0)
        text = ui.config()
        data = tomllib.loads(text)
        self.assertEqual(data["schedule"]["time"], "09:05")
        self.assertEqual(data["repo"][0]["comment"], False)
        self.assertEqual(data["repo"][0]["max_prs"], 7)
        self.assertEqual(data["repo"][0]["engine"], "opencode")
        for keep in ("# мой конфиг", "# пн–сб", "# главный"):
            self.assertIn(keep, text)

    def test_multi_choice_days_and_skip_labels(self):
        ui = Ui()
        ui.keys(*go(DAYS_), ENTER, DOWN, DOWN, " ", ENTER)            # mon,tue + wed
        ui.keys(*go(SKIP - DAYS_), ENTER, DOWN, " ", ENTER)           # «Готово»
        self.assertEqual(ui.finish(), 0)
        data = tomllib.loads(ui.config())
        self.assertEqual(data["schedule"]["days"], ["mon", "tue", "wed"])
        self.assertEqual(data["repo"][0]["skip_labels"], ["Готово"])

    def test_cancel_and_invalid_time_leave_file(self):
        ui = Ui()
        ui.keys(*go(DAYS_), ENTER, " ", "q")                           # отметил и отменил
        ui.keys(*[UP] * (DAYS_ - TIME), ENTER, "25:00" + ENTER)
        ui.expect("нужно ЧЧ:ММ")
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(ui.config(), CONFIG)

    def test_small_terminal_scrolls_and_wraps(self):
        ui = Ui(rows=10, cols=60)
        ui.keys(UP, *[UP] * (N_ROWS - 1 - MERGE_OK), ENTER, DOWN, DOWN, ENTER)  # с первого вверх — к концу; «Готово»
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(tomllib.loads(ui.config())["repo"][0]["labels_on_merge_ok"], "Готово")  # "" → На ревью → Готово

    def test_time_change_does_not_install_schedule(self):
        real = Path.home() / "Library/LaunchAgents/dev.pullwarden.review.plist"  # у человека оно может стоять
        before = real.stat().st_mtime_ns if real.exists() else None
        ui = Ui()
        ui.keys(*go(TIME), ENTER, "9:05" + ENTER)
        ui.expect("расписание не стоит")
        self.assertEqual(ui.finish(), 0)
        self.assertFalse(list(Path(ui.d, "home").rglob("*.plist")))
        self.assertEqual(real.stat().st_mtime_ns if real.exists() else None, before)  # настоящее расписание не тронуто

    def test_doctor_action_runs_and_returns(self):
        ui = Ui()
        ui.keys(*go([t for t, _ in menu.ACTIONS].index("Проверить окружение")), ENTER)
        ui.expect("git")
        ui.expect("Enter — вернуться в меню")                           # меню снова читает клавиши только после этого
        ui.keys(ENTER)
        ui.expect("pullwarden —")
        self.assertEqual(ui.finish(), 0)

    def test_first_run_creates_config_and_adds_repo_from_clone(self):
        import subprocess
        clone = Path(tempfile.mkdtemp(prefix="clone "))
        subprocess.run(["git", "init", "-q", str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "remote", "add", "origin", "git@github.com:acme/shop.git"], check=True)
        (clone / "AGENTS.md").write_text("x")
        from unittest import mock
        with mock.patch.dict(os.environ, {"LC_ALL": "ru_RU.UTF-8"}):
            ui = Ui(text=None, cwd=str(clone), start="Language / Язык")
        ui.keys(ENTER)  # язык системы — первым
        ui.expect("репозиториев нет")
        pos, n = _positions(menu_config_base())
        ui.keys(*[UP] * (n - pos["Добавить репозиторий"]), ENTER, ENTER, ENTER)  # путь и имя — подсказанные
        ui.expect("добавлен acme/shop")
        self.assertEqual(ui.finish(), 0)
        repo = tomllib.loads(ui.config())["repo"][0]
        self.assertEqual((repo["name"], Path(repo["path"]).resolve(), repo["rules"]), ("acme/shop", clone.resolve(), ["AGENTS.md"]))

    def test_own_value_in_list_and_people(self):
        ui = Ui(text=CONFIG.replace("[schedule]", '[team]\nme = "boss"\n\n[schedule]'))
        ui.keys(*go(POS["разработчики"]), ENTER)                       # gh подставной и падает — список пуст
        ui.keys(ENTER, "dev1" + ENTER, ENTER)                            # «вписать своё», затем сохранить
        ui.keys(DOWN, DOWN, ENTER)                                       # логины в трекере и имена
        ui.keys(DOWN, ENTER, "d.one" + ENTER, "Дима" + ENTER, "q")       # boss, dev1 → dev1
        self.assertEqual(ui.finish(), 0)
        team = tomllib.loads(ui.config())["team"]
        self.assertEqual(team["devs"], ["dev1"])
        self.assertEqual(team["people"], [{"github": "dev1", "tracker": "d.one", "name": "Дима"}])

    def test_model_picked_from_list_for_claude(self):
        ui = Ui()
        ui.keys(*go(MODEL), ENTER)
        ui.expect("по умолчанию")
        ui.keys(DOWN, ENTER)                                           # "" → opus
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(tomllib.loads(ui.config())["repo"][0]["model"], "opus")

    def test_opencode_model_provider_then_model(self):
        ui = Ui(text=CONFIG.replace('comment = true', 'comment = true\nengine = "opencode"'))
        ui.keys(*go(MODEL), ENTER, DOWN, ENTER)                        # провайдеры подставного opencode: acme
        ui.expect("модель acme")
        ui.keys(DOWN, ENTER)                                           # acme/small; other/x в списке acme нет
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(tomllib.loads(ui.config())["repo"][0]["model"], "acme/small")

    def test_leave_any_field_without_changes(self):
        ESC = "\x1b"
        ui = Ui()
        ui.keys(*go(TIME), ENTER, "07:30", ESC)                        # набрал и передумал
        ui.expect("отменено")
        ui.keys(ENTER, ENTER)                                          # Enter на старом значении
        ui.expect("без изменений")
        ui.keys(DOWN, ENTER, " ", ESC)                                 # дни: снял галочку и вышел
        ui.expect("отменено")
        ui.keys(*go(MAXPR - DAYS_), ENTER, "q")                        # q в строке ввода — это буква, не выход
        ui.keys(ESC)
        ui.expect("отменено")
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(ui.config(), CONFIG)                          # файл не тронут вовсе

    def test_text_field_backspace_clears_and_edits(self):
        ui = Ui()
        ui.keys(*go(TIME), ENTER, "\x7f", "9:5", "\x7f", "05", ENTER)  # стёр 12:00, набрал 9:5, поправил на 9:05
        ui.expect("сохранено")
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(tomllib.loads(ui.config())["schedule"]["time"], "09:05")

    def test_cyrillic_input_and_backspace(self):
        # getstr работал с байтами: Backspace съедал полсимвола кириллицы — в поле и в конфиге были кракозябры
        ui = Ui()
        ui.keys(*go(POS["маркер своих комментариев"]), ENTER, "Андрей И.Ж", "\x7f", "Б.", ENTER)
        ui.expect("сохранено")
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(tomllib.loads(ui.config())["repo"][0]["marker"], "Андрей И.Б.")

    def test_cursor_keys_in_text_field(self):
        LEFT, HOME, END, DEL = "\x1bOD", "\x1bOH", "\x1bOF", "\x1b[3~"
        ui = Ui()
        ui.keys(*go(POS["маркер своих комментариев"]), ENTER, "абв", LEFT, LEFT, "Х", HOME, "<", DEL, END, ">", ENTER)
        ui.expect("сохранено")                                         # абв → аХбв → <аХбв → <Хбв → <Хбв>
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(tomllib.loads(ui.config())["repo"][0]["marker"], "<Хбв>")

    def test_hotkeys_work_in_russian_layout(self):
        ui = Ui()
        ui.keys(*["о"] * COMMENT, " ")                                  # о — это j: вниз до «писать в GitHub»
        ui.expect("сохранено")
        ui.keys("о", " ")                                               # ниже — «пропускать draft»: true → false
        ui.expect("сохранено")
        ui.keys("л", " ")                                               # л — это k: обратно вверх, comment снова true
        ui.expect("сохранено")
        self.assertEqual(ui.finish(key="й"), 0)                         # й — это q: выход
        repo = tomllib.loads(ui.config())["repo"][0]
        self.assertEqual((repo["comment"], repo["skip_drafts"]), (True, False))

    def test_plugin_not_installed_is_installed_in_chosen_scope(self):
        text = CONFIG.replace("comment = true", "comment = true\nplugins = []")
        pos, _ = _positions(text)
        ui = Ui(text=text)
        ui.keys(*go(pos["плагины для ревью (Claude Code)"]), ENTER)
        ui.expect("не установлен")                                     # рекомендованный, у подставного claude ничего нет
        ui.keys(" ", ENTER)
        ui.expect("поставить куда")
        ui.keys(ENTER)                                                 # local — первая
        ui.expect("сохранено")
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(tomllib.loads(ui.config())["repo"][0]["plugins"], ["pr-review-toolkit@claude-plugins-official"])
        log = Path(ui.d, "bin", "installed.log").read_text()
        self.assertIn("plugin install pr-review-toolkit@claude-plugins-official --scope local", log)

    def test_plugin_install_cancelled_changes_nothing(self):
        text = CONFIG.replace("comment = true", "comment = true\nplugins = []")
        pos, _ = _positions(text)
        ui = Ui(text=text)
        ui.keys(*go(pos["плагины для ревью (Claude Code)"]), ENTER)
        ui.expect("не установлен")
        ui.keys(" ", ENTER)
        ui.expect("поставить куда")
        ui.keys("\x1b")
        ui.expect("ничего не изменено")
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(ui.config(), text)
        self.assertFalse(Path(ui.d, "bin", "installed.log").exists())

    def test_subagents_and_prompt_file_from_template(self):
        ui = Ui()
        ui.keys(*go(POS["субагентов на PR (0 — без них)"]), ENTER, "x", ENTER)   # не число — не пишется
        ui.expect("нужно целое 0 или больше")
        ui.keys(ENTER, "2", ENTER)
        ui.expect("сохранено")
        ui.keys(*go(POS["дополнение к промпту ревью (файл)"] - POS["субагентов на PR (0 — без них)"]), ENTER, ENTER)
        ui.expect("сохранено")
        self.assertEqual(ui.finish(), 0)
        repo = tomllib.loads(ui.config())["repo"][0]
        self.assertEqual(repo["subagents"], 2)
        made = Path(repo["review_extra"].replace("~", str(Path.home()), 1))
        self.assertEqual(made.parent, Path(ui.d))                      # рядом с конфигом
        self.assertIn("Дополнение к промпту ревью", made.read_text())

    def test_tracker_server_from_project_settings_and_status_fields(self):
        text = '[tracker]\nkind = "youtrack"\n\n' + CONFIG
        clone = os.path.realpath("/tmp")
        home = {".claude.json": json.dumps({"mcpServers": {"other": {"url": "g"}},
                                            "projects": {clone: {"mcpServers": {"yt": {"url": "l"}}}}})}
        pos, _ = _positions(text)
        ui = Ui(text=text, home_files=home)
        ui.keys(*go(pos["сервер трекера (MCP из настроек движка)"]), ENTER)
        ui.expect("other")
        ui.keys(DOWN, DOWN, ENTER)                                     # "", other, yt → yt
        ui.expect("сохранено")
        ui.keys(DOWN, DOWN, DOWN, ENTER)                               # статусы и поля
        ui.expect("необязательно")
        ui.keys(ENTER, ENTER, "В работе", ENTER, ENTER)               # «в работе»: вписать своё, сохранить
        ui.keys(*[DOWN] * 5, ENTER, "Оценка", ENTER, "q")              # поле «оценка»
        ui.expect("сохранено")
        self.assertEqual(ui.finish(), 0)
        t = tomllib.loads(ui.config())["tracker"]
        self.assertEqual((t["server"], t["statuses"], t["fields"]), ("yt", {"active": ["В работе"]}, {"estimate": "Оценка"}))

    def test_delete_repo_asks_and_keeps_rest(self):
        ui = Ui(text=CONFIG + '\n[[repo]]\nname = "x/y"\npath = "/tmp"\n')
        pos, n = _positions(CONFIG + '\n[[repo]]\nname = "x/y"\npath = "/tmp"\n')
        ui.keys(*go(pos["удалить этот репозиторий из конфига"]), ENTER, ENTER)  # по умолчанию «нет»
        ui.expect("не удалено")
        ui.keys(ENTER, "да" + ENTER)
        self.assertEqual(ui.finish(), 0)
        self.assertEqual([r["name"] for r in tomllib.loads(ui.config())["repo"]], ["x/y"])


def menu_config_base():
    from pullwarden import config
    return config.example(with_repo=False)


class PickedRunTest(unittest.TestCase):
    def test_picked_runs_open_report(self):
        """Выборочные запуски из меню открывают отчёт сами, как полный прогон."""
        from unittest import mock
        repo = menu.config.Repo(name="o/r", path="/tmp")
        cfg = menu.config.Config(repos=[repo], schedule=menu.config.Schedule(), path=Path("/tmp/c.toml"))
        for action, want in (("pick-review", ["review"]), ("pick-fix", ["fix"]), ("pick-fix-dry", ["fix", "--dry"]),
                             ("pick-auto", ["auto"])):
            with mock.patch.object(menu.curses, "wrapper", side_effect=[action, repo, [5], None]), \
                    mock.patch.object(menu.config, "load", return_value=cfg), \
                    mock.patch.object(menu.config, "config_path", return_value=Path("/tmp")), \
                    mock.patch.object(menu.github, "open_prs", return_value=[{"isDraft": False}]), \
                    mock.patch.object(menu.github, "me", return_value="me"), \
                    mock.patch("builtins.input"), mock.patch.object(menu, "wait_child") as run:
                menu.main()
            args = run.call_args[0][0]
            self.assertIn("--open", args, action)
            for x in want:
                self.assertIn(x, args)

    def test_terminal_left_raw_by_run_is_restored_before_enter(self):
        """Прогон (например, параллельные gh) оставил терминал в сыром режиме: к ожиданию Enter режим возвращён,
        иначе Enter и Ctrl+C не работают и меню висит."""
        import tty
        from unittest import mock
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        stdin = os.fdopen(slave, "r")
        self.addCleanup(stdin.close)
        repo = menu.config.Repo(name="o/r", path="/tmp")
        cfg = menu.config.Config(repos=[repo], schedule=menu.config.Schedule(), path=Path("/tmp/c.toml"))
        seen = []
        with mock.patch.object(menu.sys, "stdin", stdin), \
                mock.patch.object(menu.curses, "wrapper", side_effect=["pick-review", repo, [5], None]), \
                mock.patch.object(menu.config, "load", return_value=cfg), \
                mock.patch.object(menu.config, "config_path", return_value=Path("/tmp")), \
                mock.patch.object(menu.github, "open_prs", return_value=[{"isDraft": False}]), \
                mock.patch.object(menu.github, "me", return_value="me"), \
                mock.patch.object(menu, "wait_child", side_effect=lambda args: tty.setraw(slave)), \
                mock.patch("builtins.input", side_effect=lambda *a: seen.append(termios.tcgetattr(slave)[3])):
            menu.main()
        self.assertTrue(seen and seen[0] & termios.ICANON and seen[0] & termios.ISIG)


if __name__ == "__main__":
    unittest.main()


class PickTest(unittest.TestCase):
    def test_reviewed_column_follows_seen_head(self):
        # повторное ревью без новых находок комментария не пишет: «проверен» — по reviewed.json, как в `pullwarden prs`
        from pullwarden.config import Repo
        repo = Repo(name="o/r", path="/x")
        p = {"number": 5, "headRefOid": "h1", "comments": {"nodes": [
            {"author": {"login": "me"}, "createdAt": "2026-01-03T10:00:00Z", "body": repo.marker}]}}
        self.assertEqual(menu.reviewed_cell(repo, p, "me", {"o/r#5": {"head": "h1"}}), "проверен")
        self.assertEqual(menu.reviewed_cell(repo, p, "me", {"o/r#5": {"head": "h1", "unread": ["big.php"]}}), "не дочитан")
        self.assertEqual(menu.reviewed_cell(repo, p, "me", {"o/r#5": {"head": "h0"}}), "2026-01-03")
        self.assertEqual(menu.reviewed_cell(repo, dict(p, comments={"nodes": []}), "me", {}), "—")
        self.assertEqual(menu.reviewed_cell(repo, {"number": 5, "comments": {"nodes": []}}, "me", {"o/r#5": {"head": ""}}), "—")

    def test_pick_with_ghost_author_returns_numbers(self):
        script = (
            "import curses, json, sys\n"
            f"sys.path.insert(0, {str(ROOT / 'src')!r})\n"
            "from pullwarden import menu\n"
            "from pullwarden.config import Repo\n"
            "n = lambda num, author: {'number': num, 'isDraft': False, 'author': author, 'updatedAt': '2026-01-01T00:00:00Z',"
            " 'title': f'PR {num}', 'labels': {'nodes': [{'name': 'Готово'}, {'name': 'bug'}]}, 'comments': {'nodes': []}}\n"
            "repo = Repo(name='o/r', path='/x', status_labels=['Готово'])\n"
            "res = curses.wrapper(menu.pick_prs, repo, [n(5, None), n(6, {'login': 'dev'})], 'me')\n"
            "open(sys.argv[1], 'w').write(json.dumps(res))\n")
        d = tempfile.mkdtemp()
        out = os.path.join(d, "res.json")
        pid, fd = pty.fork()
        if pid == 0:
            os.environ["TERM"] = "xterm-256color"
            os.execvp(sys.executable, [sys.executable, "-c", script, out])
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 20, 120, 0, 0))
        buf = b""

        def read(t):
            nonlocal buf
            end = time.time() + t
            while time.time() < end:
                r, _, _ = select.select([fd], [], [], 0.05)
                if r:
                    try:
                        buf += os.read(fd, 65536)
                    except OSError:
                        return
        read(1.5)
        for k in (DOWN, " ", ENTER):
            os.write(fd, k.encode())
            read(0.3)
        read(1.0)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, buf.decode("utf-8", "replace")[-800:])
        self.assertEqual(len(__import__("json").loads(Path(out).read_text())), 1)
        screen = buf.decode("utf-8", "replace")
        self.assertIn("ghost", screen)   # PR удалённого пользователя показан, а не уронил выбор
        self.assertIn("bug", screen)     # прочие лейблы видны

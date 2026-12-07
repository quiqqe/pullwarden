"""Локализация: каталог полон, подстановки совпадают, английский интерфейс и промпты без русского текста."""
import ast
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"
import re
import string
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from pullwarden import blocks, config, fix, i18n, menu, morning, review, skills  # noqa: E402
from pullwarden.catalog_en import EN  # noqa: E402
from pullwarden.config import Repo  # noqa: E402

CYR = re.compile("[а-яёА-ЯЁ]")
SRC = ROOT / "src" / "pullwarden"
# не тексты для человека: раскладка клавиатуры, узнавание своих ответов, названия разделов промпта, сам выбор языка
ALLOWED = {"RU", "PREFIXES", "SECTIONS", "UI", "LANGS", "LINES", "ALL"}
PR = {"number": 7, "title": "t", "headRefOid": "a" * 40, "headRefName": "b", "additions": 9000, "deletions": 1}


def sources():
    return [p for p in SRC.rglob("*.py") if p.name not in ("catalog_en.py", "i18n.py")]


class English(unittest.TestCase):
    def setUp(self):
        i18n.set_lang("en")
        self.addCleanup(i18n.set_lang, i18n.DEFAULT)


class CatalogTest(unittest.TestCase):
    def test_every_russian_text_is_wrapped_and_translated(self):
        for p in sources():
            tree = ast.parse(p.read_text(encoding="utf-8"))
            docs = {n.body[0].value for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
                    and n.body and isinstance(n.body[0], ast.Expr)}
            wrapped, keys = set(), []
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_t" and isinstance(n.args[0], ast.Constant):
                    wrapped.add(n.args[0])
                    keys.append(n.args[0].value)
            for n in tree.body:
                if isinstance(n, ast.Assign):  # таблицы переводятся при показе
                    inner = {c for c in ast.walk(n.value) if isinstance(c, ast.Constant)}
                    wrapped |= inner
                    if n.targets[0].id not in ALLOWED:
                        keys += [c.value for c in inner if isinstance(c.value, str) and CYR.search(c.value)]
            bare = [(n.lineno, n.value[:60]) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and CYR.search(n.value) and n not in wrapped and n not in docs]
            if p.name == "results.py":
                bare = [b for b in bare if "Вердикт|Verdict" not in b[1]]  # узнаёт вердикт на обоих языках
            if p.name == "cli.py":
                bare = [b for b in bare if not b[1].startswith("Language / Язык")]
            if p.name == "menu.py":
                bare = [b for b in bare if not b[1].startswith(" Language / Язык")]
            if p.name == "__init__.py" and p.parent == SRC:
                bare = []  # проверка версии Python — до загрузки языка
            self.assertEqual(bare, [], p.name)
            for k in keys:
                if CYR.search(k):
                    self.assertIn(k, EN, p.name)

    def test_placeholders_match_and_no_russian_left(self):
        def holders(s):
            return [(f, spec, conv) for _, f, spec, conv in string.Formatter().parse(s) if f is not None]
        for k, v in EN.items():
            if k != "Язык / Language":
                self.assertFalse(CYR.search(v), v)
            if "{" in k:
                self.assertEqual(holders(k), holders(v), k)

    def test_prompts_exist_in_both_languages_with_same_fields(self):
        for ru in sorted((SRC / "prompts" / "ru").iterdir()):
            en = SRC / "prompts" / "en" / ru.name
            self.assertTrue(en.is_file(), ru.name)
            text = en.read_text(encoding="utf-8")
            self.assertFalse(CYR.search(text), en)
            if ru.name in ("review.md", "fix.md"):
                f = lambda p: sorted({x for _, x, _, _ in string.Formatter().parse(p.read_text(encoding="utf-8")) if x})
                self.assertEqual(f(ru), f(en), ru.name)
        for d in (SRC / "skills").iterdir():
            self.assertFalse(CYR.search((d / "SKILL.en.md").read_text(encoding="utf-8")), d.name)
            self.assertTrue((d / "SKILL.ru.md").is_file())


class EnglishTextsTest(English):
    def test_review_and_fix_prompts(self):
        repo = Repo(name="o/r", path="/x", subagents=2, labels_on_blockers="Changes", fix_skills=["correctness"])
        p = review.prompt(repo, PR, {"size": 9000, "prev": "b" * 40}, "lead", ["p:a"])
        self.assertFalse(CYR.search(p), CYR.search(p))
        parsed = blocks.parse(p)
        self.assertEqual((list(parsed.comments), len(parsed.inline), len(parsed.notes)), ([7], 1, 1))
        self.assertFalse(CYR.search(fix.prompt(PR, [], "/w", repo)))
        self.assertFalse(CYR.search(skills.section(["correctness", "silent-failures", "test-quality"])))

    def test_custom_review_section(self):
        own = Path(tempfile.mkdtemp(), "own.md")
        own.write_text("ONLY SQL")
        p = review.prompt(Repo(name="o/r", path="/x", review_prompt=str(own), review_extra=str(own)), PR)
        check = p.split("## What to check\n", 1)[1].split("## What to output\n", 1)[0]
        self.assertTrue(check.startswith("ONLY SQL"))
        self.assertFalse(CYR.search(menu.prompt_template("review_prompt")))

    def test_summary_prompt(self):
        cfg = config.Config(repos=[Repo(name="o/r", path="/x")], schedule=config.Schedule(), path=Path("/c"))
        for note in ("", "none"):
            self.assertFalse(CYR.search(morning.summary_prompt(cfg, "R", True, note)))

    def test_replies_recognized_in_both_languages(self):
        self.assertEqual(fix.reply_text("fixed", "done", "abcdef1234567"), "**🛡️ Pullwarden · ✅ fixed** in abcdef1234\n\ndone")
        for body in ("АВТО: fixed. x", "AUTO: fixed. x", "**🛡️ Pullwarden · ✅ исправлено**\n\nx", "**🛡️ Pullwarden · 🚫 not fixed**\n\nx"):
            thread = {"isResolved": False, "comments": {"nodes": [{"author": None, "body": body}]}}
            self.assertEqual(fix.open_threads({"reviewThreads": {"nodes": [thread]}, "comments": {"nodes": []}}, "m"), [])

    def test_example_config_loads_in_both_languages(self):
        for code in i18n.LANGS:
            i18n.set_lang(code)
            p = Path(tempfile.mkdtemp(), "c.toml")
            p.write_text(config.example(), encoding="utf-8")
            self.assertEqual(config.load(p).ui.language, code)
            self.assertEqual(i18n.lang(), code)

    def test_old_config_without_language_is_russian_and_bad_one_is_an_error(self):
        p = Path(tempfile.mkdtemp(), "c.toml")
        repo = '[[repo]]\nname = "o/r"\npath = "/tmp"\n'
        p.write_text(repo)
        self.assertEqual((config.load(p).ui.language, i18n.lang()), ("ru", "ru"))
        p.write_text('[ui]\nlanguage = "de"\n' + repo)
        with self.assertRaises(ValueError):
            config.load(p)

    def test_system_language_without_config(self):
        for env, want in (({"LANG": "ru_RU.UTF-8"}, "ru"), ({"LANG": "en_US.UTF-8"}, "en"), ({"LC_ALL": "C", "LANG": "ru_RU"}, "en"), ({}, "en")):
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(i18n.detect(), want, env)


class FirstRunTest(unittest.TestCase):
    def ui(self, text=None, **kw):
        from test_menu import Ui
        return Ui(text=text, start="Language / Язык" if text is None else "pullwarden", **kw)

    def test_asks_language_and_writes_it(self):
        from test_menu import DOWN, ENTER
        with mock.patch.dict(os.environ, {"LC_ALL": "en_US.UTF-8"}):
            ui = self.ui()
            ui.keys(ENTER)  # язык системы — первым
            ui.expect("Issue tracker")
            self.assertEqual(ui.finish(), 0)
            self.assertEqual(tomllib.loads(ui.config())["ui"]["language"], "en")
            self.assertFalse(CYR.search(ui.config()))
            ui = self.ui()
            ui.keys(DOWN, ENTER)
            ui.expect("Трекер задач")
            self.assertEqual(ui.finish(), 0)
            self.assertEqual(tomllib.loads(ui.config())["ui"]["language"], "ru")

    def test_quit_on_language_question_writes_nothing(self):
        ui = self.ui()
        self.assertEqual(ui.finish(), 0)
        self.assertFalse(Path(ui.cfg).exists())

    def test_existing_config_is_not_asked_and_language_changes_in_menu(self):
        from test_menu import CONFIG, _positions, go
        pos, _ = _positions(CONFIG)
        ui = self.ui(text=CONFIG)
        ui.keys(*go(pos["Язык / Language"]), " ")  # ru → en по кругу
        ui.expect("Issue tracker")
        ui.expect("saved")
        self.assertEqual(ui.finish(), 0)
        self.assertEqual(tomllib.loads(ui.config())["ui"]["language"], "en")
        self.assertIn("# мой конфиг", ui.config())

    def test_cli_help_follows_language(self):
        d = tempfile.mkdtemp()
        for code, word in (("en", "open a report"), ("ru", "открыть отчёт")):
            p = Path(d, f"{code}.toml")
            p.write_text(f'[ui]\nlanguage = "{code}"\n')
            out = subprocess.run([sys.executable, "-m", "pullwarden", "--help"], capture_output=True, text=True, encoding="utf-8",
                                 env=dict(os.environ, PULLWARDEN_CONFIG=str(p), PYTHONPATH=str(ROOT / "src"), PYTHONUTF8="1")).stdout
            self.assertIn(word, " ".join(out.split()))
        out = subprocess.run([sys.executable, "-m", "pullwarden", "config", "init", "--lang", "en"], capture_output=True, text=True,
                             encoding="utf-8", env=dict(os.environ, PULLWARDEN_CONFIG=d + "/new.toml", PYTHONPATH=str(ROOT / "src"))).stdout
        self.assertIn("created", out)
        self.assertEqual(tomllib.loads(Path(d, "new.toml").read_text())["ui"]["language"], "en")


if __name__ == "__main__":
    unittest.main()

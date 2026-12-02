"""Навыки: разбор SKILL.md, встроенные и свои, попадание в промпты, права движков на собственные навыки агента."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"  # тесты не шлют уведомления ОС человеку
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import fix, preflight, review, skills  # noqa: E402
from pullwarden.config import Repo  # noqa: E402
from pullwarden.engines import Mode, Policy, get  # noqa: E402
from pullwarden.engines.opencode import permissions  # noqa: E402

PR = {"number": 7, "title": "PR 7", "headRefOid": "abcdef0123", "headRefName": "b", "baseRefOid": "base0000"}


class SkillsTest(unittest.TestCase):
    def test_builtin_and_frontmatter(self):
        s = skills.load("silent-failures")
        self.assertEqual(s.name, "silent-failures")
        self.assertIn("проглатываются", s.description)
        self.assertNotIn("---", s.body)

    def test_own_skill_dir_and_file_and_braces(self):
        d = Path(tempfile.mkdtemp()) / "php-rules"
        d.mkdir()
        (d / "SKILL.md").write_text("---\nname: php\ndescription: правила PHP\n---\nНе используй getenv(). Пример: {x}\n")
        self.assertEqual(skills.load(str(d)).name, "php")
        self.assertEqual(skills.load(str(d / "SKILL.md")).body, "Не используй getenv(). Пример: {x}")
        p = review.prompt(Repo(name="o/r", path="/x", skills=[str(d)]), PR)  # фигурные скобки навыка не ломают шаблон
        self.assertIn("### php — правила PHP", p)
        self.assertIn("Пример: {x}", p)

    def test_unknown_lists_builtin(self):
        with self.assertRaises(ValueError) as e:
            skills.load("nope")
        self.assertIn("correctness", str(e.exception))
        with self.assertRaises(ValueError):
            skills.load("~/nonexistent-skill-dir")

    def test_review_defaults_and_fix_skills(self):
        p = review.prompt(Repo(name="o/r", path="/x"), PR)
        for name in skills.BUILTIN_REVIEW:
            self.assertIn(f"### {name}", p)
        self.assertNotIn("## Навыки", review.prompt(Repo(name="o/r", path="/x", skills=[]), PR))
        t = [{"id": "T1", "path": "a", "line": 1, "comments": []}]
        self.assertIn("### correctness", fix.prompt(dict(PR), t, "/wt", Repo(name="o/r", path="/x", fix_skills=["correctness"])))
        self.assertNotIn("## Навыки", fix.prompt(dict(PR), t, "/wt", Repo(name="o/r", path="/x")))

    def test_preflight_reports_bad_skill(self):
        checks = preflight.repo_checks(Repo(name="o/r", path="/x", skills=["correctness", "~/nope-skill"]))
        bad = [c for c in checks if "навык" in c.what and not c.ok]
        self.assertEqual([c.what for c in bad], ["o/r: навык ~/nope-skill"])


class HostSkillsPermissionsTest(unittest.TestCase):
    def flags(self, mode, agent):
        f = get("claude").flags(Policy(mode, "/w", host=agent))
        allow = f[f.index("--tools") + 1].split(",") + f[f.index("--allowedTools") + 1].split(",")
        return allow, f[f.index("--disallowedTools") + 1].split(",")

    def test_claude(self):
        allow, deny = self.flags(Mode.REVIEW, False)
        self.assertNotIn("Skill", allow)
        self.assertIn("Skill", deny)
        allow, deny = self.flags(Mode.REVIEW, True)
        self.assertIn("Skill", allow)
        self.assertNotIn("Skill", deny)
        allow, deny = self.flags(Mode.FIX, True)  # в FIX свои навыки агента выключены всегда: в них бывают скрипты
        self.assertIn("Skill", deny)

    def test_opencode(self):
        oc = get("opencode")
        self.assertEqual(permissions(Policy(Mode.REVIEW, "/w"))["skill"], "deny")
        self.assertEqual(permissions(Policy(Mode.REVIEW, "/w", host=True))["skill"], "allow")
        self.assertEqual(permissions(Policy(Mode.FIX, "/w", host=True))["skill"], "deny")
        self.assertEqual(oc.env(Policy(Mode.REVIEW, "/w")).get("OPENCODE_DISABLE_EXTERNAL_SKILLS"), "1")
        self.assertEqual(permissions(Policy(Mode.SUMMARY, "/w", host=True))["skill"], "allow")
        self.assertNotIn("OPENCODE_DISABLE_EXTERNAL_SKILLS", {k for k, v in oc.env(Policy(Mode.REVIEW, "/w", host=True)).items()
                                                              if k not in os.environ})
        self.assertEqual(oc.env(Policy(Mode.FIX, "/w", host=True)).get("OPENCODE_DISABLE_EXTERNAL_SKILLS"), "1")


if __name__ == "__main__":
    unittest.main()

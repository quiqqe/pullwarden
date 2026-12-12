"""fix целиком: локальный «GitHub» (bare-репо через url.insteadOf), подставной gh, подставной движок, который правит
файлы в worktree. Настоящий GitHub не трогается."""
import json
import os

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"  # тесты не шлют уведомления ОС человеку
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import engines, fix  # noqa: E402
from pullwarden.config import Repo  # noqa: E402
from pullwarden.engines import Mode, Result  # noqa: E402

BRANCH = "feature/x"
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
q = next((x[6:] for x in a if x.startswith("query=")), "")
v = {x.split("=", 1)[0]: x.split("=", 1)[1] for x in a if "=" in x and not x.startswith("query=")}
with open(os.environ["GH_LOG"], "a") as f:
    f.write(json.dumps({"q": q[:30], "v": v}, ensure_ascii=False) + "\n")
def th(id, bodies, path="a.txt", line=1, outdated=False, side="RIGHT", resolved=False, kind="LINE"):
    return {"id": id, "subjectType": kind, "isResolved": resolved, "isOutdated": outdated, "path": path, "line": line, "startLine": None,
            "originalLine": line, "diffSide": side,
            "comments": {"nodes": [{"author": {"login": "bot"}, "body": b, "createdAt": "x",
                                    "url": "https://github.com/o/r/pull/7#discussion_" + id} for b in bodies]}}
ALL = {
    "T1": th("T1", ["исправь"]), "T2": th("T2", ["переименуй"]),
    "T3": th("T3", ["?", "АВТО: not fixed. Причина: уже"]), "T4": th("T4", ["закрыто"], resolved=True),
    "T5": th("T5", ["можно ли так"]), "T6": th("T6", ["поправь php"], path="x.php", line=2),
    "T7": th("T7", ["старое"], outdated=True), "T8": th("T8", ["про весь файл"], line=None),
    "T9": th("T9", ["удалённая строка"], side="LEFT"), "T11": th("T11", ["поправь"], path="док.txt"),
    "T12": th("T12", ["последствие тут, **Починить:** убрать строки 19–20"]), "T13": th("T13", ["чинить в other.txt"]),
    "T14": th("T14", ["исправь тут"]),
    "F1": th("F1", ["<!-- pullwarden -->\n`a.txt:1`\n\nhttps://github.com/o/r/blob/%s/a.txt#L1\n\nтип" % os.environ.get("HEAD_SHA")], kind="FILE"),
    "F20": th("F20", ["<!-- pullwarden -->\n`a.txt:20`\n\nhttps://github.com/o/r/blob/%s/a.txt#L17-L20\n\nтип" % os.environ.get("HEAD_SHA")], kind="FILE"),
    "F0": th("F0", ["про файл целиком"], kind="FILE"),
}
def note(id, body, mine=True, hidden=False):
    return {"id": id, "url": "https://x/pull/7#issuecomment-" + id, "body": body, "isMinimized": hidden, "viewerDidAuthor": mine}
M = "<!-- pullwarden -->\n"
NOTES = [note("N1", M + "### 🟡 Неблокирующее · внёс PR: нет теста"), note("N2", M + "### 🔴 Блокер · CI красный"),
         note("N3", M + "### 🟡 уже отвечено"), note("N4", M + "### 🟡 скрыто", hidden=True), note("N5", M + "### 🟡 чужое", mine=False),
         note("N6", M + "### 🛡️ Pullwarden · ревью"), note("N7", "АВТО: not fixed.\n\nhttps://x/pull/7#issuecomment-N3")]
if "reviewThreads" in q:
    ids = os.environ.get("THREADS", "T1,T2,T3,T4,T5,T6,T7,T8,T9").split(",")
    print(json.dumps({"data": {"repository": {"pullRequest": {
        "number": 7, "title": "PR 7", "state": "OPEN", "headRefName": "feature/x", "headRefOid": os.environ["HEAD_SHA"],
        "isCrossRepository": False, "comments": {"nodes": NOTES if os.environ.get("WITH_NOTES") else []},
        "reviewThreads": {"nodes": [ALL[i] for i in ids]}}}}}))
elif "state headRefOid" in q:
    print(json.dumps({"data": {"repository": {"pullRequest": {
        "state": "MERGED" if os.environ.get("STALE") else "OPEN", "headRefOid": os.environ.get("NEW_SHA") or os.environ["HEAD_SHA"]}}}}))
elif "minimizeComment" in q:
    print(json.dumps({"data": {}}))
elif "POST" in a:
    body = json.load(open(a[a.index("--input") + 1]))["body"]
    with open(os.environ["GH_LOG"], "a") as f:
        f.write(json.dumps({"q": "note", "v": {"path": a[3], "b": body}}, ensure_ascii=False) + "\n")
    print("https://x/new")
elif "addPullRequestReviewThreadReply" in q:
    if v["t"] == os.environ.get("FAIL_REPLY"):
        print("HTTP 502", file=sys.stderr); sys.exit(1)
    print(json.dumps({"data": {"addPullRequestReviewThreadReply": {"comment": {"url": "https://x/c/" + v["t"]}}}}))
elif "resolveReviewThread" in q:
    print(json.dumps({"data": {"resolveReviewThread": {"thread": {"isResolved": True}}}}))
else:
    sys.exit(3)
'''

# проверка из конфига: падает, если в файле два BAD и больше или смешаны концы строк
CHECKER = r'''import os, sys
with open(os.environ["CHECK_LOG"], "a") as f:
    f.write(sys.argv[1] + "\n")
data = open(sys.argv[1], "rb").read()
if sys.argv[2] == "crlf":  # как правило концов строк PSR12: CRLF — ошибка
    sys.exit(1 if b"\r\n" in data else 0)
crlf = b"\r\n" in data
mixed = crlf and data.replace(b"\r\n", b"").count(b"\n") > 0
sys.exit(1 if data.count(b"BAD") >= int(sys.argv[2]) or mixed else 0)
'''


class FakeEngine:
    def __init__(self, mode=""):
        self.mode, self.policies, self.prompts = mode, [], []

    def run(self, prompt, policy, model="", raw_path="", timeout=3600):
        self.policies.append(policy)
        self.prompts.append(prompt)
        wt, m = Path(policy.workdir), self.mode
        if m == "nochange":
            pass
        elif m == "farline":
            (wt / "a.txt").write_text("".join(f"l{i}\n" for i in range(1, 20)) + "changed\n")
        elif m == "othernamed":
            (wt / "other.txt").write_text("x\n")
        elif m == "cyr":
            (wt / "док.txt").write_text("исправлено\n")
        else:
            (wt / "a.txt").write_text("fixed\n" + "".join(f"l{i}\n" for i in range(2, 21)))
        php = {"php_bad": b"$b = 'BAD';", "php_ok": b"$c = 1;", "php_lf": b"$c = 1;"}
        if m in php:
            with open(wt / "x.php", "ab") as f:
                f.write(php[m] + (b"\n" if m == "php_lf" else b"\r\n"))
        if m == "outside":
            (wt / "other.txt").write_text("x\n")
        if m == "dashfile":
            (wt / "--version").write_text("x\n")
        if m == "suppress":
            (wt / "a.txt").write_text("fixed // phpcs:ignore\n")
        if m == "gitswap":
            (wt / ".git").write_text("gitdir: " + os.environ["MAIN_GITDIR"] + "\n")
        if os.environ.get("MOVE_REMOTE"):
            subprocess.run(["git", "-C", os.environ["AUTHOR_CLONE"], "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}"],
                           check=True, env=GIT_ENV)
        t1 = "" if m == "swallow" else "исправил строку\n"
        t6 = "fixed>>>\nпоправил php" if m in php else "not_fixed>>>\nне нужно"
        text = ("готово\n<<<THREAD T11 fixed>>>\nпоправил\n<<<END>>>\n<<<THREAD T1 fixed>>>\n" + t1 + "<<<END>>>\n"
                "<<<THREAD T6 " + t6 + "\n<<<END>>>\n<<<THREAD T7 fixed>>>\nуже исправлено\n<<<END>>>\n"
                "<<<THREAD T8 fixed>>>\nпоправил файл\n<<<END>>>\n<<<THREAD T9 fixed>>>\nубрал\n<<<END>>>\n"
                "<<<THREAD T2 not_fixed>>>\nимя по правилам\n<<<END>>>\n<<<THREAD T5 question>>>\nкакой вариант?\n<<<END>>>\n"
                "<<<THREAD F1 fixed>>>\nтип\n<<<END>>>\n<<<THREAD F20 fixed>>>\nтип\n<<<END>>>\n<<<THREAD F0 fixed>>>\nок\n<<<END>>>\n"
                f"<<<THREAD N1 fixed>>>\nдобавил тест в {'other.txt' if m == 'outside' else 'никуда'}\n<<<END>>>\n"
                "<<<THREAD N2 question>>>\nCI за автором\n<<<END>>>\n"
                "<<<THREAD T12 fixed>>>\nубрал строки\n<<<END>>>\n<<<THREAD T13 fixed>>>\nпоправил other.txt\n<<<END>>>\n"
                "<<<THREAD T14 fixed>>>\nпоправил other.txt\n<<<END>>>\n"
                "<<<THREAD CHUZHOY fixed>>>\nне из списка\n<<<END>>>")
        return Result(text=text, cost=0.5)


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True, env=GIT_ENV).stdout.strip()


class FixTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pullwarden fix ")
        self.remote = os.path.join(self.tmp, "gh", "o", "r.git")
        os.makedirs(os.path.dirname(self.remote))
        git("init", "-q", "--bare", self.remote, cwd=self.tmp)
        self.clone = os.path.join(self.tmp, "clone")
        git("init", "-q", self.clone, cwd=self.tmp)
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            git("config", k, v, cwd=self.clone)
        Path(self.clone, "a.txt").write_text("".join(f"l{i}\n" for i in range(1, 21)))
        Path(self.clone, "x.php").write_bytes(b"<?php\r\n$a = 'BAD';\r\n")  # CRLF и одно старое BAD
        Path(self.clone, "док.txt").write_text("старое\n")
        hook = Path(self.clone, ".git", "hooks", "pre-commit")
        hook.write_text("#!/bin/sh\nexit 1\n")  # хук репо всегда падает: коммит pullwarden не должен его запускать
        hook.chmod(0o755)
        git("add", ".", cwd=self.clone)
        git("commit", "-qm", "init", "--no-verify", cwd=self.clone)
        git("push", "-q", self.remote, f"HEAD:refs/heads/{BRANCH}", cwd=self.clone)
        self.base = git("rev-parse", "HEAD", cwd=self.clone)
        self.author = os.path.join(self.tmp, "author")
        git("clone", "-q", "-b", BRANCH, self.remote, self.author, cwd=self.tmp)
        for k, v in (("user.email", "a@a"), ("user.name", "a")):
            git("config", k, v, cwd=self.author)
        Path(self.author, "b.txt").write_text("author\n")
        git("add", ".", cwd=self.author)
        git("commit", "-qm", "author", cwd=self.author)
        bindir = os.path.join(self.tmp, "bin")
        os.mkdir(bindir)
        Path(bindir, "gh").write_text(FAKE_GH)
        os.chmod(os.path.join(bindir, "gh"), 0o755)
        checker = os.path.join(self.tmp, "checker.py")
        Path(checker).write_text(CHECKER)
        self.log = os.path.join(self.tmp, "gh.log")
        self.check_log = os.path.join(self.tmp, "check.log")
        self.old = dict(os.environ)
        os.environ.update(PATH=bindir + os.pathsep + os.environ["PATH"], GH_LOG=self.log, HEAD_SHA=self.base,
                          AUTHOR_CLONE=self.author, MAIN_GITDIR=os.path.join(self.clone, ".git"),
                          XDG_STATE_HOME=os.path.join(self.tmp, "state"), GIT_CONFIG_GLOBAL=os.devnull, CHECK_LOG=self.check_log,
                          GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_COUNT="1",
                          GIT_CONFIG_KEY_0=f"url.{self.tmp}/gh/.insteadOf", GIT_CONFIG_VALUE_0="https://github.com/")
        self.repo = Repo(name="o/r", path=self.clone,
                         checks=[{"glob": "*.php", "cmd": [sys.executable, checker, "{file}", "2"]}])
        self.orig_get = engines.get

    def tearDown(self):
        engines.get = self.orig_get
        os.environ.clear()
        os.environ.update(self.old)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_fix(self, mode="", dry=False, repo=None, numbers=(7,), **env):
        open(self.log, "w").close()
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.engine = FakeEngine(mode)
        engines.get = lambda name: self.engine
        report = fix.run(repo or self.repo, list(numbers), dry).report.read_text(encoding="utf-8")
        with open(self.log) as f:
            calls = [json.loads(l) for l in f if l.strip()]
        for k, v in saved.items():  # вернуть как было, а не удалить: HEAD_SHA задан ещё в setUp
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return calls, report

    def replies(self, calls):
        return {c["v"]["t"]: c["v"]["b"] for c in calls if c["q"].startswith("mutation") and "b" in c["v"]}

    def resolved(self, calls):
        return [c["v"]["t"] for c in calls if c["q"].startswith("mutation") and "t" in c["v"] and "b" not in c["v"]]

    def remote_head(self):
        return git("rev-parse", f"refs/heads/{BRANCH}", cwd=self.remote)

    def wt(self):
        return fix.wt_root(self.repo) / "7"

    def test_fix_push_reply_resolve(self):
        calls, report = self.run_fix()
        prompt = self.engine.prompts[0]
        self.assertEqual(self.engine.policies[0].mode, Mode.FIX)
        self.assertEqual(self.engine.policies[0].workdir, str(self.wt()))  # правит worktree, а не клон человека
        self.assertIn('"T1"', prompt)
        self.assertNotIn('"T3"', prompt)  # последнее слово за агентом
        self.assertNotIn('"T4"', prompt)  # resolved
        head = self.remote_head()
        self.assertEqual(git("rev-parse", f"{head}^", cwd=self.remote), self.base)  # поверх, без переписывания
        self.assertIn("- a.txt:1 — исправил строку", git("log", "-1", "--format=%B", head, cwd=self.remote))
        rep = self.replies(calls)
        self.assertEqual(rep["T1"], f"**🛡️ Pullwarden · ✅ исправлено** в {head[:10]}\n\nисправил строку")
        self.assertEqual(rep["T2"], "**🛡️ Pullwarden · 🚫 не исправлено**\n\n**Причина:** имя по правилам")
        self.assertEqual(rep["T5"], "**🛡️ Pullwarden · ❓ нужен ответ автора**\n\nкакой вариант?")
        self.assertNotIn("CHUZHOY", rep)
        self.assertEqual(self.resolved(calls), ["T1"])  # outdated, на весь файл и LEFT не закрываются
        self.assertFalse(self.wt().exists())
        # в отчёте кликается PR, запушенный коммит, сам тред и коммит в тексте ответа
        self.assertIn("## [o/r#7](https://github.com/o/r/pull/7): ", report)
        self.assertIn(f"Запушен коммит [`{head[:10]}`](https://github.com/o/r/commit/{head}) в `{BRANCH}`.", report)
        self.assertIn("| [`a.txt:1`](https://github.com/o/r/pull/7#discussion_T1) |", report)
        self.assertIn(f"в [`{head[:10]}`](https://github.com/o/r/commit/{head[:10]})", report)
        self.assertEqual(git("status", "--porcelain", cwd=self.clone), "")  # клон человека не тронут

    def test_dry_changes_nothing(self):
        calls, report = self.run_fix(dry=True)
        self.assertEqual(self.remote_head(), self.base)
        self.assertFalse([c for c in calls if c["q"].startswith("mutation")])
        self.assertIn("(запись выключена)", report)

    def test_push_rejected_keeps_commit_and_next_run_skips(self):
        calls, report = self.run_fix(MOVE_REMOTE="1")
        self.assertEqual(self.remote_head(), git("rev-parse", "HEAD", cwd=self.author))  # коммит автора цел
        self.assertFalse([c for c in calls if c["q"].startswith("mutation")])
        self.assertIn("Пуш отклонён", report)
        kept = git("rev-parse", "HEAD", cwd=str(self.wt()))
        calls, report = self.run_fix()
        self.assertIn("остался worktree прошлого запуска", report)
        self.assertEqual(git("rev-parse", "HEAD", cwd=str(self.wt())), kept)

    def test_fixed_without_change_becomes_question(self):
        calls, report = self.run_fix("nochange")
        rep = self.replies(calls)
        self.assertIn("файл не изменён", rep["T1"])
        self.assertEqual(rep["T7"], "**🛡️ Pullwarden · ✅ исправлено**\n\nуже исправлено")
        self.assertEqual(self.resolved(calls), [])

    def test_edit_outside_thread_lines_is_not_closed(self):
        calls, report = self.run_fix("farline", THREADS="T1,T2")
        self.assertIn("правка не в строках треда", report)  # fixed не подтверждён — тред не закрыт
        self.assertEqual(self.resolved(calls), [])
        self.assertEqual(self.remote_head(), self.base)  # и без подтверждённого fixed правка не коммитится

    def test_edit_on_lines_named_in_comment_is_fixed(self):
        # тред стоит на строке 1, а замечание просит чинить строки 19–20: правка там — исправление
        calls, report = self.run_fix("farline", THREADS="T12")
        self.assertNotEqual(self.remote_head(), self.base, report)
        self.assertEqual(self.resolved(calls), ["T12"])

    def test_edit_in_file_named_by_comment_and_answer_is_fixed(self):
        calls, report = self.run_fix("othernamed", THREADS="T13")
        head = self.remote_head()
        self.assertNotEqual(head, self.base, report)
        self.assertEqual(git("show", "--name-only", "--format=", head, cwd=self.remote), "other.txt")
        self.assertEqual(self.resolved(calls), ["T13"])

    def test_other_file_named_only_by_answer_is_not_a_fix(self):
        # замечание про a.txt, агент правит other.txt и называет его: не исправление, правка вне тредов
        calls, report = self.run_fix("othernamed", THREADS="T14")
        self.assertEqual(self.remote_head(), self.base)
        self.assertIn("файл не изменён (`a.txt:1`)", report)
        self.assertEqual(self.resolved(calls), [])

    def test_outside_files_suppression_and_option_names_block(self):
        anyfile = Repo(name="o/r", path=self.clone, checks=[{"glob": "*", "cmd": self.repo.checks[0]["cmd"]}])
        for mode, msg in (("outside", "вне исправленных тредов: other.txt"), ("suppress", "подавление проверок"),
                          ("dashfile", "вне исправленных тредов: --version")):
            open(self.check_log, "w").close()
            calls, report = self.run_fix(mode, repo=anyfile)
            if mode != "suppress":  # с посторонними файлами ни одна проверка не запускается вовсе
                self.assertEqual(open(self.check_log).read(), "", mode)
            self.assertEqual(self.remote_head(), self.base, mode)
            self.assertIn(msg, report, mode)
            self.assertEqual(self.replies(calls), {}, mode)  # при проблемах не публикуется ничего

    def test_checks_new_breakage_blocks_old_one_does_not(self):
        calls, report = self.run_fix("php_bad")
        self.assertEqual(self.remote_head(), self.base)
        self.assertIn("правка сломала проверку", report)
        # та же проверка с порогом 1 падает и на старой версии: проблема была до правки — пушим
        strict = Repo(name="o/r", path=self.clone, checks=[{"glob": "*.php", "cmd": self.repo.checks[0]["cmd"][:3] + ["1"]}])
        calls, report = self.run_fix("php_ok", repo=strict)
        self.assertIn("Запушен коммит", report)
        blob = subprocess.run(["git", "show", f"{self.remote_head()}:x.php"], cwd=self.remote, capture_output=True, env=GIT_ENV).stdout
        self.assertEqual(blob, b"<?php\r\n$a = 'BAD';\r\n$c = 1;\r\n")  # CRLF не испорчен проверкой

    def test_pr_checks_block_new_breakage_only(self):
        # проверка всего PR (например, тесты): x.php с двумя BAD — красная; до правки был один BAD
        whole = Repo(name="o/r", path=self.clone, pr_checks=[{"cmd": self.repo.checks[0]["cmd"][:2] + ["x.php", "2"]}])
        calls, report = self.run_fix("php_bad", repo=whole)
        self.assertEqual(self.remote_head(), self.base)
        self.assertIn("правка сломала проверку", report)
        self.assertEqual(self.replies(calls), {})
        # порог 1 — падает и до правки: поломка не её, пушим
        red = Repo(name="o/r", path=self.clone, pr_checks=[{"cmd": self.repo.checks[0]["cmd"][:2] + ["x.php", "1"]}])
        calls, report = self.run_fix("php_ok", repo=red)
        self.assertIn("Запушен коммит", report)
        blob = subprocess.run(["git", "show", f"{self.remote_head()}:x.php"], cwd=self.remote, capture_output=True, env=GIT_ENV).stdout
        self.assertIn(b"$c = 1;", blob)  # правка возвращена в файл после прогона на версии head

    def test_count_mode_catches_new_errors_in_already_broken_file(self):
        # например phpcs: в файле уже есть ошибка; правка добавляет ещё одну — без count это прошло бы
        counter = os.path.join(self.tmp, "count.py")
        Path(counter).write_text("import sys\nfor i, l in enumerate(open(sys.argv[1], 'rb').read().split(b'\\n')):\n"
                                 "    print(f'{sys.argv[1]}:{i}: error BAD') if b'BAD' in l else None\nsys.exit(1)\n")
        chk = {"glob": "*.php", "cmd": [sys.executable, counter, "{file}"], "count": r": error "}
        calls, report = self.run_fix("php_bad", repo=Repo(name="o/r", path=self.clone, checks=[chk]))
        self.assertEqual(self.remote_head(), self.base)
        self.assertIn("ошибок было 1, стало 2", report)
        calls, report = self.run_fix("php_ok", repo=Repo(name="o/r", path=self.clone, checks=[chk]))
        self.assertIn("Запушен коммит", report)  # старая ошибка не мешает правке без новых

    def test_comment_off_means_no_push(self):
        calls, report = self.run_fix(repo=Repo(name="o/r", path=self.clone, comment=False))
        self.assertEqual(self.remote_head(), self.base)
        self.assertFalse([c for c in calls if c["q"].startswith("mutation")])

    def test_checks_baseline_uses_bytes(self):
        # смешанные концы строк — новая поломка
        calls, report = self.run_fix("php_lf")
        self.assertIn("правка сломала проверку", report)
        # CRLF в файле был и до правки: проверка «CRLF — ошибка» падала и тогда. Прочитай старую версию текстом —
        # она стала бы LF, «до» прошло бы, и правка ложно считалась бы поломкой
        crlf = Repo(name="o/r", path=self.clone, checks=[{"glob": "*.php", "cmd": self.repo.checks[0]["cmd"][:3] + ["crlf"]}])
        calls, report = self.run_fix("php_ok", repo=crlf, HEAD_SHA=self.base)
        self.assertIn("Запушен коммит", report)

    def test_missing_check_tool_is_failure_not_published(self):
        broken = Repo(name="o/r", path=self.clone, checks=[{"glob": "*.php", "cmd": ["/nonexistent/tool", "{file}"]}])
        calls, report = self.run_fix("php_ok", repo=broken)
        self.assertEqual(self.remote_head(), self.base)
        self.assertIn("не найден", report)
        self.assertNotIn("/nonexistent", json.dumps(self.replies(calls), ensure_ascii=False))

    def test_swapped_dot_git_and_hook_do_not_redirect(self):
        main_head = git("rev-parse", "HEAD", cwd=self.clone)
        calls, report = self.run_fix("gitswap")
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.clone), main_head)
        self.assertEqual(git("rev-parse", f"{self.remote_head()}^", cwd=self.remote), self.base)

    def test_symlink_outside_skips(self):
        os.symlink("../../secret", os.path.join(self.clone, "lnk"))
        git("add", "lnk", cwd=self.clone)
        git("commit", "-qm", "l", "--no-verify", cwd=self.clone)
        git("push", "-q", self.remote, f"HEAD:refs/heads/{BRANCH}", cwd=self.clone)
        calls, report = self.run_fix(HEAD_SHA=git("rev-parse", "HEAD", cwd=self.clone))
        self.assertIn("симлинки за пределы worktree", report)
        self.assertEqual(self.engine.prompts, [])

    def test_head_moved_and_merged_during_run(self):
        calls, report = self.run_fix(HEAD_SHA="0" * 40)
        self.assertIn("ветку обновили", report)
        calls, report = self.run_fix(STALE="1")
        self.assertEqual(self.remote_head(), self.base)
        self.assertIn("PR закрыт за время работы", report)

    def test_branch_updated_during_run_edits_move_onto_new_head(self):
        new = git("rev-parse", "HEAD", cwd=self.author)  # автор добавил b.txt, правки агента — в a.txt
        calls, report = self.run_fix(MOVE_REMOTE="1", NEW_SHA=new, THREADS="T1,T2")
        self.assertIn("правки перенесены", report)
        self.assertEqual(git("rev-parse", f"{self.remote_head()}^", cwd=self.remote), new)
        self.assertEqual(git("show", f"{self.remote_head()}:a.txt", cwd=self.remote).splitlines()[0], "fixed")
        self.assertEqual(git("show", f"{self.remote_head()}:b.txt", cwd=self.remote), "author")
        self.assertEqual(self.resolved(calls), ["T1"])
        self.assertIn("T2", self.replies(calls))

    def test_branch_updated_in_same_file_nothing_is_published(self):
        Path(self.author, "a.txt").write_text("автор переписал\n")
        git("commit", "-qam", "same file", cwd=self.author)
        new = git("rev-parse", "HEAD", cwd=self.author)
        calls, report = self.run_fix(MOVE_REMOTE="1", NEW_SHA=new, THREADS="T1,T2")
        self.assertIn("правки на новую версию не переносятся", report)
        self.assertEqual(self.remote_head(), new)
        self.assertFalse([c for c in calls if c["q"].startswith("mutation")])

    def test_branch_updated_answer_about_changed_file_is_held(self):
        Path(self.author, "a.txt").write_text("автор переписал\n")
        git("commit", "-qam", "same file", cwd=self.author)
        calls, report = self.run_fix("nochange", MOVE_REMOTE="1", NEW_SHA=git("rev-parse", "HEAD", cwd=self.author), THREADS="T2,T6")
        self.assertEqual(list(self.replies(calls)), ["T6"])  # T2 — про a.txt, он уже другой
        self.assertIn("файл изменился за время работы", report)

    def test_file_thread_is_checked_by_lines_from_its_text(self):
        calls, report = self.run_fix(THREADS="F1,F20,F0")
        rep = self.replies(calls)
        self.assertIn("✅ исправлено** в ", rep["F1"])
        self.assertIn("правка не в строках треда", rep["F20"])  # правка в строке 1
        self.assertIn("✅ исправлено** в ", rep["F0"])  # места нет: отвечаем, но не закрываем
        self.assertEqual(self.resolved(calls), ["F1"])

    def test_regular_comments_are_answered_and_hidden(self):
        calls, report = self.run_fix("outside", WITH_NOTES="1", THREADS="T1")
        self.assertIn("Запушен коммит", report)  # other.txt назван в ответе на N1
        posts = [c["v"]["b"] for c in calls if c["q"] == "note"]
        self.assertEqual(len(posts), 2)
        self.assertTrue(posts[0].startswith("**🛡️ Pullwarden · ✅ исправлено** в ") and "issuecomment-N1" in posts[0])
        self.assertTrue(posts[1].startswith("**🛡️ Pullwarden · ❓ нужен ответ автора**") and "issuecomment-N2" in posts[1])
        self.assertEqual([c["v"]["c"] for c in calls if "c" in c["v"]], ["N1"])
        prompt = self.engine.prompts[0]
        for other in ("N3", "N4", "N5", "N6", "N7"):  # отвечено, скрыто, чужое, общий комментарий, свой ответ
            self.assertNotIn(f'"{other}"', prompt)

    def test_regular_comment_fixed_without_named_file_is_a_question(self):
        calls, report = self.run_fix(WITH_NOTES="1", THREADS="T1")
        posts = [c["v"]["b"] for c in calls if c["q"] == "note"]
        self.assertIn("изменённых под него файлов не назвал", posts[0])
        self.assertEqual([c for c in calls if "c" in c["v"]], [])

    def test_empty_block_one_failed_reply_duplicates_cyrillic(self):
        calls, report = self.run_fix("swallow")
        self.assertEqual(self.replies(calls)["T6"], "**🛡️ Pullwarden · 🚫 не исправлено**\n\n**Причина:** не нужно")
        calls, report = self.run_fix(FAIL_REPLY="T2", HEAD_SHA=self.remote_head())  # первый запуск уже запушил
        self.assertIn("ошибка публикации", report)
        self.assertIn("T5", self.replies(calls))
        calls, report = self.run_fix("cyr", THREADS="T11", numbers=(7, 7), HEAD_SHA=self.remote_head())
        self.assertEqual(report.count("## [o/r#7](https://github.com/o/r/pull/7)"), 1)
        self.assertNotIn("вне исправленных тредов", report)


if __name__ == "__main__":
    unittest.main()

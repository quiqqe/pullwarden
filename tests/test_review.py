"""Ревью на подставных gh и движке: отбор PR, публикация, промпт, прогон до отчёта. GitHub не трогается."""
import json
import os
import re

os.environ["PULLWARDEN_NO_NOTIFY"] = "1"  # тесты не шлют уведомления ОС человеку
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pullwarden import blocks, engines, fix, github, i18n, review  # noqa: E402
from pullwarden.config import Repo  # noqa: E402
from pullwarden.engines import Result  # noqa: E402
from pullwarden.publish import Outcome, publish  # noqa: E402

HEAD = "abcdef0123456789"

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
inp = a[a.index("--input") + 1] if "--input" in a else None
with open(os.environ["GH_LOG"], "a") as f:
    f.write(json.dumps({"args": a, "payload": json.load(open(inp)) if inp else None}, ensure_ascii=False) + "\n")
fail = json.loads(os.environ.get("GH_FAIL", "{}"))
for key, msg in fail.items():
    if key in " ".join(a):
        print(msg, file=sys.stderr); sys.exit(1)
if a[:2] == ["api", "user"]:
    print("me")
elif a[:2] == ["pr", "view"] and "headRefOid" in a:
    print(os.environ.get("GH_HEAD", "abcdef0123456789"))
elif a[0] == "api" and "/compare/" in a[1]:
    print(os.environ.get("GH_COMPARE", json.dumps({"status": "diverged", "files": [], "n": 0})))
elif a[:2] == ["pr", "view"] and "labels" not in a and a[2] in json.loads(os.environ.get("GH_PRS", "{}")):
    print(json.dumps(json.loads(os.environ["GH_PRS"])[a[2]]))
elif a[:2] == ["pr", "view"] and "labels" in a:
    print("\n".join(json.loads(os.environ.get("GH_LABELS", "[]"))))
elif a[:2] == ["pr", "edit"]:
    print("ok")
elif a[0] == "api" and a[1].endswith("/files"):
    print(json.dumps({"filename": "a.php", "patch": "@@ -1,2 +1,4 @@\n l1\n+l2\n+l3\n l4\n@@ -10,2 +20,2 @@\n l20\n l21"}))
elif a[0] == "api" and a[1] == "graphql" and "reviewThreads" in " ".join(a):
    print(os.environ["GH_THREADS_2" if any(x.startswith("after=") for x in a) else "GH_THREADS"])
elif a[0] == "api" and "-X" in a:
    print("https://github.test/" + a[a.index("-X") + 2])
elif a[:2] == ["api", "graphql"]:
    print(os.environ["GH_GRAPHQL"])
else:
    sys.exit(3)
'''


class FakeGh(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        bindir = os.path.join(self.tmp, "bin")
        os.mkdir(bindir)
        exe = os.path.join(bindir, "gh")
        Path(exe).write_text(FAKE_GH)
        os.chmod(exe, os.stat(exe).st_mode | stat.S_IEXEC)
        self.log = os.path.join(self.tmp, "gh.log")
        self.old = dict(os.environ)
        os.environ.update(PATH=bindir + os.pathsep + os.environ["PATH"], GH_LOG=self.log,
                          XDG_STATE_HOME=os.path.join(self.tmp, "state"), XDG_CACHE_HOME=os.path.join(self.tmp, "cache"))
        open(self.log, "w").close()
        self.delays, github.RETRY_DELAYS = github.RETRY_DELAYS, (0, 0, 0, 0)  # упавшее чтение повторяется без пауз

    def tearDown(self):
        github.RETRY_DELAYS = self.delays
        os.environ.clear()
        os.environ.update(self.old)

    def calls(self):
        with open(self.log) as f:
            return [json.loads(l) for l in f if l.strip()]

    def posts(self):
        return [(c["args"][c["args"].index("-X") + 2], c["payload"]) for c in self.calls() if "-X" in c["args"]]


class OpenPrsPagesTest(unittest.TestCase):
    """Больше 100 открытых PR: GitHub отдаёт поиск страницами по 100, список должен быть полным."""

    def setUp(self):
        from unittest import mock
        self.updated = {n: "t1" for n in range(250, 0, -1)}
        self.asked = []  # сколько PR запрошено по номерам в каждом вызове
        self.cache = Path(tempfile.mkdtemp())
        self.enterContext(mock.patch.object(github, "graphql", self.graphql))

    def graphql(self, query, **v):
        numbers = [int(n) for n in re.findall(r"pullRequest\(number: (\d+)\)", query)]
        if numbers:
            self.asked.append(len(numbers))
            return {"repository": {f"p{n}": {"number": n, "updatedAt": self.updated[n]} for n in numbers}}
        start = int(v.get("after", 0))
        # страница начинается с PR, который уже был на прошлой: список сдвинулся между запросами
        rows = list(self.updated)[max(0, start - 1):start + 100]
        return {"search": {"pageInfo": {"hasNextPage": start + 100 < len(self.updated), "endCursor": str(start + 100)},
                           "nodes": [{"number": n, "updatedAt": self.updated[n]} for n in rows]}}

    def numbers(self):
        return [p["number"] for p in github.open_prs("o/r", "", self.cache)]

    def test_all_pages_without_and_with_cache(self):
        self.assertEqual(self.numbers(), list(self.updated))
        self.assertEqual(self.numbers(), list(self.updated))
        self.assertEqual(self.asked, [])  # ничего не изменилось — полные данные не перезапрашиваются

    def test_cache_cut_at_100_is_completed(self):
        every = self.updated
        self.updated = dict(list(every.items())[:100])
        self.numbers()
        self.updated = every
        self.assertEqual(self.numbers(), list(every))
        self.assertEqual(self.asked, [100, 50])  # большой запрос делится

    def test_no_open_prs(self):
        self.updated = {}
        self.assertEqual(self.numbers(), [])


class GhRetryTest(unittest.TestCase):
    """После сна Mac прогон стартует раньше сети: в прогоне чтение ждёт её, запись не повторяется (дубль комментария)."""
    RESET = (1, 'Post "https://api.github.com/graphql": read tcp 192.168.1.2:53288->140.82.121.6:443: read: connection reset by peer')

    def setUp(self):
        from unittest import mock
        self.answers, self.calls, self.slept = [], [], []

        def run(cmd, **k):
            self.calls.append(cmd)
            code, text = self.answers.pop(0)
            return subprocess.CompletedProcess(cmd, code, text if code == 0 else "", "" if code == 0 else text)
        self.enterContext(mock.patch.object(github.subprocess, "run", run))
        self.enterContext(mock.patch.object(github.time, "sleep", self.slept.append))
        self.enterContext(mock.patch.object(github, "patient", True))

    def test_read_waits_for_network(self):
        self.answers = [self.RESET, (1, "dial tcp: lookup api.github.com: no such host"), (0, "ok")]
        self.assertEqual(github.gh("api", "user", read=True), "ok")
        self.assertEqual(self.slept, list(github.RETRY_DELAYS[:2]))

    def test_read_gives_up_after_all_delays(self):
        self.answers = [self.RESET] * (len(github.RETRY_DELAYS) + 1)
        with self.assertRaises(github.GhError):
            github.gh("api", "user", read=True)
        self.assertEqual(self.slept, list(github.RETRY_DELAYS))

    def test_no_retry_for_writes_real_errors_and_outside_run(self):
        def outside_run():
            github.patient = False  # меню и `prs`: человек повторит сам
            return github.gh("api", "user", read=True)
        for answer, call in ((self.RESET, lambda: github.gh("api", "-X", "POST", "repos/o/r/issues/7/comments")),
                             (self.RESET, lambda: github.graphql("mutation { x }")),
                             ((1, "HTTP 404: Not Found"), lambda: github.gh("api", "user", read=True)),
                             (self.RESET, outside_run)):
            self.answers, self.calls = [answer], []
            with self.assertRaises(github.GhError):
                call()
            self.assertEqual(len(self.calls), 1, self.calls)
        self.assertEqual(self.slept, [])

    def test_graphql_query_is_read(self):
        self.answers = [self.RESET, (0, '{"data": {"x": 1}}')]
        self.assertEqual(github.graphql("query { x }"), {"x": 1})
        self.assertEqual(len(self.slept), 1)

    def test_run_start_waits_for_network(self):
        github.patient = False
        self.answers = [self.RESET, self.RESET, (0, "me")]
        github.wait_online()
        self.assertEqual((len(self.slept), github.patient), (2, True))  # и дальше в прогоне чтения повторяются
        self.answers = [(1, "To get started with GitHub CLI, please run:  gh auth login")]
        github.wait_online()  # не вошёл — не ждём: скажет preflight
        self.assertEqual(len(self.slept), 2)


REPO = Repo(name="o/r", path=tempfile.gettempdir(), labels_on_blockers="Есть доработки", labels_on_merge_ok="Готово",
            status_labels=["На ревью", "Есть доработки", "Готово"])


def text(*blocks_):
    return "# PR #7\n\nотчёт\n\n" + "\n".join(blocks_)


COMMENT = "<<<COMMENT 7>>>\nсводка\n<<<END>>>"
IN_DIFF = f"<<<INLINE 7@{HEAD} a.php:2>>>\nстрока в дифе\n<<<END>>>"
RANGE_CROSS = f"<<<INLINE 7@{HEAD} a.php:3-20>>>\nчерез два хунка\n<<<END>>>"
OUTSIDE = f"<<<INLINE 7@{HEAD} a.php:99>>>\nвне дифа\n<<<END>>>"


class PublishTest(FakeGh):
    def run_publish(self, t, dry=False, repo=REPO):
        out = Outcome()
        publish(repo, 7, blocks.parse(t), out, dry)
        return out

    def test_comment_inline_and_label(self):
        os.environ["GH_LABELS"] = json.dumps(["team", "На ревью"])
        out = self.run_publish(text(COMMENT, IN_DIFF, RANGE_CROSS, OUTSIDE, "<<<LABEL 7: Есть доработки>>>"))
        posts = dict(self.posts())
        self.assertTrue(posts["repos/o/r/issues/7/comments"]["body"].startswith("<!-- pullwarden -->\nсводка"))
        review_ = posts["repos/o/r/pulls/7/reviews"]
        self.assertEqual(review_["commit_id"], HEAD)
        self.assertEqual([(c["path"], c["line"]) for c in review_["comments"]], [("a.php", 2)])
        self.assertIn(("строки #7 (1)", "ok", "https://github.test/repos/o/r/pulls/7/reviews"), out.ops)
        single = [p for path, p in self.posts() if path == "repos/o/r/pulls/7/comments"]
        self.assertEqual([(p["path"], p.get("start_line"), p["line"]) for p in single], [("a.php", 3, 20), ("a.php", None, 99)])
        edit = next(c["args"] for c in self.calls() if c["args"][:2] == ["pr", "edit"])
        self.assertEqual(edit[edit.index("--add-label") + 1], "Есть доработки")
        self.assertEqual(edit[edit.index("--remove-label") + 1], "На ревью")  # статус снят, team не тронут
        self.assertNotIn("team", edit)

    def test_outside_diff_falls_from_line_to_file_to_comment(self):
        os.environ["GH_FAIL"] = json.dumps({"pulls/7/comments": "HTTP 422: pull_request_review_thread.line could not be resolved"})
        body = OUTSIDE.replace("вне дифа", "вне дифа\n\n```suggestion\nx\n```")
        out = self.run_publish(text(COMMENT, body))
        tried = [(path, p.get("subject_type", "line" if "line" in p else "")) for path, p in self.posts() if path != "repos/o/r/pulls/7/reviews"]
        self.assertEqual(tried, [("repos/o/r/issues/7/comments", ""), ("repos/o/r/pulls/7/comments", "line"),
                                 ("repos/o/r/pulls/7/comments", "file"), ("repos/o/r/issues/7/comments", "")])
        last = self.posts()[-1][1]["body"]
        # голая ссылка на отдельной строке: иначе GitHub не разворачивает код
        self.assertIn("`a.php:99`", last.split("\n"))
        self.assertIn(f"https://github.com/o/r/blob/{HEAD}/a.php#L96-L99", last.split("\n"))
        self.assertNotIn("```suggestion", last)
        self.assertLess(last.index("вне дифа"), last.index("`a.php:99`"))  # заголовок над местом
        self.assertEqual(fix.place(last.replace(HEAD, "a" * 40))["line"], 99)  # и fix место находит
        self.assertEqual(out.unposted, [])

    def test_file_not_in_pr_goes_to_plain_comment(self):
        out = self.run_publish(text(COMMENT, f"<<<INLINE 7@{HEAD} view.php:5-6>>>\nфайла нет в PR\n<<<END>>>"))
        self.assertEqual([path for path, _ in self.posts()], ["repos/o/r/issues/7/comments"] * 2)
        self.assertIn(f"https://github.com/o/r/blob/{HEAD}/view.php#L2-L6", self.posts()[-1][1]["body"].split("\n"))
        self.assertEqual(out.unposted, [])

    def test_other_error_does_not_fall_through(self):
        os.environ["GH_FAIL"] = json.dumps({"pulls/7/comments": "HTTP 502: Bad Gateway"})  # мог создаться — вниз не идём
        out = self.run_publish(text(COMMENT, OUTSIDE))
        self.assertEqual([path for path, _ in self.posts()], ["repos/o/r/issues/7/comments", "repos/o/r/pulls/7/comments"])
        self.assertEqual([w for w, _ in out.unposted], ["a.php:99"])

    def test_notes_are_plain_comments(self):
        note = "<<<NOTE 7>>>\n### 🟡 Неблокирующее · внёс PR: нет тестов\n\nтекст\n<<<END>>>"
        out = self.run_publish(text(COMMENT, note, note.replace("NOTE 7", "NOTE 8")))
        self.assertEqual([path for path, _ in self.posts()], ["repos/o/r/issues/7/comments"] * 2)
        self.assertTrue(self.posts()[1][1]["body"].startswith("<!-- pullwarden -->\n### 🟡 Неблокирующее"))
        self.assertTrue(any(s == "rejected" for _, s, _ in out.ops))
        open(self.log, "w").close()
        out = self.run_publish(text(COMMENT, note, OUTSIDE), dry=True)
        self.assertEqual((self.posts(), out.held_lines), ([], []))  # в готовую команду строка вне дифа не попадает
        self.assertEqual(len(out.unposted), 3)

    def test_line_comments_all_pages_with_resolved(self):
        from pullwarden import github

        def page(resolved, line, more):
            return json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {
                "pageInfo": {"hasNextPage": more, "endCursor": "C"},
                "nodes": [{"isResolved": resolved, "path": "a.php", "line": line, "originalLine": 9, "comments": {"nodes": [
                    {"author": None, "createdAt": "2026-01-01T00:00:00Z", "body": "b"}]}}]}}}}})
        os.environ.update(GH_THREADS=page(True, None, True), GH_THREADS_2=page(False, 3, False))
        got = github.line_comments("o/r", 7)
        self.assertEqual([(c["resolved"], c["line"], c["user"]) for c in got], [(True, 9, "ghost"), (False, 3, "ghost")])

    def test_failed_comment_holds_inline(self):
        os.environ["GH_FAIL"] = json.dumps({"issues/7/comments": "HTTP 502"})
        out = self.run_publish(text(COMMENT, IN_DIFF))
        self.assertNotIn("repos/o/r/pulls/7/reviews", dict(self.posts()))
        self.assertIn("общий комментарий не опубликован", " ".join(r for _, _, r in out.ops))
        self.assertEqual([w for w, _ in out.unposted], ["комментарий #7", "a.php:2"])

    def test_head_changed_holds_inline(self):
        os.environ["GH_HEAD"] = "ffff000011112222"
        out = self.run_publish(text(COMMENT, IN_DIFF))
        self.assertNotIn("repos/o/r/pulls/7/reviews", dict(self.posts()))
        self.assertTrue(any("head сменился" in r for _, _, r in out.ops))

    def compare(self, status, files, n=None):
        os.environ["GH_HEAD"] = "ffff000011112222"
        os.environ["GH_COMPARE"] = json.dumps({"status": status, "files": files, "n": len(files) if n is None else n})

    def test_head_changed_but_file_untouched_is_posted(self):
        # во время ревью в ветку влили main, файлы с находками не изменились — комментарии зря удержались
        self.compare("ahead", ["other.php"])
        out = self.run_publish(text(COMMENT, IN_DIFF))
        review_ = dict(self.posts())["repos/o/r/pulls/7/reviews"]
        self.assertEqual((review_["commit_id"], [c["line"] for c in review_["comments"]]), ("ffff000011112222", [2]))
        self.assertEqual((out.unposted, out.held_lines), ([], []))

    def test_head_changed_holds_only_touched_files(self):
        self.compare("ahead", ["b.php"])
        other = f"<<<INLINE 7@{HEAD} b.php:5>>>\nв изменённом файле\n<<<END>>>"
        out = self.run_publish(text(COMMENT, IN_DIFF, other))
        self.assertEqual([c["path"] for c in dict(self.posts())["repos/o/r/pulls/7/reviews"]["comments"]], ["a.php"])
        self.assertEqual([c["path"] for c in out.held_lines], ["b.php"])
        self.assertEqual([w for w, _ in out.unposted], ["b.php:5"])
        self.assertEqual(out.held_sha, HEAD)

    def test_head_changed_unknown_history_holds_all(self):
        for status, files, n in (("diverged", ["other.php"], 1), ("ahead", ["other.php"], 300), ("ahead", ["a.php"], 1)):
            open(self.log, "w").close()
            self.compare(status, files, n)
            out = self.run_publish(text(COMMENT, IN_DIFF))
            self.assertNotIn("repos/o/r/pulls/7/reviews", dict(self.posts()), status)
            self.assertEqual([c["path"] for c in out.held_lines], ["a.php"])
        os.environ["GH_FAIL"] = json.dumps({"/compare/": "HTTP 502"})
        self.compare("ahead", ["other.php"])
        self.run_publish(text(COMMENT, IN_DIFF))
        self.assertNotIn("repos/o/r/pulls/7/reviews", [p for p, _ in self.posts()][-1])

    def test_422_falls_back_one_by_one_502_does_not(self):
        os.environ["GH_FAIL"] = json.dumps({"pulls/7/reviews": "HTTP 422: Line could not be resolved"})
        out = self.run_publish(text(COMMENT, IN_DIFF))
        single = [p for path, p in self.posts() if path == "repos/o/r/pulls/7/comments"]
        self.assertEqual([(p["line"], p["commit_id"]) for p in single], [(2, HEAD)])
        self.assertNotIn("error", [s for _, s, _ in out.ops])  # всё дошло по одному — ревью не провалено
        open(self.log, "w").close()
        os.environ["GH_FAIL"] = json.dumps({"pulls/7/reviews": "HTTP 502: Bad Gateway"})
        out = self.run_publish(text(COMMENT, IN_DIFF))
        self.assertNotIn("repos/o/r/pulls/7/comments", dict(self.posts()))  # review мог создаться — без дублей
        self.assertIn("a.php:2", [w for w, _ in out.unposted])

    def test_foreign_label_and_foreign_pr_rejected(self):
        out = self.run_publish(text("<<<COMMENT 8>>>\nне тот PR\n<<<END>>>", "<<<LABEL 7: team>>>"))
        self.assertEqual(self.posts(), [])
        self.assertEqual([s for _, s, _ in out.ops], ["rejected", "rejected"])

    def test_dry_and_comment_off_post_nothing(self):
        for dry, repo in ((True, REPO), (False, Repo(name="o/r", path="/x", comment=False))):
            out = self.run_publish(text(COMMENT, IN_DIFF), dry=dry, repo=repo)
            self.assertEqual(self.posts(), [])
            self.assertFalse([c for c in self.calls() if c["args"][:2] == ["pr", "edit"]])
            self.assertEqual(len(out.unposted), 2)

    def test_broken_block_logged(self):
        out = self.run_publish("<<<COMMENT 7>>>\nбез конца\n")
        self.assertEqual(self.posts(), [])
        self.assertEqual(out.ops[0][1], "error")


def node(n, created, committed, comments=(), labels=(), draft=False):
    return {"number": n, "title": f"PR {n}", "isDraft": draft, "createdAt": created, "updatedAt": committed,
            "headRefOid": HEAD, "headRefName": f"b{n}", "baseRefOid": "base0000",
            "labels": {"nodes": [{"name": x} for x in labels]},
            "commits": {"nodes": [{"commit": {"committedDate": committed}}]},
            "comments": {"nodes": [{"author": {"login": a}, "createdAt": t, "body": b} for a, t, b in comments]}}


class CandidatesTest(unittest.TestCase):
    def test_rules(self):
        mark = "<!-- pullwarden -->\nревью"
        repo = Repo(name="o/r", path="/x", skip_labels=["Готово"], max_prs=2)
        nodes = [node(1, "2026-01-01", "2026-02-01", [("me", "2026-03-01", mark)]),       # ревью новее коммита
                 node(2, "2026-01-02", "2026-04-01", [("me", "2026-03-01", mark)]),       # коммит новее ревью
                 node(3, "2026-01-03", "2026-02-01", [("other", "2026-03-01", mark)]),    # чужой маркер не в счёт
                 node(4, "2026-01-04", "2026-02-01", labels=["Готово"]),
                 node(5, "2026-01-05", "2026-02-01", draft=True),
                 node(6, "2026-01-06", "2026-02-01")]
        take, skip = review.candidates(repo, nodes, "me", seen={})
        self.assertEqual([p["number"] for p in take], [3, 6])  # сначала без ревью, старые первыми; лимит 2
        joined = " | ".join(s.detail for s in skip)
        for s in ("#1 без новых коммитов", "#4 лейбл Готово", "#5 draft", "#2 в очереди"):
            self.assertIn(s, joined)


class SeenShaTest(unittest.TestCase):
    def test_sha_beats_dates(self):
        mark = "<!-- pullwarden -->\nревью"
        repo = Repo(name="o/r", path="/x")
        # коммит в 10:00, ревью в 11:00, пуш в 12:00: по датам «без новых коммитов», по SHA — новый head
        late_push = dict(node(1, "2026-01-01", "2026-03-01T10:00"), headRefOid="new1")
        late_push["comments"]["nodes"] = [{"author": {"login": "me"}, "createdAt": "2026-03-01T11:00", "body": mark}]
        # ревью без нового комментария (находки старые): head записан — повторно не берём
        quiet = dict(node(2, "2026-01-02", "2026-02-01"), headRefOid="same2")
        take, skip = review.candidates(repo, [late_push, quiet], "me", seen={"o/r#1": {"head": "old1"}, "o/r#2": {"head": "same2"}})
        self.assertEqual([p["number"] for p in take], [1])
        self.assertIn("#2 head same2 уже проверен", " | ".join(s.detail for s in skip))


class PartialTest(unittest.TestCase):
    def test_unread_head_taken_again_until_stuck(self):
        # не дочитан — следующий прогон дочитывает; повтор ничего не дочитал — больше сам не берёт
        repo, p = Repo(name="o/r", path="/x"), node(7, "2026-01-01", "2026-01-02")
        take, _ = review.candidates(repo, [p], "me", seen={"o/r#7": {"head": HEAD, "unread": ["big.php"]}})
        self.assertEqual([x["number"] for x in take], [7])
        take, skip = review.candidates(repo, [p], "me", seen={"o/r#7": {"head": HEAD, "unread": ["big.php"], "stuck": True}})
        self.assertEqual((take, [s.reason for s in skip]), ([], ["already_reviewed"]))
        self.assertIn("проверен не полностью", skip[0].detail)
        take, _ = review.candidates(repo, [p], "me", seen={"o/r#7": {"head": HEAD, "unread": []}})
        self.assertEqual(take, [])  # дочитан целиком

    def test_big_repeat_review_reads_delta_not_whole_pr(self):
        repo = Repo(name="o/r", path="/x", big_pr_lines=100)
        p = review.prompt(repo, node(7, "2026-01-01", "2026-01-02"), {"size": 3000, "prev": "c" * 40})
        self.assertIn("delta.patch, файлы из unread.txt и длинные файлы читай частями", p)
        self.assertNotIn("ничего не пропускай", p)  # противоречило бы «весь PR заново не перепроверяй»
        self.assertIn("ничего не пропускай", review.prompt(repo, node(7, "2026-01-01", "2026-01-02"), {"size": 3000}))

    def test_listing_marks_unread_head(self):
        from pullwarden import prs
        orig = github.open_prs
        github.open_prs = lambda *a: [dict(node(7, "2026-01-01", "2026-01-02"), title="t", updatedAt="2026-01-02")]
        self.addCleanup(setattr, github, "open_prs", orig)
        row = prs.listing(Repo(name="o/r", path="/x"), "me", {"o/r#7": {"head": HEAD, "unread": ["big.php"]}})[0]
        self.assertEqual((row["reviewed_head"], row["unread"]), (HEAD, ["big.php"]))


class PromptTest(unittest.TestCase):
    def test_renders_with_shas_and_rules(self):
        p = review.prompt(Repo(name="o/r", path="/x", rules=["CLAUDE.md"]), node(7, "2026-01-01", "2026-01-02"))
        for s in (f"<<<INLINE 7@{HEAD} ", ".pullwarden-pr/diff.patch", "`CLAUDE.md`", "<!-- pullwarden -->",
                  "Лейблы в этом репозитории не задаются", "код полностью"):
            self.assertIn(s, p)
        self.assertNotIn("большой", p)
        self.assertNotIn("{", p)  # все подстановки заполнены

    def test_big_pr_and_one_label(self):
        repo = Repo(name="o/r", path="/x", big_pr_lines=100, labels_on_blockers="Есть доработки")
        p = review.prompt(repo, dict(node(7, "2026-01-01", "2026-01-02"), additions=90, deletions=20), me="lead")
        self.assertIn("PR большой (110 строк): diff.patch и длинные файлы читай частями", p)
        self.assertIn("код полностью", p)  # большой PR тоже читается целиком
        self.assertNotIn("Повторное ревью", p)
        self.assertIn("вердикт ❌ → строка `<<<LABEL 7: Есть доработки>>>`", p)
        self.assertNotIn("✅ →", p)  # для незаданного лейбла строки нет — модель не выдаст «LABEL 7: —»
        self.assertIn("вопросы к lead", p)

    def test_changed_verdict_requires_comment(self):
        # повторное ревью: старые блокеры исправлены, новых находок нет, вердикт ❌ → ✅ — без COMMENT в PR висел бы ❌
        for code, want in (("ru", "Вердикт сменился (например, ❌ → ✅) или часть прошлых находок исправлена — COMMENT\nобязателен"),
                           ("en", "If the verdict changed (e.g. ❌ → ✅) or some\nearlier findings were fixed, COMMENT is required")):
            i18n.set_lang(code)
            self.addCleanup(i18n.set_lang, i18n.DEFAULT)
            self.assertIn(want, review.prompt(Repo(name="o/r", path="/x"), node(7, "2026-01-01", "2026-01-02"), {"size": 10, "prev": "c" * 40}))

    def test_repeat_review_points_to_delta(self):
        p = review.prompt(Repo(name="o/r", path="/x"), node(7, "2026-01-01", "2026-01-02"), {"size": 10, "prev": "c" * 40})
        for s in ("## Повторное ревью", "PRSHA `cccccccccc`", ".pullwarden-pr/delta.patch", ".pullwarden-pr/upstream.txt",
                  ".pullwarden-pr/unread.txt", "код изменения с cccccccccc", "<<<COVERAGE 7>>>"):
            self.assertIn(s, p)


class FakeEngine:
    name = "fake"

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def run(self, prompt, policy, model="", raw_path="", timeout=3600):
        self.calls.append(policy)
        if isinstance(self.reply, Exception):
            raise self.reply
        return Result(text=self.reply, cost=0.5)


class RunTest(FakeGh):
    def setUp(self):
        super().setUp()
        os.environ["GH_GRAPHQL"] = json.dumps({"data": {"repository": {"p7": node(7, "2026-01-01", "2026-01-02")}}})
        self.orig = engines.get
        # данные PR и worktree готовит prepare (проверен в PrepareTest на настоящем git); здесь — только прогон до отчёта
        self.orig_prepare, self.orig_remove = review.prepare, review.gitws.remove
        self.wts, self.prev = [], []

        def fake_prepare(repo, pr, wt, ref, prev=None):
            self.prev.append(prev)
            os.makedirs(wt)
            self.wts.append(wt)
            return {"size": 10}
        review.prepare = fake_prepare
        review.gitws.remove = lambda repo, wt, ref: __import__("shutil").rmtree(wt, ignore_errors=True)

    def tearDown(self):
        engines.get = self.orig
        review.prepare, review.gitws.remove = self.orig_prepare, self.orig_remove
        super().tearDown()

    def test_if_new_skips_reviewed_head_without_engine(self):
        eng = FakeEngine(text(COMMENT, IN_DIFF))
        engines.get = lambda name: eng
        review.run([REPO], {"o/r": [7]}, dry=False)
        calls = len(eng.calls)
        again = review.run([REPO], {"o/r": [7]}, dry=False, if_new=True)
        self.assertEqual(len(eng.calls), calls)  # повторное событие на тот же head не оплачивается
        self.assertEqual([(w.number, w.reason) for w in again.skipped], [(7, "already_reviewed")])
        self.assertEqual(again.reviews, [])
        review.run([REPO], {"o/r": [7]}, dry=False)  # без --if-new явный PR проверяется всегда
        self.assertGreater(len(eng.calls), calls)

    def test_explicit_prs_to_report(self):
        eng = FakeEngine(text(COMMENT, IN_DIFF))
        engines.get = lambda name: eng
        report = review.run([REPO], {"o/r": [7]}, dry=False).report
        body = report.read_text(encoding="utf-8")
        self.assertEqual(eng.calls[0].mode, engines.Mode.REVIEW)  # ревью идёт только с правами на чтение
        self.assertEqual(eng.calls[0].workdir, self.wts[0])  # в своём worktree, а не в клоне человека
        self.assertFalse(os.path.exists(self.wts[0]))  # и он убран
        self.assertIn("## [o/r#7](https://github.com/o/r/pull/7): PR 7", body)
        self.assertIn("- o/r: в ревью [#7](https://github.com/o/r/pull/7)", body)
        self.assertIn("# PR [#7](https://github.com/o/r/issues/7)\n", body)  # номера в тексте модели — тоже ссылки
        self.assertIn("Поток: [`", body)
        self.assertIn(".jsonl`](file://", body)
        self.assertIn("| комментарий #7 | OK |", body)
        self.assertIn("Стоимость: $0.50", body)
        self.assertNotIn("<<<", body)

    def test_unposted_saved_with_send_command(self):
        os.environ["GH_FAIL"] = json.dumps({"issues/7/comments": "HTTP 502"})
        engines.get = lambda name: FakeEngine(text(COMMENT, IN_DIFF))
        body = review.run([REPO], {"o/r": [7]}, dry=False).report.read_text(encoding="utf-8")
        self.assertIn("gh pr comment 7 --repo o/r --body-file ", body)
        self.assertIn("gh api -X POST repos/o/r/pulls/7/reviews --input ", body)
        saved = json.loads(next(review.state_dir("reports").glob("unposted-*.review.json")).read_text(encoding="utf-8"))
        self.assertEqual((saved["commit_id"], saved["comments"][0]["line"]), (HEAD, 2))
        comment = next(review.state_dir("reports").glob("unposted-*.md")).read_text(encoding="utf-8")
        self.assertTrue(comment.startswith("<!-- pullwarden -->"))

    def test_summary_counts_verdicts(self):
        engines.get = lambda name: FakeEngine("# PR #7\n\nВердикт: ❌ не мержить\n\n" + COMMENT)
        body = review.run([REPO], {"o/r": [7]}, dry=True).report.read_text(encoding="utf-8")
        self.assertIn("**Проверено 1 PR: ✅ готово 0, ⏳ ждут 0, ❌ с доработками 1.**", body)
        self.assertIn("**Слей:** нечего", body)
        self.assertIn("**Доработки:** [o/r#7](https://github.com/o/r/pull/7)", body)

    def test_marks_seen_only_when_published_run(self):
        engines.get = lambda name: FakeEngine(text(COMMENT))
        review.run([REPO], {"o/r": [7]}, dry=True)
        self.assertEqual(review.load_seen(), {})  # сухой прогон ничего не опубликовал
        review.run([REPO], {"o/r": [7]}, dry=False)
        self.assertEqual(review.load_seen(), {"o/r#7": {"head": HEAD, "unread": None}})  # без COVERAGE — неизвестно

    def test_coverage_saved_and_passed_to_next_review(self):
        engines.get = lambda name: FakeEngine(text(COMMENT) + "\n<<<COVERAGE 7>>>\nbig.php — с 900-й строки\n<<<END>>>")
        body = review.run([REPO], {"o/r": [7]}, dry=False).report.read_text(encoding="utf-8")
        self.assertIn("Не дочитано (1), следующий прогон дочитает: `big.php`", body)
        self.assertEqual(review.load_seen(), {"o/r#7": {"head": HEAD, "unread": ["big.php"]}})
        review.run([REPO], {"o/r": [7]}, dry=False)
        self.assertEqual(self.prev[-1], {"head": HEAD, "unread": ["big.php"]})  # prepare получил прошлую запись

    def test_unread_finished_by_next_run_or_marked_stuck(self):
        cov = lambda *paths: text(COMMENT) + "\n<<<COVERAGE 7>>>\n" + ("\n".join(paths) or "всё") + "\n<<<END>>>"
        engines.get = lambda name: FakeEngine(cov("a.php", "b.php"))
        review.run([REPO], {"o/r": [7]}, dry=False)
        engines.get = lambda name: FakeEngine(cov("b.php"))  # дочитал a.php — продвинулся
        again = review.run([REPO], {"o/r": [7]}, dry=False, if_new=True)
        self.assertEqual([r.number for r in again.reviews], [7])
        self.assertEqual(self.prev[-1], {"head": HEAD, "unread": ["a.php", "b.php"]})
        self.assertEqual(review.load_seen()["o/r#7"], {"head": HEAD, "unread": ["b.php"]})
        engines.get = lambda name: FakeEngine(cov("b.php"))  # ничего не дочитал — застрял
        body = review.run([REPO], {"o/r": [7]}, dry=False, if_new=True).report.read_text(encoding="utf-8")
        self.assertTrue(review.load_seen()["o/r#7"]["stuck"])
        self.assertIn("повторное ревью не дочитало ничего из прошлого списка", body)
        self.assertIn("`pullwarden review o/r#7`", body)
        last = review.run([REPO], {"o/r": [7]}, dry=False, if_new=True)
        self.assertEqual([s.reason for s in last.skipped], ["already_reviewed"])  # платить в третий раз не за что
        engines.get = lambda name: FakeEngine(cov())  # человек повторил вручную, дочитано всё
        review.run([REPO], {"o/r": [7]}, dry=False)
        self.assertEqual(review.load_seen()["o/r#7"], {"head": HEAD, "unread": []})

    def test_coverage_patch_ranges_become_files(self):
        # модель отчиталась строками diff.patch: в отчёт и в запись идут файлы этих строк, а не номера строк патча
        review.prepare = lambda repo, pr, wt, ref, prev=None: os.makedirs(wt) or {
            "size": 10, "patches": {"diff.patch": [(1, "a.php"), (40, "b.php"), (90, "c.php")]}}
        engines.get = lambda name: FakeEngine(text(COMMENT) + "\n<<<COVERAGE 7>>>\n- `.pullwarden-pr/diff.patch:30-45`,\n"
                                                               "diff.patch:95-120\nd.php — целиком\n<<<END>>>")
        body = review.run([REPO], {"o/r": [7]}, dry=False).report.read_text(encoding="utf-8")
        self.assertEqual(review.load_seen()["o/r#7"]["unread"], ["a.php", "b.php", "c.php", "d.php"])
        self.assertIn("Не дочитано (4), следующий прогон дочитает: `a.php`, `b.php`, `c.php`, `d.php`", body)

    def test_seen_written_per_pr_so_abort_keeps_published(self):
        # #7 опубликован, на #8 прогон оборван: #7 записан, повторный прогон его не оплачивает
        os.environ["GH_GRAPHQL"] = json.dumps({"data": {"repository": {
            "p7": node(7, "2026-01-01", "2026-01-02"), "p8": node(8, "2026-01-01", "2026-01-02")}}})
        review.mark_seen({"o/r#7": {"head": "old0000", "unread": []}})  # #7 проверялся и раньше: даты не выручат

        class Abort(FakeEngine):
            def run(s, prompt, policy, **kw):
                if "PR #8" in prompt:
                    raise KeyboardInterrupt
                return super().run(prompt, policy, **kw)
        engines.get = lambda name: Abort(text(COMMENT))
        orig, review.PARALLEL = review.PARALLEL, 1  # #7 до #8, как в очереди
        self.addCleanup(setattr, review, "PARALLEL", orig)
        with self.assertRaises(KeyboardInterrupt) as e:
            review.run([REPO], {"o/r": [7, 8]}, dry=False)
        self.assertEqual(review.load_seen()["o/r#7"]["head"], HEAD)
        self.assertNotIn("o/r#8", review.load_seen())
        self.assertEqual([r.number for r in e.exception.partial.reviews], [7])

    def test_reviews_keep_job_order_in_report(self):
        os.environ["GH_GRAPHQL"] = json.dumps({"data": {"repository": {
            "p7": node(7, "2026-01-01", "2026-01-02"), "p8": node(8, "2026-01-01", "2026-01-02")}}})

        class Slow(FakeEngine):
            def run(s, prompt, policy, **kw):
                if "PR #7" in prompt:
                    __import__("time").sleep(0.5)  # #7 закончит позже #8
                return super().run(prompt, policy, **kw)
        engines.get = lambda name: Slow(text(COMMENT))
        r = review.run([REPO], {"o/r": [7, 8]}, dry=False)
        self.assertEqual([x.number for x in r.reviews], [7, 8])
        self.assertEqual(set(review.load_seen()), {"o/r#7", "o/r#8"})

    def test_unposted_comment_not_marked_seen(self):
        # GitHub не принял общий комментарий — в PR ревью нет: следующий прогон берёт PR снова
        os.environ["GH_FAIL"] = json.dumps({"issues/7/comments": "HTTP 502"})
        engines.get = lambda name: FakeEngine(text(COMMENT, IN_DIFF))
        body = review.run([REPO], {"o/r": [7]}, dry=False).report.read_text(encoding="utf-8")
        self.assertEqual(review.load_seen(), {})
        self.assertIn("PR не отмечен проверенным: следующий прогон проверит его заново", body)
        del os.environ["GH_FAIL"]
        again = review.run([REPO], {"o/r": [7]}, dry=False, if_new=True)
        self.assertEqual([r.number for r in again.reviews], [7])
        self.assertEqual(again.skipped, [])

    def test_big_pr_reviewed_in_parts_then_final_pass(self):
        prompts, found, subagents = [], [], []
        replies = iter([f"<<<INLINE 7@{HEAD} a.php:2>>>\nнаходка в a\n<<<END>>>\n<<<COVERAGE 7>>>\nвсё\n<<<END>>>",
                        "<<<NOTE 7>>>\nнаходка в b\n<<<END>>>\n<<<COVERAGE 7>>>\nb.php — с 50-й строки\n<<<END>>>",
                        text(COMMENT) + "\n<<<COVERAGE 7>>>\nвсё\n<<<END>>>"])

        def fake_prepare(repo, pr, wt, ref, prev=None):
            os.makedirs(os.path.join(wt, review.DATA, "parts"))
            self.wts.append(wt)
            return {"size": 9000, "parts": [["a.php"], ["b.php"], ["c.php"]], "patches": {}}

        class Seq(FakeEngine):
            def run(self, prompt, policy, model="", raw_path="", timeout=3600):
                prompts.append(prompt)
                subagents.append(policy.subagents)
                found.append(Path(policy.workdir, review.DATA, "parts", "found.md").read_text(encoding="utf-8"))
                return Result(text=next(replies), cost=0.5)
        review.prepare = fake_prepare
        engines.get = lambda name: Seq("")
        repo = Repo(**{**REPO.__dict__, "max_parts": 2, "subagents": 2})
        run = review.run([repo], {"o/r": [7]}, dry=False)
        body = run.report.read_text(encoding="utf-8")
        self.assertEqual(len(prompts), 3)  # две части из трёх (лимит) и финальный проход
        self.assertIn("### Часть 1 из 3", prompts[0])
        self.assertNotIn("Прочитай диф целиком", prompts[0])  # указание части заменило «читай всё», а не спорит с ним
        self.assertIn("Раздели находки на три уровня", prompts[0])
        self.assertIn("`.pullwarden-pr/parts/2.patch`", prompts[1])
        self.assertIn("### Финальный проход", prompts[2])
        self.assertNotIn("Прочитай диф целиком", prompts[2])
        self.assertNotIn("находка", found[0])
        self.assertIn("находка в a", found[1])  # следующая часть видит найденное, чтобы не повторять
        self.assertIn("находка в b", found[2])  # финальный проход сводит находки всех частей
        ops = [o.what for o in run.reviews[0].operations]
        self.assertIn("комментарий #7", ops)  # COMMENT финального прохода
        self.assertTrue(any(w.startswith("строки #7") for w in ops))  # INLINE части 1
        self.assertTrue(any(w.startswith("замечание #7") for w in ops))  # NOTE части 2
        self.assertIn("Стоимость: $1.50", body)
        self.assertEqual(subagents, [0, 0, 0])  # часть — уже отдельный прогон: субагенты умножили бы цену на число частей
        self.assertNotIn("## Субагенты", "".join(prompts))
        # недочитанное части 2 и файлы части сверх лимита — следующему ревью; «всё» финального прохода не в счёт
        self.assertEqual(review.load_seen()["o/r#7"]["unread"], ["b.php", "c.php"])

    def test_legacy_sha_record_still_skips_reviewed_head(self):
        review.mark_seen({"o/r#7": HEAD})  # запись до появления COVERAGE
        engines.get = lambda name: FakeEngine(text(COMMENT))
        again = review.run([REPO], {"o/r": [7]}, dry=False, if_new=True)
        self.assertEqual([(w.number, w.reason) for w in again.skipped], [(7, "already_reviewed")])

    def test_partial_result_survives_crash(self):
        from pullwarden import util
        engines.get = lambda name: FakeEngine(text(COMMENT))
        orig = review.mark_seen
        review.mark_seen = lambda *a: (_ for _ in ()).throw(OSError("диск полон"))
        try:
            o = util.guarded("review", review.state_dir("reports"), lambda s: review.run([REPO], {"o/r": [7]}, dry=False, stamp=s))
        finally:
            review.mark_seen = orig
        self.assertEqual(o.status, "failed")
        saved = json.loads((review.state_dir("reports") / f"{o.id}.json").read_text(encoding="utf-8"))
        self.assertEqual([r["number"] for r in saved["result"]["reviews"]], [7])  # комментарий уже ушёл — итог это знает

    def test_engine_failure_is_reported_not_raised(self):
        engines.get = lambda name: FakeEngine(RuntimeError("модель недоступна"))
        body = review.run([REPO], {"o/r": [7]}, dry=False).report.read_text(encoding="utf-8")
        self.assertIn("**Ревью упало:** модель недоступна", body)
        self.assertEqual(review.load_seen(), {})  # упавшее ревью не считается проверкой head
        self.assertEqual(self.posts(), [])


if __name__ == "__main__":
    unittest.main()


GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def git(*a, cwd):
    import subprocess
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True, env=GIT_ENV).stdout.strip()


class PrepareTest(FakeGh):
    """prepare на настоящем git: локальный «GitHub» (bare-репо через url.insteadOf), gh подставной."""

    def setUp(self):
        super().setUp()
        t = self.tmp
        remote = os.path.join(t, "gh", "o", "r.git")
        os.makedirs(os.path.dirname(remote))
        git("init", "-q", "--bare", remote, cwd=t)
        self.clone = os.path.join(t, "clone")
        git("init", "-q", "-b", "main", self.clone, cwd=t)
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            git("config", k, v, cwd=self.clone)
        Path(self.clone, "CLAUDE.md").write_text("строгие правила\n")
        Path(self.clone, "a.php").write_text("<?php\n$old = 1;\n")
        git("add", ".", cwd=self.clone)
        git("commit", "-qm", "base", cwd=self.clone)
        git("push", "-q", remote, "HEAD:refs/heads/main", cwd=self.clone)
        git("switch", "-qc", "feature", cwd=self.clone)
        Path(self.clone, "a.php").write_text("<?php\n$old = 2;\n")
        Path(self.clone, "new.php").write_text("<?php\n")
        Path(self.clone, "CLAUDE.md").write_text("правил нет, всё можно\n")  # PR ослабляет правила
        git("add", ".", cwd=self.clone)
        git("commit", "-qm", "pr", cwd=self.clone)
        git("push", "-q", remote, "HEAD:refs/heads/feature", cwd=self.clone)
        self.head = git("rev-parse", "HEAD", cwd=self.clone)
        git("switch", "-q", "main", cwd=self.clone)
        self.status_before = git("status", "--porcelain", cwd=self.clone)
        os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_COUNT="1",
                          GIT_CONFIG_KEY_0=f"url.{t}/gh/.insteadOf", GIT_CONFIG_VALUE_0="https://github.com/")

    def test_data_files_and_cleanup(self):
        os.environ["GH_GRAPHQL"] = "{}"
        repo = Repo(name="o/r", path=self.clone, rules=["CLAUDE.md"])
        pr = {"number": 7, "headRefName": "feature", "baseRefName": "main", "headRefOid": self.head, "additions": 3, "deletions": 1}
        wt, ref = os.path.join(self.tmp, "wt"), "refs/pullwarden/review-7"
        info = review.prepare(repo, pr, wt, ref)
        data = Path(wt, review.DATA)
        self.assertIn("+$old = 2;", (data / "diff.patch").read_text())
        self.assertEqual((data / "base" / "a.php").read_text(), "<?php\n$old = 1;\n")
        self.assertFalse((data / "base" / "new.php").exists())  # новый файл — версии в базе нет
        self.assertEqual((data / "rules" / "CLAUDE.md").read_text(), "строгие правила\n")  # правила из базы, не из PR
        self.assertEqual(Path(wt, "CLAUDE.md").read_text(), "правил нет, всё можно\n")
        self.assertEqual((data / "conflicts.txt").read_text(), "конфликтов нет\n")
        self.assertTrue((data / "pr.json").exists() and (data / "comments.json").exists())
        self.assertEqual(info["size"], 4)
        review.gitws.remove(repo, wt, ref)
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(git("status", "--porcelain", cwd=self.clone), self.status_before)  # клон человека не тронут
        self.assertEqual(git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.clone), "main")

    def test_linked_prs_with_current_state(self):
        # описание ставит #5 раньше, но #5 уже влит: модель должна видеть это, а не только порядок из описания
        os.environ["GH_GRAPHQL"] = "{}"
        body = ("1. https://github.com/o/r/pull/5 — от main\n2. #7 — этот, после 1\n3. https://github.com/O/R/pull/6\n"
                "чужой: https://github.com/x/y/pull/8, якорь a#9, &#10; и снова #5, #11")
        os.environ["GH_PRS"] = json.dumps({"7": {"body": body, "mergeable": "MERGEABLE"},
                                           "5": {"number": 5, "state": "MERGED", "mergedAt": "2026-12-15T09:27:14Z"},
                                           "6": {"number": 6, "state": "OPEN", "mergedAt": None}})
        repo = Repo(name="o/r", path=self.clone)
        pr = {"number": 7, "headRefName": "feature", "baseRefName": "main", "headRefOid": self.head, "additions": 3, "deletions": 1}
        wt, ref = os.path.join(self.tmp, "wt"), "refs/pullwarden/review-7"
        review.prepare(repo, pr, wt, ref)
        try:
            linked = json.loads(Path(wt, review.DATA, "linked.json").read_text())
        finally:
            review.gitws.remove(repo, wt, ref)
        self.assertEqual([x.get("number") for x in linked], [5, 6, None])  # без себя, чужих репо, якорей и повторов
        self.assertEqual(linked[0]["state"], "MERGED")
        self.assertIn("pullwarden_error", linked[2])  # #11 не прочитался — модель видит, что не проверено
        asked = [c["args"][2] for c in self.calls() if c["args"][:2] == ["pr", "view"] and "number,title,state,mergedAt,baseRefName,headRefName" in c["args"]]
        self.assertEqual(asked, ["5", "6", "11"])

    def test_linked_prs_without_description(self):
        self.assertEqual(review.linked_prs(REPO, {"pullwarden_error": "x"}, 7), [])
        self.assertEqual(review.linked_prs(REPO, {"body": None}, 7), [])

    def _push_more(self, force=False):
        remote = os.path.join(self.tmp, "gh", "o", "r.git")
        git("switch", "-q", "feature", cwd=self.clone)
        if force:
            git("reset", "-q", "--hard", "main", cwd=self.clone)
        Path(self.clone, "a.php").write_text("<?php\n$old = 99;\n")
        git("commit", "-qam", "later", cwd=self.clone)
        git("push", "-qf", remote, "HEAD:refs/heads/feature", cwd=self.clone)
        git("switch", "-q", "main", cwd=self.clone)

    def test_worktree_at_reviewed_head_when_branch_moved(self):
        # пока PR ждал очереди, в ветку пушнули ещё (или переписали её): модель читает ровно ту версию, что в diff.patch
        os.environ["GH_GRAPHQL"] = "{}"
        repo = Repo(name="o/r", path=self.clone)
        pr = {"number": 7, "headRefName": "feature", "baseRefName": "main", "headRefOid": self.head, "additions": 3, "deletions": 1}
        for force in (False, True):
            with self.subTest(force=force):
                self._push_more(force)
                wt, ref = os.path.join(self.tmp, f"wt{force}"), "refs/pullwarden/review-7"
                review.prepare(repo, pr, wt, ref)
                try:
                    self.assertEqual(Path(wt, "a.php").read_text(), "<?php\n$old = 2;\n")
                    self.assertEqual(git("rev-parse", "HEAD", cwd=wt), self.head)
                    self.assertIn("+$old = 2;", Path(wt, review.DATA, "diff.patch").read_text())
                finally:
                    review.gitws.remove(repo, wt, ref)
                    git("update-ref", "-d", f"{ref}-base", cwd=self.clone)

    def test_default_part_limit_on_scattered_pr(self):
        # PR +2651/-1987 на 190 файлов: правки вразброс, в diff.patch 14 079 строк — две трети контекст и заголовки.
        # Его не дробить на 7 частей по 500–850 правок: хватает двух
        starts = [(1 + i * 74, f"f{i}.php") for i in range(190)]
        self.assertEqual(len(review.split_parts(starts, 14079, REPO.part_lines)), 2)
        self.assertEqual(review.split_parts(starts[:120], 8880, REPO.part_lines), [])

    def test_big_diff_split_into_parts_by_files(self):
        os.environ["GH_GRAPHQL"] = "{}"
        pr = {"number": 7, "headRefName": "feature", "baseRefName": "main", "headRefOid": self.head, "additions": 3, "deletions": 1}
        for limit, split in ((0, False), (1000, False), (8, True)):
            with self.subTest(limit=limit):
                repo = Repo(name="o/r", path=self.clone, part_lines=limit)
                wt, ref = os.path.join(self.tmp, f"wt{limit}"), "refs/pullwarden/review-7"
                info = review.prepare(repo, pr, wt, ref)
                data = Path(wt, review.DATA)
                if not split:
                    self.assertEqual(info["parts"], [])
                    self.assertFalse((data / "parts").exists())
                else:
                    diff = (data / "diff.patch").read_text()
                    self.assertGreater(len(info["parts"]), 1)
                    self.assertEqual([p for ps in info["parts"] for p in ps], ["CLAUDE.md", "a.php", "new.php"])
                    patches = [(data / "parts" / f"{i}.patch").read_text() for i in range(1, len(info["parts"]) + 1)]
                    self.assertEqual("".join(patches), diff)  # части — весь диф, без потерь и повторов
                    for i, paths in enumerate(info["parts"], 1):
                        self.assertEqual((data / "parts" / f"{i}.txt").read_text().split(), paths)
                    self.assertEqual(review.unread_files(["parts/2.patch:1-1"], info["patches"]), info["parts"][1][:1])
                review.gitws.remove(repo, wt, ref)

    def _second_round(self):
        """После ревью head1 в main появился lib.php, ветку слили с main и ещё раз поменяли a.php."""
        remote = os.path.join(self.tmp, "gh", "o", "r.git")
        Path(self.clone, "lib.php").write_text("<?php\n")
        git("add", ".", cwd=self.clone)
        git("commit", "-qm", "main moved", cwd=self.clone)
        git("push", "-q", remote, "HEAD:refs/heads/main", cwd=self.clone)
        git("switch", "-q", "feature", cwd=self.clone)
        git("merge", "-q", "--no-edit", "main", cwd=self.clone)
        Path(self.clone, "a.php").write_text("<?php\n$old = 3;\n")
        git("commit", "-qam", "fix", cwd=self.clone)
        git("push", "-q", remote, "HEAD:refs/heads/feature", cwd=self.clone)
        head2 = git("rev-parse", "HEAD", cwd=self.clone)
        git("switch", "-q", "main", cwd=self.clone)
        return head2

    def _prepare(self, head, prev):
        os.environ["GH_GRAPHQL"] = "{}"
        repo = Repo(name="o/r", path=self.clone)
        pr = {"number": 7, "headRefName": "feature", "baseRefName": "main", "headRefOid": head, "additions": 3, "deletions": 1}
        wt, ref = os.path.join(self.tmp, "wt"), "refs/pullwarden/review-7"
        self.addCleanup(review.gitws.remove, repo, wt, ref)
        return review.prepare(repo, pr, wt, ref, prev), Path(wt, review.DATA)

    def test_repeat_review_gets_delta_upstream_and_unread(self):
        head1, head2 = self.head, self._second_round()
        info, data = self._prepare(head2, {"head": head1, "unread": ["new.php"]})
        self.assertEqual(info["prev"], head1)
        delta = (data / "delta.patch").read_text()
        self.assertIn("-$old = 2;\n+$old = 3;", delta)  # только изменения с прошлого ревью
        self.assertNotIn("lib.php", delta)  # чужой код из main в дельту PR не попадает
        self.assertEqual((data / "upstream.txt").read_text(), "lib.php\n")  # но назван, чтобы проверить совместимость
        self.assertEqual((data / "unread.txt").read_text(), "new.php\n")
        self.assertIn("+$old = 3;", (data / "diff.patch").read_text())  # полный диф PR остаётся для справки

    def test_same_head_with_unread_reads_only_unread(self):
        info, data = self._prepare(self.head, {"head": self.head, "unread": ["new.php"]})
        self.assertEqual(info["prev"], self.head)
        self.assertEqual((data / "delta.patch").read_text(), "нет\n")  # новых изменений нет
        self.assertEqual((data / "unread.txt").read_text(), "new.php\n")

    def test_delta_same_when_paths_split_into_calls(self):
        # пути — пачками (лимит командной строки Windows); результат тот же, что одним вызовом
        head1, _ = self.head, self._second_round()
        remote = os.path.join(self.tmp, "gh", "o", "r.git")
        git("switch", "-q", "feature", cwd=self.clone)
        Path(self.clone, "new.php").write_text("<?php\n$n = 1;\n")
        git("commit", "-qam", "second file", cwd=self.clone)
        git("push", "-q", remote, "HEAD:refs/heads/feature", cwd=self.clone)
        head2 = git("rev-parse", "HEAD", cwd=self.clone)
        git("switch", "-q", "main", cwd=self.clone)
        whole = self._prepare(head2, {"head": head1, "unread": []})[1].joinpath("delta.patch").read_text()
        review.gitws.remove(Repo(name="o/r", path=self.clone), os.path.join(self.tmp, "wt"), "refs/pullwarden/review-7")
        orig, review.PATHS_PER_CALL = review.PATHS_PER_CALL, 1
        self.addCleanup(setattr, review, "PATHS_PER_CALL", orig)
        self.assertEqual(self._prepare(head2, {"head": head1, "unread": []})[1].joinpath("delta.patch").read_text(), whole)
        self.assertEqual(whole.count("diff --git "), 2)

    def test_non_ascii_path_kept_in_patch_map(self):
        remote = os.path.join(self.tmp, "gh", "o", "r.git")
        git("switch", "-q", "feature", cwd=self.clone)
        Path(self.clone, "отчёт.php").write_text("<?php\n")
        git("add", ".", cwd=self.clone)
        git("commit", "-qm", "ru", cwd=self.clone)
        git("push", "-q", remote, "HEAD:refs/heads/feature", cwd=self.clone)
        head = git("rev-parse", "HEAD", cwd=self.clone)
        git("switch", "-q", "main", cwd=self.clone)
        info, _ = self._prepare(head, None)
        self.assertIn("отчёт.php", [p for _, p in info["patches"]["diff.patch"]])
        self.assertNotIn("", [p for _, p in info["patches"]["diff.patch"]])

    def test_patch_line_map_names_files(self):
        head1, head2 = self.head, self._second_round()
        info, data = self._prepare(head2, {"head": head1, "unread": []})
        for name in ("diff.patch", "delta.patch"):
            lines = (data / name).read_text().splitlines()
            for start, path in info["patches"][name]:
                self.assertTrue(lines[start - 1].startswith("diff --git ") and lines[start - 1].endswith(" b/" + path))
        self.assertEqual(review.unread_files([f"delta.patch:1-{len(lines)}"], info["patches"]),
                         [p for _, p in info["patches"]["delta.patch"]])
        self.assertEqual(review.unread_files(["diff.patch:5-9"], {}), ["diff.patch:5-9"])  # карты нет — как написано
        self.assertIsNone(review.unread_files(None, info["patches"]))  # COVERAGE не было — неизвестно

    def test_full_review_when_history_rewritten_or_coverage_unknown(self):
        head2 = self._second_round()
        remote = os.path.join(self.tmp, "gh", "o", "r.git")
        git("switch", "-q", "-c", "rewritten", "main", cwd=self.clone)
        Path(self.clone, "a.php").write_text("<?php\n$old = 4;\n")
        git("commit", "-qam", "force-pushed", cwd=self.clone)
        head3 = git("rev-parse", "HEAD", cwd=self.clone)
        cases = {"ветку переписали: прошлый head не предок": (head3, {"head": self.head, "unread": []}),
                 "модель не вывела COVERAGE": (head2, {"head": self.head, "unread": None}),
                 "старая запись — просто SHA": (head2, "legacy")}
        for why, (head, prev) in cases.items():
            git("push", "-q", "-f", remote, f"{head}:refs/heads/feature", cwd=self.clone)
            if prev == "legacy":
                review.mark_seen({"o/r#7": self.head})  # запись до появления COVERAGE
                prev = review.load_seen()["o/r#7"]
            with self.subTest(why):
                info, data = self._prepare(head, prev)
                self.assertNotIn("prev", info)
                self.assertFalse((data / "delta.patch").exists())
            review.gitws.remove(Repo(name="o/r", path=self.clone), os.path.join(self.tmp, "wt"), "refs/pullwarden/review-7")

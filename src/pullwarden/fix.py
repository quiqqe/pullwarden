"""Решение комментариев ревью: на каждый PR свой worktree, движок правит файлы только там (Mode.FIX) и отдаёт решение
по каждому треду; проверки, коммит, пуш без force, ответы в треды и resolve делает pullwarden.

Каждая защита закрывает случай, найденный на ревью:
— worktree рядом с клоном, а не в нём: рабочую копию человека не трогаем; ветка — в свой ref, не в FETCH_HEAD;
— git только с явными --git-dir/--work-tree, хуки и fsmonitor выключены: подменённый .git или хук из ветки не сработает;
— симлинки ветки за пределы worktree — PR пропускается; head сверяется до модели; обновили ветку за прогон —
  правки переносятся на новую версию, если она не меняет те же файлы; иначе и при закрытом PR ничего не публикуется;
— «fixed» без правки в строках треда (или в строках и файлах, названных в замечании) превращается в вопрос;
  закрываются только сверенные треды;
— правка файла, не названного ни одним fixed-тредом и ответом на него, добавленное подавление линтера, провал проверок — ничего не коммитится и не публикуется;
— с посторонними файлами проверки не запускаются: имя файла от модели не станет опцией инструмента;
— отклонённый пуш оставляет worktree с коммитом, следующий запуск этот PR пропускает: работа не теряется.
"""
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

from . import blocks, engines, github, skills, util
from .gitws import DIFF, PrLock, checkout, git_quiet, remove, sh, symlinks_outside, wgit, wt_root
from .config import Repo
from .engines import Mode, Policy
from .review import state_dir
from . import i18n
from .i18n import _t
from .results import Fix, FixRun, Thread

PARALLEL = 3
SIGN = "**🛡️ Pullwarden ·"  # начало нашего ответа на любом языке
PREFIXES = (SIGN, "АВТО:", "AUTO:")  # последние два — ответы прежних версий
CO_AUTHOR = "Co-Authored-By: pullwarden <noreply@pullwarden.dev>"

# last: 50 — чтобы последний элемент был последним сообщением треда
THREADS = """query($owner: String!, $name: String!, $n: Int!) { repository(owner: $owner, name: $name) {
  pullRequest(number: $n) { number title state headRefName headRefOid isCrossRepository
    reviewThreads(first: 100) { nodes { id isResolved isOutdated path line startLine originalLine diffSide subjectType
      comments(last: 50) { nodes { author { login } body createdAt url } } } }
    comments(last: 100) { nodes { id url body isMinimized viewerDidAuthor } } } } }"""
STATE = "query($owner: String!, $name: String!, $n: Int!) { repository(owner: $owner, name: $name) { pullRequest(number: $n) { state headRefOid } } }"
REPLY = "mutation($t: ID!, $b: String!) { addPullRequestReviewThreadReply(input: {pullRequestReviewThreadId: $t, body: $b}) { comment { url } } }"
RESOLVE = "mutation($t: ID!) { resolveReviewThread(input: {threadId: $t}) { thread { isResolved } } }"
# у обычного комментария кнопки Resolve нет, есть «скрыть как решённое»
HIDE = "mutation($c: ID!) { minimizeComment(input: {subjectId: $c, classifier: RESOLVED}) { minimizedComment { isMinimized } } }"
# место, которое pullwarden пишет в своём комментарии вне строк дифа: `путь:54-58` и ссылка на эту версию файла
PLACE = re.compile(r"^`(?P<path>[^`\n]+):(?P<a>\d+)(?:-(?P<b>\d+))?`\s+https://github\.com/\S+/blob/(?P<sha>[0-9a-f]{40})/", re.M)


def place(body: str) -> dict:
    m = PLACE.search(body)
    return {"path": m["path"], "start_line": int(m["a"]), "line": int(m["b"] or m["a"]), "sha": m["sha"]} if m else {}


def open_notes(pr: dict, marker: str) -> list[dict]:
    """Замечания pullwarden обычными комментариями PR: не скрытые и без нашего ответа (в ответе — ссылка на замечание).
    Общий комментарий ревью и чужие комментарии — не замечания."""
    mine = [c for c in pr["comments"]["nodes"] if c["viewerDidAuthor"]]
    replies = "\n".join(c["body"] for c in mine if c["body"].startswith(PREFIXES))
    out = []
    for c in mine:
        if c["isMinimized"] or not c["body"].startswith(marker) or re.search(re.escape(c["url"]) + r"(?!\d)", replies):
            continue
        text = c["body"].removeprefix(marker).strip()
        where = place(text)
        if not where and not text.startswith(("### 🔴", "### 🟡", "### 🔵")):
            continue
        out.append({"id": c["id"], "path": None, "line": None, "start_line": None, "sha": None, **where, "outdated": False,
                    "side": "RIGHT", "note": c["url"], "url": c["url"], "comments": [{"author": "pullwarden", "body": text}]})
    return out


def open_threads(pr: dict, marker: str) -> list[dict]:
    """Треды, которые не resolved и где последнее слово не за агентом, и замечания обычными комментариями."""
    out = []
    for t in pr["reviewThreads"]["nodes"]:
        comments = t["comments"]["nodes"]
        if t["isResolved"] or not comments or comments[-1]["body"].startswith(PREFIXES):
            continue
        lines = {"line": t["line"] or t["originalLine"], "start_line": t["startLine"], "sha": None}
        if t.get("subjectType") == "FILE":  # GitHub даёт треду на файл строку 1; настоящее место — в нашем тексте
            lines = {"line": None, "start_line": None, "sha": None, **place(comments[0]["body"])}
        out.append({"id": t["id"], **lines, "path": t["path"], "outdated": t["isOutdated"], "side": t.get("diffSide") or "RIGHT",
                    "note": "", "url": comments[0].get("url", ""), "comments": [{"author": (c["author"] or {}).get("login", "?"), "body": c["body"]} for c in comments]})
    return out + open_notes(pr, marker)


def label(t: dict) -> str:
    if not t["path"]:
        return t["comments"][0]["body"].splitlines()[0].lstrip("# ")[:100].replace("|", "/").replace("`", "'")
    return f"{t['path']}:{t['line']}" if t["line"] else t["path"]


def named(touched: set[str], text: str) -> set[str]:
    """Изменённые файлы, имя которых стоит в тексте отдельным словом: a.py не находится в data.py и a.pyc."""
    return {f for f in touched if re.search(rf"(?<![\w.]){re.escape(os.path.basename(f))}(?!\w)", text)}


def thread_text(t: dict) -> str:
    return "\n".join(c["body"] for c in t["comments"])


def files_of(t: dict, text: str, touched: set[str]) -> set[str]:
    """Файлы, к которым относится решение: файл треда и изменённые файлы, названные в ответе агента."""
    return ({t["path"]} if t["path"] else set()) | named(touched, text)


def extra(repo: Repo) -> str:
    if not repo.fix_extra:
        return ""
    return _t("## Дополнительно от команды\n\n") + Path(repo.fix_extra).expanduser().read_text(encoding="utf-8").strip() + "\n"


def prompt(pr: dict, threads: list[dict], wt: str, repo: Repo) -> str:
    import json
    rules = ", ".join(f"`{r}`" for r in repo.rules) or _t("отдельных файлов правил нет")
    return i18n.prompt("fix").format(
        number=pr["number"], title=pr["title"], branch=pr["headRefName"], wt=wt, rules=rules,
        skills=skills.section(repo.fix_skills), extra=extra(repo), threads=json.dumps(threads, ensure_ascii=False, indent=1))


def changed_files(ctx) -> list[tuple[str, bool]]:
    """(путь, новый ли) по git status -z; удалённые не входят."""
    parts, out, i = wgit(ctx, "status", "--porcelain", "-z", "-uall", check=True).stdout.split("\0"), [], 0
    while i < len(parts) and parts[i]:
        xy, path = parts[i][:2], parts[i][3:]
        if "R" in xy or "C" in xy:
            i += 1  # у переименования следом идёт старый путь
        if "D" not in xy:
            out.append((path, xy == "??" or xy.strip() == "A"))
        i += 1
    return out


def hunks(ctx, path: str) -> list[set[int]]:
    out = []
    for m in re.finditer(r"^@@ -(\d+)(?:,(\d+))?", wgit(ctx, "diff", *DIFF, "-U0", "--", path).stdout, re.M):
        a, b = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
        out.append(set(range(a, a + max(b, 1))))
    return out


# строки, которые замечание называет в тексте: «строки 32–43», «line 61», `путь:54-58`, #L17-L20
LINES = re.compile(r"(?:строк\w*\s*|lines?\s*|\.\w+:|#L)(\d+)(?:\s*[-–—]\s*L?(\d+))?", re.I)
MAX_SPAN = 500  # длиннее — не место правки, а случайное число из текста


def window(t: dict) -> set[int]:
    """Строки треда ±3 и строки, названные в его тексте: ревьюер часто ставит тред на последствие, а чинить просит в другом месте."""
    spans = [(t["start_line"] or t["line"], t["line"])]
    for a, b in LINES.findall(thread_text(t)):
        a, b = int(a), int(b or a)
        if b - a < MAX_SPAN:
            spans.append((a, b))
    return {n for a, b in spans for n in range(a - 3, b + 4)}


def checkable(ctx, t: dict) -> bool:
    if t["outdated"] or t["line"] is None or t["side"] == "LEFT":
        return False
    # строки из нашего текста верны, пока файл с той версии не менялся
    return not t["sha"] or wgit(ctx, "diff", "--quiet", t["sha"], "HEAD", "--", t["path"]).returncode == 0


def follow(ctx, repo: Repo, branch: str, ref: str, head: str) -> tuple[str, set[str]] | None:
    """Ветку обновили за прогон: переносит правки на новую версию. None — нельзя: новая версия меняет те же файлы (git
    отказывается переключиться) или в ней симлинки наружу. Иначе (новый head, файлы, изменённые с прежнего)."""
    sh(*git_quiet("fetch", "-q", "--no-write-fetch-head", f"https://github.com/{repo.name}.git", f"+refs/heads/{branch}:{ref}"),
       cwd=repo.path, check=True)
    new = sh(*git_quiet("rev-parse", ref), cwd=repo.path, check=True).stdout.strip()
    if wgit(ctx, "checkout", "-q", "--detach", new).returncode != 0 or symlinks_outside(ctx):
        return None
    changed = wgit(ctx, "diff", "--name-only", "--no-renames", "-z", head, new, check=True).stdout
    return new, set(changed.split("\0")) - {""}


def run_checks(ctx, head: str, changed: list[tuple[str, bool]], checks: list[dict]) -> tuple[list[str], list[str]]:
    """(нарушения, сбои). Проверка из конфига: {glob, cmd, new_cmd?, count?}; {file} — абсолютный путь (имя от модели
    не станет опцией). Старая версия файла проверяется байтами на том же месте: исключения по путям и CRLF — те же.
    С count (регулярка строки-ошибки в выводе) нарушение — «ошибок стало больше», даже если они были и до правки,
    например phpcs; без count — «падала до правки, падает после» не нарушение. new_cmd — для новых файлов (строже)."""
    wt, violations, failures = ctx["wt"], [], []

    def run(cmd_tpl, f):
        cmd = [x.replace("{file}", os.path.join(wt, f)) for x in cmd_tpl]
        r = sh(*cmd, cwd=wt)
        return r, (r.stdout or "") + (r.stderr or "")

    for f, new in changed:
        for chk in checks:
            if not fnmatch(f, chk.get("glob", "*")):
                continue
            tpl = chk.get("new_cmd", chk["cmd"]) if new else chk["cmd"]
            name = f"{' '.join(tpl[:2])} {f}"
            pattern = chk.get("count")
            try:
                now, out = run(tpl, f)
            except FileNotFoundError:
                failures.append(_t("{}: не найден", tpl[0]))
                continue
            if pattern:
                after = len(re.findall(pattern, out, re.M))
                if new:
                    if after:
                        violations.append(_t("{}: ошибок {}", name, after))
                    continue
            elif now.returncode == 0:
                continue
            elif new:
                violations.append(f"{name}: {out.strip()[-200:]}")
                continue
            path = Path(wt, f)
            current = path.read_bytes()
            old = subprocess.run(["git", f"--git-dir={ctx['gitdir']}", "show", f"{head}:{f}"], capture_output=True,
                                 start_new_session=True)
            try:
                path.write_bytes(old.stdout)
                before, before_out = run(tpl, f)
            finally:
                path.write_bytes(current)
            if pattern:
                was = len(re.findall(pattern, before_out, re.M))
                if after > was:
                    violations.append(_t("{}: ошибок было {}, стало {}", name, was, after))
            elif before.returncode == 0:
                violations.append(_t("{}: правка сломала проверку: {}", name, out.strip()[-200:]))
    return violations, failures


def run_pr_checks(ctx, head: str, checks: list[dict]) -> tuple[list[str], list[str]]:
    """(нарушения, сбои) проверок всего PR. Упала после правок — запускается на версии head: правки на это время
    убираются из файлов (байтами, как в run_checks) и возвращаются. Падала и до правок — не нарушение."""
    wt, violations, failures = ctx["wt"], [], []
    for chk in checks:
        name = " ".join(chk["cmd"][:3])
        try:
            now = sh(*chk["cmd"], cwd=wt)
        except FileNotFoundError:
            failures.append(_t("{}: не найден", chk["cmd"][0]))
            continue
        if now.returncode == 0:
            continue
        with at_head(ctx, head):
            before = sh(*chk["cmd"], cwd=wt)
        if before.returncode == 0:
            violations.append(_t("{}: правка сломала проверку: {}", name, ((now.stdout or "") + (now.stderr or "")).strip()[-200:]))
    return violations, failures


@contextmanager
def at_head(ctx, head: str):
    """Файлы worktree на время — как в head: изменённые и удалённые правкой — из head, новые убраны."""
    wt = ctx["wt"]
    paths = [p for p in wgit(ctx, "diff", "--name-only", "-z", head, check=True).stdout.split("\0") if p]
    paths += [p for p in wgit(ctx, "ls-files", "--others", "--exclude-standard", "-z", check=True).stdout.split("\0") if p]
    saved = {p: Path(wt, p).read_bytes() if Path(wt, p).is_file() else None for p in paths}
    try:
        for p in saved:
            old = subprocess.run(["git", f"--git-dir={ctx['gitdir']}", "show", f"{head}:{p}"], capture_output=True,
                                 start_new_session=True)
            if old.returncode == 0:
                Path(wt, p).parent.mkdir(parents=True, exist_ok=True)
                Path(wt, p).write_bytes(old.stdout)
            else:
                Path(wt, p).unlink(missing_ok=True)
        yield
    finally:
        for p, data in saved.items():
            if data is None:
                Path(wt, p).unlink(missing_ok=True)
            else:
                Path(wt, p).parent.mkdir(parents=True, exist_ok=True)
                Path(wt, p).write_bytes(data)


def reply_text(status: str, text: str, sha: str) -> str:
    text = text.strip()
    if status == "fixed":
        return SIGN + (_t(" ✅ исправлено** в {}\n\n{}", sha[:10], text) if sha else _t(" ✅ исправлено**\n\n{}", text))
    if status == "not_fixed":
        return SIGN + _t(" 🚫 не исправлено**\n\n**Причина:** {}", text)
    return SIGN + _t(" ❓ нужен ответ автора**\n\n{}", text)


def first_line(text: str) -> str:
    return (text.strip().splitlines() or ["—"])[0][:150]


def review_decisions(ctx, known, decisions, touched) -> set[str]:
    """Не верим «fixed» без правки в строках треда; возвращает, какие треды закрывать."""
    resolve = set()
    for k, (st, txt) in list(decisions.items()):
        if st != "fixed":
            continue
        t = known[k]
        if not t["path"]:
            if files_of(t, txt, touched):
                resolve.add(k)
            else:
                decisions[k] = ("question", _t("Агент счёл замечание исправленным, но изменённых под него файлов не назвал, проверь вручную. "
                                               "Пояснение агента: {}", txt.strip()))
            continue
        # замечание само указало на другой файл и агент его исправил: это и есть правка под тред
        if (named(touched, thread_text(t)) & named(touched, txt)) - {t["path"]}:
            resolve.add(k)
            continue
        if not checkable(ctx, t):
            # outdated, на весь файл или на удалённые строки: строки не сверить — отвечаем, но не закрываем
            if t["path"] not in touched and not t["outdated"]:
                decisions[k] = ("question", _t("Агент счёл замечание исправленным, но файл `{}` не изменён, проверь вручную. Пояснение "
                                               "агента: {}", t['path'], txt.strip()))
            continue
        w = window(t)
        if t["path"] not in touched or all(w.isdisjoint(h) for h in hunks(ctx, t["path"])):
            where = _t("файл не изменён") if t["path"] not in touched else _t("правка не в строках треда")
            decisions[k] = ("question", _t("Агент счёл замечание исправленным, но {} (`{}:{}`), проверь вручную. Пояснение агента: "
                                           "{}", where, t['path'], t['line'], txt.strip()))
        else:
            resolve.add(k)
    return resolve


def process(res: Fix, repo: Repo, n: int, dry: bool, stamp: str) -> None:
    """Заполняет res по ходу: при падении на середине в отчёте и в данных остаётся то, что уже сделано."""
    # comment = false — «ничего не писать в GitHub»: ни пуша, ни ответов; иначе код ушёл бы, а треды остались без ответа
    dry = dry or not repo.comment
    owner, name = repo.name.split("/")
    out = res._lines
    pr = github.graphql(THREADS, owner=owner, name=name, n=n)["repository"]["pullRequest"]
    out[0] = f"## {util.pr_link(repo.name, n)}: {pr['title']}"
    res.title = pr["title"]
    if pr["state"] != "OPEN" or pr["isCrossRepository"]:
        res.status, res.reason = "skipped", "closed_or_fork"
        out.append(_t("Пропущен: PR закрыт или из форка, пушить некуда."))
        return
    threads = open_threads(pr, repo.marker)
    if not threads:
        res.status = "nothing"
        out.append(_t("Нерешённых тредов без ответа агента нет."))
        return
    wt = str(wt_root(repo) / str(n))
    if os.path.exists(wt):
        res.status, res.reason = "skipped", "worktree_left"
        out.append(_t("Пропущен: остался worktree прошлого запуска `{}` (там может быть коммит после "
                      "отклонённого пуша). Посмотри `git -C {} log -1` и удали: `git -C {} worktree remove "
                      "--force {}`.", wt, wt, repo.path, wt))
        return
    util.progress(_t("▶ {}#{}: тредов в работу {}", repo.name, n, len(threads)))
    ref = f"refs/pullwarden/{n}"
    ctx = checkout(repo, n, pr["headRefName"], ref, wt)
    reports = state_dir("reports")
    reports.mkdir(parents=True, exist_ok=True)
    keep, diff_path = False, reports / f"{stamp}-{name}-{n}.diff"
    try:
        head = wgit(ctx, "rev-parse", "HEAD", check=True).stdout.strip()
        links = symlinks_outside(ctx)
        if links:
            res.status, res.reason = "skipped", "symlinks"
            out.append(_t("Пропущен: в ветке симлинки за пределы worktree: ") + ", ".join(f"`{x}`" for x in links[:10]))
            return
        if head != pr["headRefOid"]:
            res.status, res.reason = "skipped", "head_changed"
            out.append(_t("Пропущен: ветку обновили во время запуска ({} → {}), перезапусти.", util.commit_link(repo.name, pr['headRefOid']), util.commit_link(repo.name, head)))
            return
        raw = reports / f"{stamp}-{name}-{n}.fix.jsonl"
        res.raw = str(raw)
        r = engines.get(repo.engine).run(prompt(pr, threads, wt, repo), Policy(Mode.FIX, wt), model=repo.model, raw_path=str(raw))
        res.cost_usd = r.cost
        known = {t["id"]: t for t in threads}
        rejected, moved = False, set()
        if not dry:
            now_pr = github.graphql(STATE, owner=owner, name=name, n=n)["repository"]["pullRequest"]
            if now_pr["state"] != "OPEN":
                rejected = True
                res.status, res.reason = "rejected", "pr_closed"
                out.append(_t("**PR закрыт за время работы** ({}): ничего не запушено и не опубликовано. Диф: {}.", now_pr['state'], util.file_link(diff_path)))
            elif now_pr["headRefOid"] != head:
                new = follow(ctx, repo, pr["headRefName"], ref, head)
                if new:
                    out.append(_t("Ветку обновили за время работы ({} → {}): правки перенесены на новую версию.",
                               util.commit_link(repo.name, head), util.commit_link(repo.name, new[0])))
                    head, moved = new
                else:
                    rejected = True
                    res.status, res.reason = "rejected", "branch_moved"
                    out.append(_t("**Ветку обновили за время работы** (head {}), и правки на новую версию не переносятся: ничего не запушено "
                                  "и не опубликовано. Диф: {}.", util.commit_link(repo.name, now_pr['headRefOid']), util.file_link(diff_path)))
        decisions = {k: v for k, v in blocks.parse(r.text).threads.items() if k in known}
        missing = [t for t in threads if t["id"] not in decisions]
        changed = changed_files(ctx)
        touched = {f for f, _ in changed}
        diff = wgit(ctx, "diff", *DIFF).stdout + "".join(
            wgit(ctx, "diff", *DIFF, "--no-index", "--", "/dev/null", f).stdout for f, new in changed if new)
        if diff:
            diff_path.write_text(diff, encoding="utf-8")
            res.diff = str(diff_path)
        res.missing = [t["id"] for t in missing]
        resolve = review_decisions(ctx, known, decisions, touched)
        fixed = [k for k, (st, _) in decisions.items() if st == "fixed"]
        thread_files = set().union(*(files_of(known[k], decisions[k][1], touched) for k in fixed))
        violations, failures = [], []
        if diff and not fixed:
            violations.append(_t("модель изменила файлы, но ни один тред не подтверждён как fixed: правки не коммитятся"))
        elif diff:
            outside = sorted(touched - thread_files)
            if outside:
                violations.append(_t("изменены файлы вне исправленных тредов: ") + ", ".join(outside))
            added = "\n".join(l for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
            hit = [p for p in repo.forbid_added if re.search(p, added)]
            if hit:
                violations.append(_t("правка добавляет запрещённое (подавление проверок): ") + ", ".join(hit))
            if not outside:
                v, failures = run_checks(ctx, head, changed, repo.checks)
                violations += v
                v, f = run_pr_checks(ctx, head, repo.pr_checks)
                violations += v
                failures += f
        problems = violations + failures
        res.problems = problems
        if problems:
            res.status = "checks_failed"
        sha = ""
        if diff and fixed and not problems and not dry and not rejected:
            wgit(ctx, "add", "-A", check=True)
            body = "\n".join(f"- {label(known[k])} — {first_line(decisions[k][1])}" for k in fixed)
            wgit(ctx, "commit", "-q", "-F", "-", check=True, inp=_t("Pullwarden: правки по комментариям ревью\n\n{}\n\n{}\n", body, CO_AUTHOR))
            sha = res.commit = wgit(ctx, "rev-parse", "HEAD", check=True).stdout.strip()
            pushed = wgit(ctx, "push", "-q", f"https://github.com/{repo.name}.git", f"HEAD:refs/heads/{pr['headRefName']}")
            rejected = keep = pushed.returncode != 0
            if rejected:
                res.status, res.reason = "rejected", "push_rejected"
                out.append(_t("**Пуш отклонён**, ответы не опубликованы: {}", (pushed.stderr or pushed.stdout).strip()[:300]))
                out.append(_t("Коммит {} остался в `{}`.", sha[:10], wt))
            else:
                out.append(_t("Запушен коммит {} в `{}`.", util.commit_link(repo.name, sha), pr['headRefName']))
                util.progress(_t("✓ {}#{}: запушен {}", repo.name, n, sha[:10]))
        if problems:
            out.append(_t("**Правки не запушены, ответы не опубликованы:**"))
            out += [f"- {p}" for p in problems]
        if diff:
            out.append(_t("Диф сохранён: {}.", util.file_link(diff_path)))
        out += ["", _t("| Тред | Решение | Ответ |"), "|---|---|---|"]
        for k, (st, txt) in decisions.items():
            t = known[k]
            text = reply_text(st, txt, sha if st == "fixed" and files_of(t, txt, touched) & touched else "")
            word = st
            th = Thread(k, label(t), st, text, t["path"] or "", t["line"] or 0)
            res.threads.append(th)
            if dry:
                word += _t(" (запись выключена)")
                th.note = "dry"
            elif rejected:
                word += _t(" (не опубликован)")
                th.note = "rejected"
            elif t["path"] in moved:
                word += _t(" (не опубликован: файл изменился за время работы, перезапусти)")
                th.note = "file_moved"
            elif problems:
                word += _t(" (не опубликован: проверки)")
                th.note = "checks_failed"
            else:
                try:
                    if t["note"]:
                        url = github.post_json(f"repos/{repo.name}/issues/{n}/comments", {"body": f"{text}\n\n{t['note']}\n"})
                    else:
                        url = github.graphql(REPLY, t=k, b=text)["addPullRequestReviewThreadReply"]["comment"]["url"]
                    th.published, th.reply_url = True, url
                    word += _t(" [ответ]({})", url)
                    if k in resolve:
                        github.graphql(HIDE, c=k) if t["note"] else github.graphql(RESOLVE, t=k)
                        th.resolved = True
                        word += ", resolved"
                except Exception as e:
                    th.error = str(e)[:300]
                    word += _t(" **ошибка публикации:** {}", str(e)[:150])
            where = f"[`{label(t)}`]({t['url']})" if t.get("url") else f"`{label(t)}`"
            out.append(f"| {where} | {word} | {util.linkify(text.replace(chr(10), ' '), repo.name).replace('|', '/')} |")
        for t in missing:
            out.append(_t("| `{}` | модель не дала решения | — |", label(t)))
        if diff:
            out += ["", _t("<details><summary>Диф</summary>"), "", "```diff", diff.rstrip(), "```", "</details>"]
        out.append(_t("\nСтоимость: ${:.2f}. Поток: {}", res.cost_usd, util.file_link(raw)))
    finally:
        if not keep:
            if not diff_path.exists():
                d = wgit(ctx, "diff", *DIFF).stdout
                if d:
                    diff_path.write_text(d, encoding="utf-8")
                    out.append(_t("Диф до падения сохранён: {}.", util.file_link(diff_path)))
            remove(repo, wt, ref)


def run(repo: Repo, numbers: list[int], dry: bool, stamp: str = "") -> FixRun:
    os.environ["GIT_TERMINAL_PROMPT"] = "0"  # без кредов git не ждёт логин из трёх потоков
    numbers = list(dict.fromkeys(numbers))
    stamp = stamp or datetime.now().strftime("%Y-%m-%d-%H%M%S")
    root = wt_root(repo)
    root.mkdir(parents=True, exist_ok=True)
    result = FixRun([Fix(repo.name, n, _lines=[f"## {util.pr_link(repo.name, n)}"]) for n in numbers], state_dir("reports") / f"fix-{stamp}.md")

    def safe(res: Fix):
        with PrLock(root / f"{res.number}.lock") as lk:
            if lk is None:
                res.status, res.reason = "skipped", "busy"
                res._lines.append(_t("Пропущен: этот PR сейчас обрабатывает другой запуск."))
                return
            try:
                process(res, repo, res.number, dry, stamp)
            except Exception as e:
                res.status, res.error = "failed", str(e)[:500]
                res._lines.append(_t("**Упал:** {}", e))

    try:
        with ThreadPoolExecutor(max_workers=PARALLEL) as ex:
            list(ex.map(safe, result.fixes))
    except BaseException as e:
        e.partial = result  # guarded положит сделанное в JSON-итог: пуш и ответы уже могли пройти
        raise
    finally:
        # и при Ctrl+C: пуш и часть ответов уже могли пройти, отчёт о них нужен
        for r in result.fixes:
            if len(r._lines) == 1:
                r.status = "interrupted"
                r._lines.append(_t("Не обработан: запуск прерван."))
        result.report.parent.mkdir(parents=True, exist_ok=True)
        result.report.write_text(_t("# Решение комментариев {}{}\n\nСтоимость: ${:.2f}\n\n", stamp, _t(" (сухой режим)") if dry else '', result.cost_usd)
                                 + "\n\n".join("\n".join(r._lines) for r in result.fixes) + "\n", encoding="utf-8")
    return result

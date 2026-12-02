"""Решение комментариев ревью: на каждый PR свой worktree, движок правит файлы только там (Mode.FIX) и отдаёт решение
по каждому треду; проверки, коммит, пуш без force, ответы в треды и resolve делает pullwarden.

Каждая защита закрывает случай, найденный на ревью:
— worktree рядом с клоном, а не в нём: рабочую копию человека не трогаем; ветка — в свой ref, не в FETCH_HEAD;
— git только с явными --git-dir/--work-tree, хуки и fsmonitor выключены: подменённый .git или хук из ветки не сработает;
— симлинки ветки за пределы worktree — PR пропускается; head сверяется до модели и перед коммитом;
— «fixed» без правки в строках треда превращается в вопрос; закрываются только сверенные треды;
— правка файла без fixed-треда, добавленное подавление линтера, провал проверок — ничего не коммитится и не публикуется;
— с посторонними файлами проверки не запускаются: имя файла от модели не станет опцией инструмента;
— отклонённый пуш оставляет worktree с коммитом, следующий запуск этот PR пропускает: работа не теряется.
"""
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

from . import blocks, engines, github, skills, util
from .gitws import DIFF, PrLock, checkout, remove, sh, symlinks_outside, wgit, wt_root
from .config import Repo
from .engines import Mode, Policy
from .review import state_dir
from . import i18n
from .i18n import _t

PARALLEL = 3
PREFIXES = ("АВТО:", "AUTO:")  # свой ответ узнаём на любом языке
CO_AUTHOR = "Co-Authored-By: pullwarden <noreply@pullwarden.dev>"

# last: 50 — чтобы последний элемент был последним сообщением треда
THREADS = """query($owner: String!, $name: String!, $n: Int!) { repository(owner: $owner, name: $name) {
  pullRequest(number: $n) { number title state headRefName headRefOid isCrossRepository
    reviewThreads(first: 100) { nodes { id isResolved isOutdated path line startLine originalLine diffSide
      comments(last: 50) { nodes { author { login } body createdAt } } } } } } }"""
STATE = "query($owner: String!, $name: String!, $n: Int!) { repository(owner: $owner, name: $name) { pullRequest(number: $n) { state headRefOid } } }"
REPLY = "mutation($t: ID!, $b: String!) { addPullRequestReviewThreadReply(input: {pullRequestReviewThreadId: $t, body: $b}) { comment { url } } }"
RESOLVE = "mutation($t: ID!) { resolveReviewThread(input: {threadId: $t}) { thread { isResolved } } }"


def open_threads(pr: dict) -> list[dict]:
    """Треды, которые не resolved и где последнее слово не за агентом."""
    out = []
    for t in pr["reviewThreads"]["nodes"]:
        comments = t["comments"]["nodes"]
        if t["isResolved"] or not comments or comments[-1]["body"].startswith(PREFIXES):
            continue
        out.append({"id": t["id"], "path": t["path"], "line": t["line"] or t["originalLine"],
                    "start_line": t["startLine"], "outdated": t["isOutdated"], "side": t.get("diffSide") or "RIGHT",
                    "comments": [{"author": (c["author"] or {}).get("login", "?"), "body": c["body"]} for c in comments]})
    return out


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


def window(t: dict) -> set[int]:
    return set(range((t["start_line"] or t["line"]) - 3, t["line"] + 4))


def checkable(t: dict) -> bool:
    return not t["outdated"] and t["line"] is not None and t["side"] != "LEFT"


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


def reply_text(status: str, text: str, sha: str) -> str:
    text = text.strip()
    if status == "fixed":
        return _t("АВТО: fixed в {}. {}", sha[:10], text) if sha else _t("АВТО: fixed. {}", text)
    if status == "not_fixed":
        return _t("АВТО: not fixed. Причина: {}", text)
    return _t("АВТО: нужен ответ автора. {}", text)


def first_line(text: str) -> str:
    return (text.strip().splitlines() or ["—"])[0][:150]


def review_decisions(ctx, known, decisions, touched) -> set[str]:
    """Не верим «fixed» без правки в строках треда; возвращает, какие треды закрывать."""
    resolve = set()
    for k, (st, txt) in list(decisions.items()):
        if st != "fixed":
            continue
        t = known[k]
        if not checkable(t):
            # outdated, на весь файл или на удалённые строки: строки не сверить — отвечаем, но не закрываем
            if t["path"] not in touched and not t["outdated"]:
                decisions[k] = ("question", _t("Агент счёл замечание исправленным, но файл `{}` не изменён, проверь вручную. Пояснение "
                                               "агента: {}", t['path'], txt.strip()))
            continue
        if t["path"] not in touched or not any(h & window(t) for h in hunks(ctx, t["path"])):
            where = _t("файл не изменён") if t["path"] not in touched else _t("правка не в строках треда")
            decisions[k] = ("question", _t("Агент счёл замечание исправленным, но {} (`{}:{}`), проверь вручную. Пояснение агента: "
                                           "{}", where, t['path'], t['line'], txt.strip()))
        else:
            resolve.add(k)
    return resolve


def process(res: dict, repo: Repo, n: int, dry: bool, stamp: str) -> None:
    """Заполняет res["lines"] по ходу: при падении на середине в отчёте остаётся то, что уже сделано."""
    # comment = false — «ничего не писать в GitHub»: ни пуша, ни ответов; иначе код ушёл бы, а треды остались без ответа
    dry = dry or not repo.comment
    owner, name = repo.name.split("/")
    out = res["lines"]
    pr = github.graphql(THREADS, owner=owner, name=name, n=n)["repository"]["pullRequest"]
    out[0] = f"## {repo.name}#{n}: {pr['title']}"
    if pr["state"] != "OPEN" or pr["isCrossRepository"]:
        out.append(_t("Пропущен: PR закрыт или из форка, пушить некуда."))
        return
    threads = open_threads(pr)
    if not threads:
        out.append(_t("Нерешённых тредов без ответа агента нет."))
        return
    wt = str(wt_root(repo) / str(n))
    if os.path.exists(wt):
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
            out.append(_t("Пропущен: в ветке симлинки за пределы worktree: ") + ", ".join(f"`{x}`" for x in links[:10]))
            return
        if head != pr["headRefOid"]:
            out.append(_t("Пропущен: ветку обновили во время запуска ({} → {}), перезапусти.", pr['headRefOid'][:10], head[:10]))
            return
        raw = reports / f"{stamp}-{name}-{n}.fix.jsonl"
        r = engines.get(repo.engine).run(prompt(pr, threads, wt, repo), Policy(Mode.FIX, wt), model=repo.model, raw_path=str(raw))
        res["cost"] = r.cost
        known = {t["id"]: t for t in threads}
        decisions = {k: v for k, v in blocks.parse(r.text).threads.items() if k in known}
        missing = [t for t in threads if t["id"] not in decisions]
        changed = changed_files(ctx)
        touched = {f for f, _ in changed}
        diff = wgit(ctx, "diff", *DIFF).stdout + "".join(
            wgit(ctx, "diff", *DIFF, "--no-index", "--", "/dev/null", f).stdout for f, new in changed if new)
        if diff:
            diff_path.write_text(diff, encoding="utf-8")
        resolve = review_decisions(ctx, known, decisions, touched)
        fixed = [k for k, (st, _) in decisions.items() if st == "fixed"]
        thread_files = {known[k]["path"] for k in fixed}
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
        problems = violations + failures
        sha, rejected = "", False
        if not dry and not problems:
            now_pr = github.graphql(STATE, owner=owner, name=name, n=n)["repository"]["pullRequest"]
            if now_pr["state"] != "OPEN" or now_pr["headRefOid"] != head:
                rejected = True
                out.append(_t("**PR изменился за время работы** ({}, head {}): ничего не запушено и не опубликовано. "
                              "Диф: `{}`.", now_pr['state'], now_pr['headRefOid'][:10], diff_path))
        if diff and fixed and not problems and not dry and not rejected:
            wgit(ctx, "add", "-A", check=True)
            body = "\n".join(f"- {known[k]['path']}:{known[k]['line']} — {first_line(decisions[k][1])}" for k in fixed)
            wgit(ctx, "commit", "-q", "-F", "-", check=True, inp=_t("АВТО: правки по комментариям ревью\n\n{}\n\n{}\n", body, CO_AUTHOR))
            sha = wgit(ctx, "rev-parse", "HEAD", check=True).stdout.strip()
            pushed = wgit(ctx, "push", "-q", f"https://github.com/{repo.name}.git", f"HEAD:refs/heads/{pr['headRefName']}")
            rejected = keep = pushed.returncode != 0
            if rejected:
                out.append(_t("**Пуш отклонён**, ответы не опубликованы: {}", (pushed.stderr or pushed.stdout).strip()[:300]))
                out.append(_t("Коммит {} остался в `{}`.", sha[:10], wt))
            else:
                out.append(_t("Запушен коммит {} в `{}`.", sha[:10], pr['headRefName']))
                util.progress(_t("✓ {}#{}: запушен {}", repo.name, n, sha[:10]))
        if problems:
            out.append(_t("**Правки не запушены, ответы не опубликованы:**"))
            out += [f"- {p}" for p in problems]
        if diff:
            out.append(_t("Диф сохранён: `{}`.", diff_path))
        out += ["", _t("| Тред | Решение | Ответ |"), "|---|---|---|"]
        for k, (st, txt) in decisions.items():
            t = known[k]
            text = reply_text(st, txt, sha if st == "fixed" and t["path"] in touched else "")
            word = st
            if dry:
                word += _t(" (запись выключена)")
            elif rejected:
                word += _t(" (не опубликован)")
            elif problems:
                word += _t(" (не опубликован: проверки)")
            else:
                try:
                    url = github.graphql(REPLY, t=k, b=text)["addPullRequestReviewThreadReply"]["comment"]["url"]
                    word += _t(" [ответ]({})", url)
                    if k in resolve:
                        github.graphql(RESOLVE, t=k)
                        word += ", resolved"
                except Exception as e:
                    word += _t(" **ошибка публикации:** {}", str(e)[:150])
            out.append(f"| `{t['path']}:{t['line']}` | {word} | {text.replace(chr(10), ' ').replace('|', '/')} |")
        for t in missing:
            out.append(_t("| `{}:{}` | модель не дала решения | — |", t['path'], t['line']))
        if diff:
            out += ["", _t("<details><summary>Диф</summary>"), "", "```diff", diff.rstrip(), "```", "</details>"]
        out.append(_t("\nСтоимость: ${:.2f}. Поток: `{}`", res['cost'], raw))
    finally:
        if not keep:
            if not diff_path.exists():
                d = wgit(ctx, "diff", *DIFF).stdout
                if d:
                    diff_path.write_text(d, encoding="utf-8")
                    out.append(_t("Диф до падения сохранён: `{}`.", diff_path))
            remove(repo, wt, ref)


def run(repo: Repo, numbers: list[int], dry: bool, stamp: str = "") -> Path:
    os.environ["GIT_TERMINAL_PROMPT"] = "0"  # без кредов git не ждёт логин из трёх потоков
    numbers = list(dict.fromkeys(numbers))
    stamp = stamp or datetime.now().strftime("%Y-%m-%d-%H%M%S")
    root = wt_root(repo)
    root.mkdir(parents=True, exist_ok=True)
    results = [{"n": n, "lines": [f"## {repo.name}#{n}"], "cost": 0.0} for n in numbers]

    def safe(res):
        with PrLock(root / f"{res['n']}.lock") as lk:
            if lk is None:
                res["lines"].append(_t("Пропущен: этот PR сейчас обрабатывает другой запуск."))
                return
            try:
                process(res, repo, res["n"], dry, stamp)
            except Exception as e:
                res["lines"].append(_t("**Упал:** {}", e))

    report = state_dir("reports") / f"fix-{stamp}.md"
    try:
        with ThreadPoolExecutor(max_workers=PARALLEL) as ex:
            list(ex.map(safe, results))
    finally:
        # и при Ctrl+C: пуш и часть ответов уже могли пройти, отчёт о них нужен
        for r in results:
            if len(r["lines"]) == 1:
                r["lines"].append(_t("Не обработан: запуск прерван."))
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(_t("# Решение комментариев {}{}\n\nСтоимость: ${:.2f}\n\n", stamp, _t(" (сухой режим)") if dry else '', sum(r['cost'] for r in results))
                          + "\n\n".join("\n".join(r["lines"]) for r in results) + "\n", encoding="utf-8")
    return report

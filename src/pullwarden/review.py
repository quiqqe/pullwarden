"""Прогон ревью: отбор PR, запуск движка на каждый PR (до PARALLEL одновременно), публикация, отчёт."""
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from importlib.resources import files
from pathlib import Path

from . import blocks, engines, github, gitws, hostenv, skills, util
from .config import Repo
from .engines import Mode, Policy
from .publish import STATUS, Outcome, publish
from .results import Operation, Review, ReviewRun, Skipped, findings, verdict
from . import i18n
from .i18n import _t

PARALLEL = 3


def state_dir(kind: str) -> Path:
    """Отчёты и кэш: XDG на Linux/macOS, %LOCALAPPDATA% на Windows."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "pullwarden"
        return base / kind
    env = {"cache": "XDG_CACHE_HOME", "reports": "XDG_STATE_HOME"}[kind]
    default = {"cache": Path.home() / ".cache", "reports": Path.home() / ".local/state"}[kind]
    return Path(os.environ.get(env, default)) / "pullwarden" / kind


def _reviewed_at(node: dict, me: str, marker: str = github.MARKER) -> str:
    mine = [c["createdAt"] for c in node["comments"]["nodes"]
            if c["author"] and c["author"]["login"] == me and c["body"].startswith(marker)]
    return max(mine) if mine else ""


def seen_path() -> Path:
    return state_dir("cache") / "reviewed.json"


def load_seen() -> dict:
    """{"owner/name#7": {"head": SHA, "unread": [пути] | None, "stuck": True?}} — какой head PR pullwarden уже проверил,
    что не дочитал и не застрял ли (повтор на том же head ничего не дочитал)
    (None — неизвестно: модель не сказала или запись старого формата, просто SHA)."""
    try:
        raw = json.loads(seen_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v if isinstance(v, dict) else {"head": v, "unread": None} for k, v in raw.items()}


def mark_seen(done: dict) -> None:
    util.write_json(seen_path(), load_seen() | done)


def seen_head(seen: dict, key: str) -> str:
    return seen.get(key, {}).get("head", "")


def candidates(repo: Repo, nodes: list[dict], me: str, seen: dict | None = None) -> tuple[list[dict], list[Skipped]]:
    """Кого ревьюить по расписанию: head PR ещё не проверен. Сравниваем SHA, а не даты: коммит может быть сделан раньше
    ревью и запушен после (даты бы его потеряли), а PR без новых находок не оставляет комментария (даты брали бы его каждый
    прогон). Даты — только для PR, проверенных до появления записи SHA (например, другим инструментом с тем же marker).
    Сначала без ревью, старые первыми."""
    seen = load_seen() if seen is None else seen
    take, skip = [], []
    for p in sorted(nodes, key=lambda p: p["createdAt"]):
        why = skip_reason(repo, p, me, seen)
        if why:
            skip.append(why)
        else:
            take.append(dict(p, _reviewed=_reviewed_at(p, me, repo.marker)))
    take.sort(key=lambda p: (bool(p["_reviewed"]), p["createdAt"]))
    for p in take[repo.max_prs:]:
        skip.append(Skipped(repo.name, p["number"], "limit", _t("#{} в очереди (лимит {})", p['number'], repo.max_prs)))
    return take[:repo.max_prs], skip


def skip_reason(repo: Repo, p: dict, me: str, seen: dict) -> Skipped | None:
    """Почему PR не брать в ревью сейчас: draft, лейбл из skip_labels, этот head уже проверен целиком (или повтор
    ничего не дочитал — stuck); None — брать."""
    n, labels = p["number"], {l["name"] for l in p["labels"]["nodes"]}
    last = (p.get("commits") or {}).get("nodes") or []
    committed = last[0]["commit"]["committedDate"] if last else ""
    reviewed = _reviewed_at(p, me, repo.marker) if "comments" in p else ""
    if repo.skip_drafts and p["isDraft"]:
        return Skipped(repo.name, n, "draft", f"#{n} draft")
    if labels & set(repo.skip_labels):
        return Skipped(repo.name, n, "label", _t("#{} лейбл {}", n, ', '.join(sorted(labels & set(repo.skip_labels)))))
    rec = seen.get(f"{repo.name}#{n}", {})
    if rec.get("head") == p["headRefOid"] and rec.get("stuck"):
        return Skipped(repo.name, n, "already_reviewed", _t("#{} head {} проверен не полностью: повтор ничего не дочитал",
                                                            n, p['headRefOid'][:7]))
    if rec.get("head") == p["headRefOid"] and not rec.get("unread"):  # не дочитан — следующий прогон дочитает
        return Skipped(repo.name, n, "already_reviewed", _t("#{} head {} уже проверен", n, p['headRefOid'][:7]))
    if f"{repo.name}#{n}" not in seen and reviewed and committed <= reviewed:
        return Skipped(repo.name, n, "no_new_commits", _t("#{} без новых коммитов с ревью {}", n, reviewed[:10]))
    return None


SECTIONS = {"ru": ("## Что проверить\n", "## Что вывести\n"), "en": ("## What to check\n", "## What to output\n")}


def _custom(text: str, repo: Repo) -> str:
    """Свой раздел «что проверить» вместо стандартного и/или дополнение к нему; формат ответа остаётся нашим."""
    CHECK, OUTPUT = SECTIONS[i18n.lang()]
    head, rest = text.split(CHECK, 1)
    check, tail = rest.split(OUTPUT, 1)
    if repo.review_prompt:
        check = Path(repo.review_prompt).expanduser().read_text(encoding="utf-8").strip() + "\n\n"
    if repo.review_extra:
        check += _t("### Дополнительно от команды\n\n") + Path(repo.review_extra).expanduser().read_text(encoding="utf-8").strip() + "\n\n"
    return head + CHECK + check + OUTPUT + tail


def subagents_note(repo: Repo, agents: list[str]) -> str:
    if repo.subagents <= 0:
        return ""
    which = (_t("агенты ревью из подключённых плагинов: {}", ', '.join(f'`{a}`' for a in agents)) if agents
             else _t("субагент общего назначения с одной стороной проверки из навыков выше"))
    return (_t("## Субагенты\n\nЗапусти субагентов (инструмент Agent), не больше {}: {}. Каждый — "
               "независимая проверка одной стороны PR, которая в нём есть (ошибки и их обработка, "
               "тесты, правила репозитория, типы, комментарии — выбери самые важные для этого дифа). "
               "Каждому передай номер PR, PRSHA, что читать в `.pullwarden-pr/` и его сторону; пусть "
               "вернёт находки с файлом и строкой в версии ветки. Находки сведи сам: дубли и ложные "
               "убери, итог — в формате ниже. Не запускать можно, только если PR — одни тесты, "
               "документация или конфиги; тогда в отчёте напиши почему. {}-й запуск субагента прерывает "
               "ревью целиком.\n", repo.subagents, which, repo.subagents + 1))


def part_note(part: tuple[int, int]) -> str:
    """(i, k): часть i из k; i = 0 — финальный проход по находкам частей."""
    i, k = part
    if i:
        return _t("\n### Часть {} из {}\n\nPR большой, и pullwarden поделил его по файлам на {} частей: каждую проверяет "
                  "отдельный прогон, чтобы на длинном контексте не терялось внимание. Твоя часть — файлы из "
                  "`.pullwarden-pr/parts/{}.txt`, их диф — `.pullwarden-pr/parts/{}.patch`. Прочитай их целиком и проверь по "
                  "разделу «Что проверить», вместе с вызывающими. Остальные файлы PR проверяют другие части: читай их только "
                  "как контекст и находки на них не ставь, если ошибка не в твоих файлах. CI, конфликты и оформление PR "
                  "проверит финальный проход.\n"
                  "Что уже нашли прошлые части — `.pullwarden-pr/parts/found.md`: не повторяй; то же место с другим "
                  "последствием — своей находкой с пометкой, что дополняешь.\n"
                  "Выведи только блоки INLINE и NOTE и COVERAGE по своим файлам. Отчёт, COMMENT и LABEL не выводи — их "
                  "соберёт финальный проход.\n", i, k, k, i, i)
    return _t("\n### Финальный проход\n\nPR большой и уже проверен по частям ({}): все их находки — в "
              "`.pullwarden-pr/parts/found.md`, pullwarden опубликует их как есть. Весь код заново не читай. Сделай:\n"
              "1. Проверь то, что видно только по PR целиком: связи между частями (код одной вызывает, наследует или ломает "
              "код другой; обещанное в одной части не сделано в другой) и архитектурные решения PR в целом. Читай diff.patch "
              "и код точечно, под эти вопросы. Новые находки — блоками INLINE и NOTE; найденное частями не повторяй.\n"
              "2. Проверь CI, конфликты и оформление PR — части их не проверяли.\n"
              "3. Выведи отчёт, COMMENT со всеми находками — частей и своими, уровни и вердикт по общим правилам — и LABEL.\n"
              "В COVERAGE напиши «всё»: недочитанное частями pullwarden учтёт сам.\n", k)


def prompt(repo: Repo, pr: dict, info: dict | None = None, me: str = "", agents: list[str] | None = None,
           part: tuple[int, int] | None = None) -> str:
    info = info or {}
    rules = ", ".join(f"`{r}`" for r in repo.rules) or _t("файлов правил не указано — опирайся на общепринятые практики")
    labels = {"❌": repo.labels_on_blockers, "✅": repo.labels_on_merge_ok}
    label_note = (_t("Лейбл-статус: ") + "; ".join(_t("вердикт {} → строка `<<<LABEL {}: {}>>>`", v, pr['number'], name)
                                               for v, name in labels.items() if name) + _t("; иначе строку LABEL не выводи.")
                  if any(labels.values()) else _t("Лейблы в этом репозитории не задаются — блоки LABEL не выводи."))
    size = info.get("size") or (pr.get("additions") or 0) + (pr.get("deletions") or 0)
    big = size > repo.big_pr_lines and not part
    prev = info.get("prev", "")
    big_note = "" if not big else _t(
        "\nPR большой ({} строк): delta.patch, файлы из unread.txt и длинные файлы читай частями (offset и limit), но до "
        "конца. Что не успел прочитать, перечисли в COVERAGE путями файлов PR, а не строками патча.\n", size) if prev else _t(
        "\nPR большой ({} строк): diff.patch и длинные файлы читай частями (offset и limit), но до конца — "
        "ничего не пропускай. Что не успел прочитать, перечисли в COVERAGE путями файлов PR, а не строками diff.patch.\n", size)
    delta_note = _t("\n## Повторное ревью\n\nЭтот PR уже проверялся на PRSHA `{}`, его находки — в comments.json. Весь PR "
                    "заново не перепроверяй, проверь:\n"
                    "1. `.pullwarden-pr/delta.patch` — изменения файлов PR с `{}` до PRSHA — целиком, вместе с вызывающими, "
                    "наследниками и реализациями изменённых функций, методов, классов и констант.\n"
                    "2. `.pullwarden-pr/upstream.txt` — файлы вне PR, изменённые с `{}` (в ветку влили базу). Код PR, который на "
                    "них опирается (наследует, вызывает, реализует, переопределяет), проверь на совместимость с их новой "
                    "версией.\n"
                    "3. `.pullwarden-pr/unread.txt` — что прошлое ревью не дочитало: прочитай и проверь, как в первый раз.\n"
                    "4. Открытые находки с `{}` в comments.json — исправлены ли; исправленные не повторяй.\n"
                    "diff.patch и base/ — для справки. Если всё же заметишь ошибку в остальном коде PR, к пометке "
                    "происхождения добавь «пропущено в прошлом ревью».\n", prev[:10], prev[:10], prev[:10], repo.marker) if prev else ""
    text = i18n.prompt("review").format(
        pr=pr["number"], title=pr["title"], repo=repo.name, head=pr["headRefOid"], head_ref=pr["headRefName"],
        marker=repo.marker, rules=rules, skills=skills.section(repo.skills) + subagents_note(repo, agents or []),
        date=datetime.now().strftime("%Y-%m-%d"),
        label_note=label_note, big_note=big_note + delta_note,
        checked=_t("изменения с {}", prev[:10]) if prev else _t("полностью"),
        questions=_t(", вопросы к {}", me) if me else "")
    text = _custom(text, repo) if repo.review_prompt or repo.review_extra else text
    if part:  # указание части вместо «прочитай всё и проверь CI»: остальной раздел — уровни находок — тот же
        CHECK = SECTIONS[i18n.lang()][0]
        head, rest = text.split(CHECK, 1)
        text = head + CHECK + "\n" + part_note(part).strip() + "\n\n" + rest.lstrip("\n").split("\n\n", 1)[1]
    return text


PATHS_PER_CALL = 100  # ponytail: при путях длиннее ~300 символов пачку надо мельчить
DATA = ".pullwarden-pr"  # данные PR в worktree: модель читает их файлами, команд у неё нет


def _gh_json(*args) -> object:
    try:
        return json.loads(github.gh(*args, read=True) or "null")
    except (github.GhError, ValueError) as e:
        return {"pullwarden_error": str(e)}


LINKED_MAX = 20


def linked_prs(repo: Repo, info: object, n: int) -> list:
    """PR этого репозитория из описания (#N и ссылки) — с состоянием сейчас: без него модель берёт порядок стека
    из описания и пишет «мержить после #N», хотя #N давно влит."""
    body = info.get("body") if isinstance(info, dict) else None
    found = re.findall(rf"(?:github\.com/{re.escape(repo.name)}/pull/|(?<![\w/&])#)(\d+)\b", body or "", re.I)
    nums = [x for x in dict.fromkeys(int(x) for x in found) if x != n][:LINKED_MAX]
    return [_gh_json("pr", "view", str(x), "--repo", repo.name, "--json", "number,title,state,mergedAt,baseRefName,headRefName")
            for x in nums]


def _line_comments(repo: Repo, n: int) -> object:
    try:
        return github.line_comments(repo.name, n)
    except (github.GhError, ValueError, KeyError, TypeError) as e:
        return {"pullwarden_error": str(e)}


def prepare(repo: Repo, pr: dict, wt: str, ref: str, prev: dict | None = None) -> dict:
    """Worktree на версии PR и всё, что ревью раньше добывало командами, — файлами в .pullwarden-pr/.

    Правила репозитория — из базы, а не из ветки: PR не должен ослаблять правила собственного ревью.

    prev — запись прошлого ревью этого PR (load_seen). Если её head — предок нынешнего и модель тогда вывела COVERAGE,
    ревью идёт по дельте: delta.patch, upstream.txt, unread.txt и ["prev"] в ответе. Иначе — полное."""
    n, base_ref = pr["number"], f"{ref}-base"
    ctx = gitws.checkout(repo, n, pr["headRefName"], ref, wt,
                         extra_fetch=(f"+refs/heads/{pr['baseRefName']}:{base_ref}",), sha=pr["headRefOid"])
    head, base = pr["headRefOid"], gitws.wgit(ctx, "rev-parse", base_ref, check=True).stdout.strip()
    mb = gitws.wgit(ctx, "merge-base", base, head, check=True).stdout.strip()
    data = Path(wt, DATA)
    (data / "base").mkdir(parents=True)
    (data / "rules").mkdir()
    diff = gitws.wgit(ctx, "diff", *gitws.DIFF, f"{mb}..{head}").stdout
    (data / "diff.patch").write_text(diff, encoding="utf-8")
    files = [p for p in gitws.wgit(ctx, "diff", "--name-only", "-z", f"{mb}..{head}").stdout.split("\0") if p]
    for path in files:
        old = subprocess.run(["git", f"--git-dir={ctx['gitdir']}", "show", f"{mb}:{path}"], capture_output=True)
        if old.returncode == 0:  # файла не было — значит, он новый, «было до PR» для него не бывает
            (data / "base" / path).parent.mkdir(parents=True, exist_ok=True)
            (data / "base" / path).write_bytes(old.stdout)
    for rule in repo.rules:
        body = subprocess.run(["git", f"--git-dir={ctx['gitdir']}", "show", f"{base}:{rule}"], capture_output=True)
        if body.returncode == 0:
            (data / "rules" / rule).parent.mkdir(parents=True, exist_ok=True)
            (data / "rules" / rule).write_bytes(body.stdout)
    fields = "title,body,author,labels,assignees,mergeable,mergeStateStatus,statusCheckRollup,reviews,additions,deletions,files,baseRefName,headRefName"
    info = _gh_json("pr", "view", str(n), "--repo", repo.name, "--json", fields)
    for _ in range(2):  # mergeable UNKNOWN — GitHub ещё не посчитал: подождать и спросить снова
        if not isinstance(info, dict) or info.get("mergeable") != "UNKNOWN":
            break
        time.sleep(5)
        info = _gh_json("pr", "view", str(n), "--repo", repo.name, "--json", fields)
    (data / "pr.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    (data / "linked.json").write_text(json.dumps(linked_prs(repo, info, n), ensure_ascii=False, indent=1), encoding="utf-8")
    comments ={"issue": _gh_json("api", f"repos/{repo.name}/issues/{n}/comments", "--paginate", "--jq",
                                  "[.[] | {user: .user.login, created_at, body}]"),
                "lines": _line_comments(repo, n)}
    (data / "comments.json").write_text(json.dumps(comments, ensure_ascii=False, indent=1), encoding="utf-8")
    logs = []
    for chk in (info.get("statusCheckRollup") or []) if isinstance(info, dict) else []:
        m = re.search(r"/actions/runs/(\d+)", chk.get("detailsUrl") or "")
        if chk.get("conclusion") == "FAILURE" and m:
            try:
                logs.append(f"=== {chk.get('name')} ({m.group(1)}) ===\n" + github.gh("run", "view", m.group(1), "--repo", repo.name, "--log-failed", read=True)[-60000:])
            except github.GhError as e:
                logs.append(_t("=== {}: лог не получен: {}", chk.get('name'), e))
    (data / "ci-failed.log").write_text("\n\n".join(logs) or _t("упавших проверок с логами нет\n"), encoding="utf-8")
    merge = gitws.wgit(ctx, "merge-tree", "--write-tree", "--name-only", base, head)
    (data / "conflicts.txt").write_text((_t("конфликтов нет\n") if merge.returncode == 0 else _t("КОНФЛИКТЫ с базой:\n") + merge.stdout),
                                        encoding="utf-8")
    result = {"base": base, "mb": mb, "size": (pr.get("additions") or 0) + (pr.get("deletions") or 0),
              "patches": {"diff.patch": patch_files(diff, files)}}
    old, unread = (prev or {}).get("head", ""), (prev or {}).get("unread")
    if old and unread is not None and files and (old == head and unread or old != head and gitws.wgit(
            ctx, "merge-base", "--is-ancestor", old, head).returncode == 0):
        # история не переписана: проверено всё до old, кроме unread; переписана (force push) — полное ревью.
        # old == head — дочитывание: дельты нет, только unread
        # пути пачками: командная строка Windows — не длиннее 32767 символов, а у большого PR тысячи файлов
        delta = "".join(gitws.wgit(ctx, "--literal-pathspecs", "diff", *gitws.DIFF, f"{old}..{head}", "--",
                                   *files[i:i + PATHS_PER_CALL], check=True).stdout for i in range(0, len(files), PATHS_PER_CALL))
        moved = {p for p in gitws.wgit(ctx, "diff", "--name-only", "-z", f"{old}..{head}", check=True).stdout.split("\0") if p}
        (data / "delta.patch").write_text(delta or _t("нет\n"), encoding="utf-8")
        result["patches"]["delta.patch"] = patch_files(delta, files)
        upstream = sorted(moved - set(files))
        (data / "upstream.txt").write_text("\n".join(upstream) + "\n" if upstream else _t("нет\n"), encoding="utf-8")
        (data / "unread.txt").write_text("\n".join(unread) + "\n" if unread else _t("нет\n"), encoding="utf-8")
        result["prev"] = old
    else:
        lines = diff.splitlines()
        parts = split_parts(result["patches"]["diff.patch"], len(lines), repo.part_lines)
        if parts:
            (data / "parts").mkdir()
        result["parts"] = []
        for i, (a, b, paths) in enumerate(parts, 1):
            text, paths = "\n".join(lines[a - 1:b - 1]) + "\n", [p for p in paths if p]
            (data / "parts" / f"{i}.patch").write_text(text, encoding="utf-8")
            (data / "parts" / f"{i}.txt").write_text("\n".join(paths) + "\n", encoding="utf-8")
            result["patches"][f"parts/{i}.patch"] = patch_files(text, files)
            result["parts"].append(paths)
    return result


def file_spans(starts: list[tuple[int, str]], last: int) -> list[tuple[int, int, str]]:
    """Начала файлов в патче → (первая строка, строка после последней, путь): файл идёт до следующего «diff --git»."""
    ends = [s for s, _ in starts[1:]] + [last + 1]
    return [(s, e, p) for (s, p), e in zip(starts, ends)]


def split_parts(starts: list[tuple[int, str]], total: int, limit: int) -> list[tuple[int, int, list[str]]]:
    """Диф → части не больше limit строк, целыми файлами подряд (соседние пути — обычно одна папка):
    (первая строка, строка после последней, пути). Одна часть — не делить."""
    if not limit or total <= limit:
        return []
    parts: list[tuple[int, int, list[str]]] = []
    for s, e, p in file_spans(starts, total):
        if parts and e - parts[-1][0] <= limit:
            parts[-1] = (parts[-1][0], e, parts[-1][2] + [p])
        else:
            parts.append((s, e, [p]))
    return parts if len(parts) > 1 else []


def patch_files(diff: str, files: list[str]) -> list[tuple[int, str]]:
    """Где в патче начинается каждый файл: (строка «diff --git», путь; "" — путь git закавычил)."""
    return [(i, next((p for p in files if line.endswith(" b/" + p)), ""))
            for i, line in enumerate(diff.splitlines(), 1) if line.startswith("diff --git ")]


PATCH_RANGE = re.compile(r"(?:\.pullwarden-pr/)?((?:diff|delta|parts/\d+)\.patch):(\d+)(?:-(\d+))?")


def unread_files(unread: list[str] | None, patches: dict[str, list[tuple[int, str]]]) -> list[str] | None:
    """Недочитанное из COVERAGE → файлы PR: «diff.patch:A-B» — это файлы этих строк, ведь номера строк патча
    сдвинутся с первым же новым коммитом, а дельта сверяет недочитанное с путями файлов."""
    if unread is None:
        return None
    out = []
    for item in unread:
        m = PATCH_RANGE.fullmatch(item)
        if not m or m[1] not in patches:
            out.append(item)
            continue
        a, b = int(m[2]), int(m[3] or m[2])
        out += [p for s, e, p in file_spans(patches[m[1]], b) if p and s <= b and e > a] or [item]
    return list(dict.fromkeys(out))


def held_files(repo: Repo, n: int, out: Outcome, stamp: str) -> list[str]:
    """Неопубликованное — файлами с готовой командой отправки."""
    base = state_dir("reports") / f"unposted-{stamp}-{repo.name.replace('/', '_')}-{n}"
    lines = []
    if out.held_comment:
        f = base.with_suffix(".md")
        f.write_text(out.held_comment if out.held_comment.startswith(repo.marker) else f"{repo.marker}\n{out.held_comment}", encoding="utf-8")
        lines += ["", _t("Общий комментарий не опубликован, отправить: `gh pr comment {} --repo {} --body-file {}`", n, repo.name, f)]
        if out.comment_failed:
            lines.append(_t("PR не отмечен проверенным: следующий прогон проверит его заново. Отправил вручную — "
                            "следующий прогон увидит свой комментарий и старые находки не повторит."))
    if out.held_lines:
        f = base.with_suffix(".review.json")
        f.write_text(json.dumps({"commit_id": out.held_sha, "event": "COMMENT", "comments": out.held_lines,
                                 "body": _t("{}\n**🛡️ Pullwarden** · комментариев к строкам: {}.", repo.marker, len(out.held_lines))}, ensure_ascii=False, indent=1),
                     encoding="utf-8")
        lines += ["", _t("Комментарии на строках не опубликованы ({}), проверь PR и отправь: `gh api -X POST "
                         "repos/{}/pulls/{}/reviews --input {}`", len(out.held_lines), repo.name, n, f)]
    return lines


def run_parts(repo: Repo, pr: dict, info: dict, me: str, agents: list[str], run, wt: str, raw: Path) -> engines.Result:
    """Ревью по частям: каждая своим прогоном, найденное копится в parts/found.md, чтобы следующие не повторяли;
    финальный проход сводит всё в отчёт. Ответ — его текст, блоки находок частей и COVERAGE по недочитанному частями.
    Субагентов в частях нет: часть и так — отдельный прогон с чистым контекстом."""
    n, parts, solo = pr["number"], info["parts"], replace(repo, subagents=0)
    found_md = Path(wt, DATA, "parts", "found.md")
    found: list[str] = []
    unread: list[str] | None = []
    total = engines.Result(text="", raw_path=str(raw))

    def step(i: int, path: Path) -> engines.Result:
        found_md.write_text("\n\n".join(found) + "\n" if found else _t("пока ничего\n"), encoding="utf-8")
        util.progress(_t("  {}#{}: часть {} из {}", repo.name, n, i, len(parts)) if i else _t("  {}#{}: финальный проход", repo.name, n))
        res = run(prompt(solo, pr, info, me, agents, part=(i, len(parts))), path, 0)
        total.cost += res.cost
        total.denied += res.denied
        total.errors += res.errors
        total.subagents += res.subagents
        total.error = total.error or res.error
        return res

    for i in range(1, min(len(parts), repo.max_parts) + 1):
        res = step(i, raw.with_name(f"{raw.stem}-part{i}.jsonl"))
        if res.error:
            return total
        found += [m.group(0) for rx in (blocks.INLINE, blocks.NOTE) for m in rx.finditer(res.text)]
        got = blocks.parse(res.text).unread.get(n)
        unread = None if got is None or unread is None else unread + got  # часть без COVERAGE — полнота неизвестна
    if unread is not None:
        unread += [p for paths in parts[repo.max_parts:] for p in paths]
    final = step(0, raw)
    coverage = "" if unread is None else f"<<<COVERAGE {n}>>>\n" + ("\n".join(unread) or "all") + "\n<<<END>>>\n"
    total.text = blocks.COVERAGE.sub("", final.text).rstrip() + "\n\n" + "\n\n".join(found) + "\n\n" + coverage
    return total


def review_one(repo: Repo, pr: dict, dry: bool, stamp: str, me: str = "", prev: dict | None = None) -> Review:
    """prev — запись прошлого ревью этого PR из load_seen: по ней prepare решает, полное ревью или по дельте."""
    n = pr["number"]
    raw = state_dir("reports") / f"{stamp}-{repo.name.replace('/', '_')}-{n}.jsonl"
    raw.parent.mkdir(parents=True, exist_ok=True)
    r = Review(repo.name, n, pr.get("title", ""), ((pr.get("author") or {}).get("login") or ""),
               f"https://github.com/{repo.name}/pull/{n}", pr.get("headRefOid", ""), raw=str(raw))
    lines = r._lines = [f"## {util.pr_link(repo.name, n)}: {pr['title']}", ""]
    util.progress(_t("▶ ревью {}#{}", repo.name, n))
    wt, ref = str(gitws.wt_root(repo) / f"review-{n}"), f"refs/pullwarden/review-{n}"
    if os.path.exists(wt):
        gitws.remove(repo, wt, ref)  # от прогона, убитого посреди ревью: там только данные, правок в нём не бывает
    try:
        info = prepare(repo, pr, wt, ref, prev)
        dirs, mcp, agents, problems = hostenv.for_run(repo)

        def run(text: str, path: Path, subagents: int = repo.subagents) -> engines.Result:
            return engines.run_retry(engines.get(repo.engine), text,
                                     Policy(Mode.REVIEW, wt, host=repo.host, plugins=dirs, mcp=mcp, subagents=subagents),
                                     model=repo.model, raw_path=str(path), note=lambda m: util.progress(f"  {repo.name}#{n}: {m}"))
        res = run_parts(repo, pr, info, me, agents, run, wt, raw) if info.get("parts") else run(prompt(repo, pr, info, me, agents), raw)
    except Exception as e:  # один упавший PR не роняет остальные
        util.progress(f"✗ {repo.name}#{n}: {e}")
        r.status, r.error = "failed", str(e)
        lines.append(_t("**Ревью упало:** {}", e))
        return r
    finally:
        gitws.remove(repo, wt, ref)
        gitws.sh("git", "update-ref", "-d", f"{ref}-base", cwd=repo.path)
    util.progress(_t("◀ {}#{} готово, ${:.2f}", repo.name, n, res.cost) + (_t(", субагентов {}", len(res.subagents)) if res.subagents else ""))
    r.cost_usd, r.subagents, r.denied, r.tool_errors = res.cost, list(res.subagents), list(res.denied), list(res.errors)
    lines += [_t("_Не подключено: {}_", '; '.join(problems)), ""] if problems else []
    if res.error:
        r.status, r.error = "engine_error", res.error[:500]
        lines += [_t("**Движок вернул ошибку:** {}", res.error[:500]), "", _t("Поток: {}", util.file_link(raw))]
        return r
    parsed = blocks.parse(res.text)
    out = Outcome()
    publish(repo, n, parsed, out, dry)
    r.findings = findings([i for i in parsed.inline if i.pr == n], [x for x in parsed.notes if x[0] == n])
    r.operations = [Operation(w, s, d) for w, s, d in out.ops]
    r.unposted = [what for what, _ in out.unposted]
    lines += [util.linkify(parsed.text.strip(), repo.name), "", _t("| Операция | Статус | Результат |"), "|---|---|---|"]
    lines += [f"| {w} | {_t(STATUS[s])} | {d.replace('|', '/')} |" for w, s, d in out.ops] or [_t("| — | — | записей не было |")]
    if res.subagents:
        lines += ["", _t("Субагенты ({} из {}): ", len(res.subagents), repo.subagents) + ", ".join(f"`{x}`" for x in res.subagents)]
    if res.errors:
        lines += ["", _t("Ошибки инструментов (ревью могло опираться на неполные данные):")] + [f"- `{e}`" for e in res.errors[:15]]
    if res.denied:
        lines += ["", _t("Отказы в правах (если ревью чего-то не хватило — смотри здесь):")] + [f"- `{d[:160]}`" for d in res.denied[:10]]
    lines += held_files(repo, n, out, stamp)
    for what, text in out.unposted:
        lines += ["", _t("<details><summary>Не опубликовано: {}</summary>", what), "", text.strip(), "", "</details>"]
    lines.append(_t("\nСтоимость: ${:.2f}. Поток: {}", res.cost, util.file_link(raw)))
    # общий комментарий не ушёл — в PR ревью нет (строки без него придержаны): head не считается проверенным,
    # следующий прогон проверит снова
    r.verdict, r._answered = verdict(parsed.text), bool(parsed.text.strip()) and not out.comment_failed
    r._unread = unread_files(parsed.unread.get(n), info.get("patches", {}))
    before = (prev or {}).get("unread") if (prev or {}).get("head") == r.head else None
    r._stuck = bool(before and r._unread and set(r._unread) >= set(before))
    if r._stuck:
        lines += ["", _t("Не дочитано ({}), и повторное ревью не дочитало ничего из прошлого списка — сам этот head "
                         "больше не берётся. Проверь эти файлы сам или разбей PR; повторить: `pullwarden review {}`. Файлы: ",
                         len(r._unread), f"{repo.name}#{n}") + ", ".join(f"`{x}`" for x in r._unread)]
    elif r._unread:
        lines += ["", _t("Не дочитано ({}), следующий прогон дочитает: ", len(r._unread)) + ", ".join(f"`{x}`" for x in r._unread)]
    return r


def summary(results: list[Review]) -> list[str]:
    """Итог сверху отчёта: счётчик и кого слить, кто ждёт, кому доработки."""
    emoji = {"merge": "✅", "wait": "⏳", "block": "❌", "none": ""}
    by = {"✅": [], "⏳": [], "❌": [], "": []}
    for r in results:
        v = emoji[r.verdict]
        by[v].append(util.pr_link(r.repo, r.number) + (f" ({r.author})" if v == "❌" and r.author else ""))
    jobs = results
    if not jobs:
        return []
    out = [_t("**Проверено {} PR: ✅ готово {}, ⏳ ждут {}, ❌ с доработками {}", len(jobs), len(by['✅']), len(by['⏳']), len(by['❌']))
           + (_t(", без вердикта {}", len(by[''])) if by[""] else "") + ".**",
           _t("**Слей:** {}", ', '.join(by['✅']) or _t("нечего"))]
    out += [_t("**Ждут:** {}", ', '.join(by['⏳']))] if by["⏳"] else []
    out += [_t("**Доработки:** {}", ', '.join(by['❌']))] if by["❌"] else []
    out += [_t("**Без вердикта (упало или модель не вывела):** {}", ', '.join(by['']))] if by[""] else []
    return out + [""]


def run(repos: list[Repo], prs: dict[str, list[int]] | None, dry: bool, stamp: str = "", if_new: bool = False) -> ReviewRun:
    """prs: {репо: [номера]} — ревьюить ровно эти, без правила «новые коммиты»; None — отбор по расписанию.
    if_new — и явные PR пропускать по тем же правилам, что отбор (draft, лейблы, этот head уже проверен), но без лимита.
    Отчёт пишется и при падении посреди прогона: опубликованное в готовых PR в нём остаётся."""
    stamp = stamp or datetime.now().strftime("%Y-%m-%d-%H%M%S")
    result = ReviewRun(report=state_dir("reports") / f"review-{stamp}.md")
    header: list[str] = []
    jobs, order = [], {}
    try:
        me, seen = github.me(), load_seen()
        for repo in repos:
            if prs is not None and repo.name not in prs:
                continue
            if prs is not None:
                take, skip = github.prs_by_number(repo.name, prs[repo.name]), []
                if if_new:
                    skip = [w for w in (skip_reason(repo, p, me, seen) for p in take) if w]
                    take = [p for p in take if p["number"] not in {w.number for w in skip}]
            else:
                take, skip = candidates(repo, github.open_prs(repo.name, repo.label, state_dir("cache")), me, seen)
            result.skipped += skip
            util.progress(_t("{}: в ревью {}, пропущено {}", repo.name, len(take), len(skip)))
            header.append(_t("- {}: в ревью {}", repo.name, ', '.join(f"[#{p['number']}]({util.GH}/{repo.name}/pull/{p['number']})" for p in take) or _t("нет"))
                          + (_t("; пропущены: {}", '; '.join(w.detail for w in skip)) if skip else ""))
            jobs += [(repo, p) for p in take]
        order.update({(repo.name, p["number"]): i for i, (repo, p) in enumerate(jobs)})
        lock = threading.Lock()

        def job(j):
            r = review_one(j[0], j[1], dry, stamp, me, seen.get(f"{j[0].name}#{j[1]['number']}"))
            with lock:  # запись сразу за публикацией: оборванный прогон не оплатит этот PR повторно
                result.reviews.append(r)
                if not dry and r._answered:  # сухой прогон ничего не опубликовал — head не считается проверенным
                    mark_seen({f"{r.repo}#{r.number}": {"head": r.head, "unread": r._unread} | ({"stuck": True} if r._stuck else {})})
        with ThreadPoolExecutor(max_workers=PARALLEL) as ex:
            for _ in ex.map(job, jobs):  # map при исключении снимает ещё не начатые PR
                pass
    except BaseException as e:
        e.partial = result  # guarded положит сделанное в JSON-итог: часть PR уже опубликована
        raise
    finally:
        result.reviews.sort(key=lambda r: order.get((r.repo, r.number), 0))
        result.report.parent.mkdir(parents=True, exist_ok=True)
        result.report.write_text(_t("# Ревью {}{}\n\n", stamp, _t(" (сухой режим)") if dry else '')
                                 + "\n".join(summary(result.reviews) + header) + "\n\n"
                                 + "\n\n".join("\n".join(r._lines) for r in result.reviews) + "\n", encoding="utf-8")
    return result

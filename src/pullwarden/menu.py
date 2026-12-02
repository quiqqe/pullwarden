"""Меню в консоли: запуск и все настройки стрелками, выбор PR пробелом. Запуск: `pullwarden` без аргументов или `pullwarden menu`.

curses — в стандартной библиотеке на macOS и Linux; на Windows его даёт пакет windows-curses (ставится вместе с pullwarden).
Настройки пишутся в config.toml сразу, построчно (tomledit): меняется только значение, комментарии остаются; перед
записью новый текст проверяется тем же загрузчиком, что и при запуске, — сломанный конфиг не сохраняется.
Списки (лейблы, люди, файлы правил) подтягиваются из GitHub и клона; в каждом можно вписать своё значение.
"""
import curses
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path

from . import config, github, hostenv, skills, tomledit

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ACTIONS = [
    ("Полный прогон сейчас (ревью, трекер, сводка)", ["morning", "--open"]),
    ("Выбрать PR и проверить", "pick-review"),
    ("Выбрать PR и решить комментарии", "pick-fix"),
    ("Выбрать PR и решить комментарии (сухой режим)", "pick-fix-dry"),
    ("Смотреть ход прогона", ["watch"]),
    ("Открыть последний отчёт", ["report"]),
    ("Показать промпт сводки", ["prompt", "summary"]),
    ("Проверить окружение", ["doctor"]),
    ("Поставить расписание", ["schedule", "install"]),
    ("Снять расписание", ["schedule", "remove"]),
]
RULE_FILES = ["CLAUDE.md", "AGENTS.md", "GEMINI.md", ".cursorrules", "CONTRIBUTING.md", ".github/copilot-instructions.md"]
STATUS_KEYS = [("active", "в работе"), ("in_review", "на ревью"), ("ready_to_merge", "готовы к слитию"),
               ("done", "готово"), ("cancelled", "отменены")]
FIELD_KEYS = [("estimate", "оценка"), ("spent", "фактическое время"), ("returns", "возвраты с ревью"),
              ("cycle_time", "cycle time"), ("review_time", "время на ревью")]
_cache: dict = {}


def _gh_lines(*args: str) -> list[str]:
    """Строки ответа gh; нет gh, сети или прав — пустой список: значение всё равно можно вписать руками."""
    if args not in _cache:
        try:
            _cache[args] = [x for x in dict.fromkeys(github.gh(*args).splitlines()) if x]
        except (github.GhError, OSError):
            _cache[args] = []
    return _cache[args]


def repo_labels(cfg, r) -> list[str]:
    return _gh_lines("label", "list", "--repo", r.name, "--limit", "500", "--json", "name", "--jq", ".[].name")


def people(cfg, r) -> list[str]:
    """Авторы и ревьюеры последних PR во всех репозиториях конфига, самые активные первыми."""
    seen = Counter()
    for repo in cfg.repos:
        key = ("pr", "list", "--repo", repo.name, "--state", "all", "--limit", "200", "--json", "author,latestReviews",
               "--jq", ".[] | (.author.login, .latestReviews[].author.login)")
        if key not in _cache:
            try:
                _cache[key] = [x for x in github.gh(*key).splitlines() if x]
            except (github.GhError, OSError):
                _cache[key] = []
        seen.update(_cache[key])
    return [login for login, _ in seen.most_common()]


def me_first(cfg, r) -> list[str]:
    me = _gh_lines("api", "user", "--jq", ".login")
    return me + [x for x in people(cfg, r) if x not in me]


def models(cfg, r) -> list[str]:
    """Модели под движок, без списка в коде: новая модель появляется сама. claude — псевдонимы Claude Code (opus — всегда
    последний Opus) и версии Anthropic из открытого каталога models.dev (его же берёт OpenCode), новые первыми;
    opencode — `opencode models`; codex — `codex debug models`. "" — модель движка по умолчанию; нет сети — вписать руками."""
    key = ("models", r.engine)
    if key not in _cache:
        found = {"claude": lambda: ["opus", "sonnet", "haiku"] + anthropic_models(), "codex": codex_models}.get(r.engine, opencode_models)
        _cache[key] = [""] + found()
    return _cache[key]


def anthropic_models() -> list[str]:
    import urllib.request
    try:
        # стандартный заголовок urllib сайт режет (403)
        req = urllib.request.Request("https://models.dev/api.json", headers={"User-Agent": "pullwarden"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            found = json.load(resp)["anthropic"]["models"]
    except (OSError, ValueError, KeyError):
        return []
    return [k for k, v in sorted(found.items(), key=lambda kv: kv[1].get("release_date") or "", reverse=True)]


def codex_models() -> list[str]:
    """Каталог самого Codex (`codex debug models`): только видимые в его выборе модели."""
    try:
        out = subprocess.run(["codex", "debug", "models"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        return [m["slug"] for m in json.loads(out.stdout).get("models", []) if m.get("slug") and m.get("visibility") == "list"]
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return []


def opencode_models() -> list[str]:
    try:
        out = subprocess.run(["opencode", "models"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [x.strip() for x in out.stdout.splitlines() if "/" in x]


def rule_files(cfg, r) -> list[str]:
    root = Path(r.path)
    return [f for f in RULE_FILES if (root / f).is_file()] + sorted(
        str(p.relative_to(root)) for p in root.glob(".cursor/rules/*") if p.is_file())


def tracker_servers(cfg) -> list[str]:
    """MCP-серверы, которые видит движок первого репозитория в каталоге его клона: глобальный сервер другого проекта
    сюда не попадёт, local перекрывает глобальный с тем же именем."""
    if not cfg.repos:
        return []
    r = cfg.repos[0]
    return [""] + list(hostenv.servers(r.engine, r.path))


def skill_options(r) -> list[str]:
    home = str(Path.home())
    return skills.BUILTIN_REVIEW + [d.replace(home, "~", 1) for d in hostenv.skill_dirs(r.path)]


def all_statuses(cfg, r) -> list[str]:
    return list(dict.fromkeys(s for v in cfg.tracker.statuses.values() if isinstance(v, list) for s in v))


# (подпись, секция, ключ, вид). Виды: bool, int, str, path, cmd, time, people,
# ("choice", варианты) — по кругу; ("pick", варианты) — один из списка; ("multi", варианты) — галочки.
GLOBAL = [
    ("Время запуска по расписанию", "schedule", "time", "time"),
    ("Дни запуска", "schedule", "days", ("multi", lambda cfg, r: DAYS)),
    ("День недельных метрик", "schedule", "weekly_day", ("choice", lambda cfg, r: DAYS)),
]
TEAM = [
    ("я (логин GitHub)", "team", "me", ("pick", me_first)),
    ("старший", "team", "senior", ("pick", people)),
    ("разработчики", "team", "devs", ("multi", people)),
    ("боты (не считаются в метриках)", "team", "bots", ("multi", people)),
    ("логины в трекере и имена", "team", "people", "people"),
]
TRACKER = [("трекер задач", "tracker", "kind", ("choice", lambda cfg, r: list(config.TRACKERS)))]
TRACKER_ON = [
    ("сервер трекера (MCP из настроек движка)", "tracker", "server", ("pick", lambda cfg, r: tracker_servers(cfg))),
    ("проект", "tracker", "project", "str"),
    ("задача «застряла» через, дней", "tracker", "stuck_days", "int"),
    ("статусы и поля задач (необязательно)", "tracker", "statuses", "statusfields"),
]
TRACKER_MCP = [
    ("инструменты чтения", "tracker", "read_tools", ("multi", lambda cfg, r: list(hostenv.READ_PATTERNS))),
    ("файл инструкции для трекера", "tracker", "prompt_file", "path"),
]
PER_REPO = [
    ("репозиторий на GitHub (owner/name)", "name", "str"),
    ("локальный клон", "path", "path"),
    ("движок", "engine", ("choice", lambda cfg, r: list(config.ENGINES))),
    ("модель", "model", ("pick", models)),
    ("брать PR только с лейблом", "label", ("pick", lambda cfg, r: [""] + repo_labels(cfg, r))),
    ("лейблы-статусы PR", "status_labels", ("multi", repo_labels)),
    ("файлы правил для ревью", "rules", ("multi", rule_files)),
    ("писать в GitHub", "comment", "bool"),
    ("пропускать draft", "skip_drafts", "bool"),
    ("не брать PR с лейблами", "skip_labels", ("multi", lambda cfg, r: r.status_labels or repo_labels(cfg, r))),
    ("лимит PR за прогон", "max_prs", "int"),
    ("большой PR, строк", "big_pr_lines", "int"),
    ("лейбл при блокерах", "labels_on_blockers", ("pick", lambda cfg, r: [""] + (r.status_labels or repo_labels(cfg, r)))),
    ("лейбл, если можно мержить", "labels_on_merge_ok", ("pick", lambda cfg, r: [""] + (r.status_labels or repo_labels(cfg, r)))),
    ("маркер своих комментариев", "marker", "str"),
    ("как у меня на хосте (плагины, навыки, хуки, MCP)", "host", "bool"),
    ("плагины для ревью (Claude Code)", "plugins", "plugins"),
    ("субагентов на PR (0 — без них)", "subagents", "int0"),
    ("навыки ревью", "skills", ("multi", lambda cfg, r: skill_options(r))),
    ("навыки fix", "fix_skills", ("multi", lambda cfg, r: skill_options(r))),
    ("свой раздел «что проверить» (файл)", "review_prompt", "prompt"),
    ("дополнение к промпту ревью (файл)", "review_extra", "prompt"),
    ("дополнение к промпту fix (файл)", "fix_extra", "prompt"),
]


def shown(kind, value) -> str:
    if kind == "plugins":
        return ", ".join(v.split("@")[0] for v in value) if value else "— никаких"
    if kind == "prompt":
        return value or "— стандартный"
    if kind == "statusfields":
        n = sum(1 for k, _ in STATUS_KEYS if value[0].get(k)) + sum(1 for k, _ in FIELD_KEYS if value[1].get(k))
        return f"задано {n} из {len(STATUS_KEYS) + len(FIELD_KEYS)}" if n else "— не задано"
    if kind == "people":
        filled = [p for p in value if p.get("tracker") or p.get("name")]
        return f"{len(filled)} заполнено" if value else "— не задано"
    if kind == "cmd":
        return shlex.join(value) if value else "— не задано"
    if isinstance(kind, tuple) and kind[0] == "multi":
        return ", ".join(value) if value else "— никаких"
    if kind == "bool":
        return "[вкл]" if value else "[выкл]"
    if isinstance(kind, tuple) and kind[1] is models and not value:
        return "— по умолчанию"
    return str(value) if value not in ("", None) else "— не задано"


def write_checked(path: Path, text: str) -> None:
    """Через временный файл и проверку загрузчиком: прогон, читающий конфиг в этот момент, не увидит его пустым."""
    target = path.resolve()  # конфиг-симлинк (dotfiles) остаётся симлинком: пишем в настоящий файл
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        config.load(Path(tmp), need_repos=False)
    except (ValueError, FileNotFoundError):
        os.unlink(tmp)
        raise
    if target.exists():
        os.chmod(tmp, target.stat().st_mode & 0o777)  # права файла — как были (mkstemp дал бы 600)
    os.replace(tmp, target)


def save(cfg: config.Config, section: str, key: str, value, index: int) -> None:
    write_checked(cfg.path, tomledit.set_value(cfg.path.resolve().read_text(encoding="utf-8"), section, key, value, index))


def status(stdscr, text: str) -> None:
    h, w = stdscr.getmaxyx()
    stdscr.move(h - 1, 0)
    stdscr.clrtoeol()
    stdscr.addstr(h - 1, 0, (" " + text)[:w - 1], curses.A_DIM)
    stdscr.refresh()


RU = dict(zip("йцукенгшщзхъфывапролджэячсмитьбюЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ",
              "qwertyuiop[]asdfghjkl;'zxcvbnm,.QWERTYUIOP[]ASDFGHJKL;'ZXCVBNM,."))


def read_key(stdscr) -> int:
    """Клавиша как код: русская раскладка даёт ту же клавишу, что латинская (й — q, о — j): q, j/k, a работают в обеих."""
    ch = stdscr.get_wch()
    if isinstance(ch, str):
        return ord(RU.get(ch, ch)) if len(ch) == 1 else 0
    return ch


def ask(stdscr, prompt: str, initial: str) -> str | None:
    """Строка ввода с текущим значением. Оно выделено: печать заменяет его целиком; ←/→, Home/End — курсор,
    Backspace/Delete — стереть символ; Enter — готово (пусто — очистить), Esc — выйти без изменений (None)."""
    curses.set_escdelay(25)  # одиночный Esc — отмена; по умолчанию curses ждёт секунду, не начало ли это стрелки
    buf, fresh = list(initial), bool(initial)
    pos = len(buf)
    curses.curs_set(1)
    try:
        while True:
            h, w = stdscr.getmaxyx()
            label = f"{prompt} (Enter — готово, Esc — отмена): "
            stdscr.move(h - 1, 0)
            stdscr.clrtoeol()
            stdscr.addstr(h - 1, 0, label[:w - 1], curses.A_BOLD)
            x = min(len(label), w - 2)
            room = max(1, w - 2 - x)
            start = max(0, pos - room + 1)  # длинное значение прокручивается за курсором
            stdscr.addstr(h - 1, x, "".join(buf[start:start + room]), curses.A_REVERSE if fresh else 0)
            stdscr.move(h - 1, min(x + pos - start, w - 2))
            ch = stdscr.get_wch()
            if ch == "\x1b":
                return None
            if ch in ("\n", "\r", curses.KEY_ENTER):
                return "".join(buf).strip()
            if fresh and ch in (curses.KEY_BACKSPACE, "\x7f", "\b", curses.KEY_DC):
                buf, pos = [], 0
            elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                if pos:
                    del buf[pos - 1]
                    pos -= 1
            elif ch == curses.KEY_DC:
                del buf[pos:pos + 1]
            elif ch == curses.KEY_LEFT:
                pos = max(0, pos - 1)
            elif ch == curses.KEY_RIGHT:
                pos = min(len(buf), pos + 1)
            elif ch in (curses.KEY_HOME, "\x01"):
                pos = 0
            elif ch in (curses.KEY_END, "\x05"):
                pos = len(buf)
            elif ch == "\x15":  # Ctrl+U — стереть всё
                buf, pos = [], 0
            elif isinstance(ch, str) and ch.isprintable():
                if fresh:
                    buf, pos = [], 0
                buf.insert(pos, ch)
                pos += 1
            else:
                continue
            fresh = False
    finally:
        curses.curs_set(0)

OWN = "+ вписать своё…"


def checklist(stdscr, title: str, options: list[str], chosen: list[str], single: bool = False,
              manual: bool = True, empty: str = "— пусто") -> list[str] | None:
    """Галочки (пробел — отметить, Enter — сохранить) или один из списка (single: Enter — выбрать). q — отмена.
    Последняя строка — вписать своё значение: варианты из GitHub могут не загрузиться или быть неполными."""
    opts = list(dict.fromkeys(options + [x for x in chosen if x not in options]))  # значение вне списка не теряется
    sel, cur = set(chosen), 0
    while True:
        rows = opts + ([OWN] if manual else [])
        if not rows:
            return None
        cur = min(cur, len(rows) - 1)
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        hint = "Enter — выбрать" if single else "пробел — отметить, Enter — сохранить"
        stdscr.addstr(0, 0, f" {title}: {hint}, q/Esc — выйти без изменений"[:w - 1], curses.A_BOLD)
        top = max(0, cur - (h - 3))
        for y, i in enumerate(range(top, min(len(rows), top + h - 2)), start=1):
            item = rows[i]
            if item == OWN and i == len(opts):
                line = f"     {OWN}"
            elif single:
                line = f" {'●' if item in sel else ' '}  {item or empty}"
            else:
                line = f" [{'x' if item in sel else ' '}] {item}"
            stdscr.addstr(y, 0, line[:w - 1], curses.A_REVERSE if i == cur else 0)
        key = read_key(stdscr)
        if key in (curses.KEY_UP, ord("k")):
            cur = (cur - 1) % len(rows)
        elif key in (curses.KEY_DOWN, ord("j")):
            cur = (cur + 1) % len(rows)
        elif key in (10, 13, curses.KEY_ENTER, ord(" ")) and manual and cur == len(opts):
            s = ask(stdscr, "значение", "")
            if s:
                if s not in opts:
                    opts.append(s)
                if single:
                    return [s]
                sel.add(s)
                cur = opts.index(s)
        elif single and key in (10, 13, curses.KEY_ENTER, ord(" ")):
            return [rows[cur]]
        elif key == ord(" "):
            sel ^= {rows[cur]}
        elif key in (10, 13, curses.KEY_ENTER):
            return [x for x in opts if x in sel]
        elif key in (ord("q"), 27):
            return None


def edit_people(stdscr, cfg: config.Config):
    """Каждому из команды — логин в трекере и имя: в сводке один человек — одна строка."""
    t = cfg.team
    by = {p.get("github"): dict(p) for p in t.people if p.get("github")}
    logins = [x for x in dict.fromkeys([t.me, t.senior, *t.devs, *by]) if x]
    if not logins:
        return None, "сначала выбери себя, старшего и разработчиков"
    cur = 0
    while True:
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        stdscr.addstr(0, 0, " логины в трекере и имена: Enter — изменить, q/Esc — выйти"[:w - 1], curses.A_BOLD)
        for y, login in enumerate(logins[:h - 2], start=1):
            p = by.get(login, {})
            line = f" {login:<20} трекер: {p.get('tracker') or '—':<20} имя: {p.get('name') or '—'}"
            stdscr.addstr(y, 0, line[:w - 1], curses.A_REVERSE if y - 1 == cur else 0)
        key = read_key(stdscr)
        if key in (curses.KEY_UP, ord("k")):
            cur = (cur - 1) % len(logins)
        elif key in (curses.KEY_DOWN, ord("j")):
            cur = (cur + 1) % len(logins)
        elif key in (10, 13, curses.KEY_ENTER, ord(" ")):
            p = by.setdefault(logins[cur], {"github": logins[cur], "tracker": "", "name": ""})
            for field, title in (("tracker", "логин в трекере"), ("name", "имя")):
                got = ask(stdscr, f"{logins[cur]}: {title}", p.get(field, ""))
                if got is None:  # Esc — это поле и следующее не трогаем
                    break
                p[field] = got
        elif key in (ord("q"), 27):
            return [{"github": x, "tracker": by[x].get("tracker", ""), "name": by[x].get("name", "")}
                    for x in logins if x in by], None


def pick_opencode_model(stdscr, opts: list[str], value: str):
    """OpenCode: сначала провайдер, потом его модель — сотни моделей одним списком не выбрать."""
    providers = list(dict.fromkeys(m.split("/", 1)[0] for m in opts if m))
    got = checklist(stdscr, "провайдер", [""] + providers, [value.split("/", 1)[0] if value else ""], single=True,
                    empty="— модель по умолчанию")
    if got is None:
        return None, "отменено"
    if not got[0]:
        return "", None
    prefix = got[0] + "/"
    got = checklist(stdscr, f"модель {got[0]}", [m for m in opts if m.startswith(prefix)], [value] if value else [], single=True)
    if got is None:
        return None, "отменено"
    return (got[0] if "/" in got[0] else prefix + got[0]), None  # вписанное без провайдера — к выбранному провайдеру


def change(stdscr, cfg, repo, kind, value, key: str = ""):
    """Новое значение или (None, причина)."""
    if kind == "bool":
        return (not value), None
    if kind == "people":
        return edit_people(stdscr, cfg)
    if kind == "plugins":
        return edit_plugins(stdscr, repo, value)
    if kind == "prompt":
        return edit_prompt(stdscr, repo, value, key)
    if kind == "statusfields":
        return edit_status_fields(stdscr, cfg)
    if isinstance(kind, tuple):
        status(stdscr, "загружаю варианты…")
        opts = kind[1](cfg, repo)
        if kind[0] == "choice":
            return opts[(opts.index(value) + 1) % len(opts) if value in opts else 0], None
        if kind[1] is models and repo.engine == "opencode":
            return pick_opencode_model(stdscr, opts, value)
        single = kind[0] == "pick"
        got = checklist(stdscr, "выбор", opts, ([value] if value else [""]) if single else list(value or []), single=single,
                        empty="— по умолчанию" if kind[1] is models else "— пусто")
        if got is None:
            return None, "отменено"
        return (got[0] if single else got), None
    if kind == "cmd":
        try:
            s = ask(stdscr, "команда", shlex.join(value or []))
            return (None, "отменено") if s is None else (shlex.split(s), None)
        except ValueError as e:
            return None, f"не разобрать команду: {e}"
    s = ask(stdscr, "новое значение", str(value or ""))
    if s is None:
        return None, "отменено"
    if kind == "int":
        if not (s.isdigit() and int(s) > 0):
            return None, f"нужно целое больше нуля, а не «{s}»"
        return int(s), None
    if kind == "int0":
        if not s.isdigit():
            return None, f"нужно целое 0 или больше, а не «{s}»"
        return int(s), None
    if kind == "time":
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
        if s and not (m and int(m.group(1)) < 24 and int(m.group(2)) < 60):
            return None, f"нужно ЧЧ:ММ, а не «{s}»"
        return (f"{int(m.group(1)):02d}:{m.group(2)}" if s else ""), None
    if kind == "path" and s and not Path(s).expanduser().exists():
        return None, f"нет такого пути: {s}"
    return s, None


SCOPES = [("local", "только у меня и только в этом проекте"), ("project", "в репозитории — у всей команды после коммита"),
          ("user", "у меня во всех проектах")]


def edit_plugins(stdscr, repo, value):
    """Плагины Claude Code для ревью: установленные и рекомендованные. Отмеченный неустановленный ставится штатно
    (`claude plugin install`) в выбранную область — после явного выбора области, это и есть подтверждение."""
    if repo.engine != "claude":
        return None, "плагины есть только у движка claude; у opencode работают навыки"
    status(stdscr, "загружаю плагины…")
    found = {p.id: p for p in hostenv.plugins(repo.path)}
    label = {pid: f"{pid}  [{p.scope or 'не установлен'}]{'  ' + p.note if p.note else ''}" for pid, p in found.items()}
    got = checklist(stdscr, "плагины для ревью", list(label.values()), [label.get(v, v) for v in value])
    if got is None:
        return None, "отменено"
    ids = [g.split("  [", 1)[0] for g in got]
    for pid in ids:
        if found.get(pid) and found[pid].path:
            continue
        where = checklist(stdscr, f"{pid} не установлен — поставить куда (Esc — не ставить)",
                          [f"{k} — {t}" for k, t in SCOPES], [], single=True, manual=False)
        if where is None:
            return None, f"{pid} не установлен — ничего не изменено"
        status(stdscr, f"ставлю {pid}…")
        try:
            hostenv.install(pid, where[0].split(" ", 1)[0], repo.path)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            return None, f"{pid} не установился: {e}"
    return ids, None


def prompt_template(key: str) -> str:
    if key == "review_prompt":
        text = files("pullwarden").joinpath("prompts/review.md").read_text(encoding="utf-8")
        check = text.split("## Что проверить\n", 1)[1].split("## Что вывести\n", 1)[0]
        return ("Свой раздел «что проверить»: заменяет стандартный ниже. Формат ответа (блоки комментариев, вердикт)\n"
                "pullwarden допишет сам — его здесь не нужно.\n\n" + check.replace("`{head_ref}`", "ветке PR").strip() + "\n")
    what = "ревью" if key == "review_extra" else "решения комментариев"
    return f"Дополнение к промпту {what}: правила и акценты команды, что игнорировать. Пиши обычным текстом.\n"


def edit_prompt(stdscr, repo, value, key: str):
    """Путь к файлу промпта; файла нет — создаётся шаблон и открывается в $EDITOR. Пусто — стандартный."""
    default = str(config.config_path().parent / f"{repo.name.replace('/', '_')}-{key}.md").replace(str(Path.home()), "~", 1)
    s = ask(stdscr, "файл (нет — создам шаблон; пусто — стандартный)", value or default)
    if s is None:
        return None, "отменено"
    if s:
        p = Path(s).expanduser()
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(prompt_template(key), encoding="utf-8")
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
        if editor:
            curses.endwin()
            subprocess.run([*shlex.split(editor), str(p)])
            stdscr.refresh()
    return s, None


def edit_status_fields(stdscr, cfg):
    """Статусы задач и поля для метрик — необязательные: не задано — эта проверка сводки пропускается."""
    st, fl = dict(cfg.tracker.statuses), dict(cfg.tracker.fields)
    rows = [("s", k, f"статусы «{t}»") for k, t in STATUS_KEYS] + [("f", k, f"поле «{t}»") for k, t in FIELD_KEYS]
    cur = 0
    while True:
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        stdscr.addstr(0, 0, " статусы и поля (необязательно): Enter — изменить, q/Esc — сохранить и выйти"[:w - 1], curses.A_BOLD)
        for y, (typ, k, title) in enumerate(rows[:h - 2], start=1):
            v = (", ".join(st.get(k) or []) or "—") if typ == "s" else (fl.get(k) or "—")
            stdscr.addstr(y, 0, f" {title:<34} {v}"[:w - 1], curses.A_REVERSE if y - 1 == cur else 0)
        key = read_key(stdscr)
        if key in (curses.KEY_UP, ord("k")):
            cur = (cur - 1) % len(rows)
        elif key in (curses.KEY_DOWN, ord("j")):
            cur = (cur + 1) % len(rows)
        elif key in (10, 13, curses.KEY_ENTER, ord(" ")):
            typ, k, title = rows[cur]
            if typ == "s":
                known = list(dict.fromkeys(x for v in st.values() for x in v))
                got = checklist(stdscr, title, known, list(st.get(k) or []))
                if got is not None:
                    st[k] = got
            else:
                got = ask(stdscr, title, fl.get(k, ""))
                if got is not None:
                    fl[k] = got
        elif key in (ord("q"), 27):
            return (st, fl), None


def git_out(*args: str) -> str:
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def add_repo(stdscr, cfg: config.Config) -> str:
    """Репозиторий по пути к клону: owner/name берётся из origin, его можно поправить."""
    path = ask(stdscr, "путь к локальному клону", git_out("rev-parse", "--show-toplevel"))
    if path is None:
        return "отменено"
    root = Path(path).expanduser()
    if not path or not (root / ".git").exists():
        return f"не git-клон: «{path}»"
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", git_out("-C", str(root), "remote", "get-url", "origin"))
    name = ask(stdscr, "репозиторий на GitHub (owner/name)", m.group(1) if m else "")
    if name is None:
        return "отменено"
    if name in [r.name for r in cfg.repos]:
        return f"{name} уже есть"
    rules = [f for f in RULE_FILES if (root / f).is_file()]
    block = (f"\n[[repo]]\nname = {tomledit.dump(name)}\npath = {tomledit.dump(path)}\n"
             f"rules = {tomledit.dump(rules)}\n")
    write_checked(cfg.path, cfg.path.resolve().read_text(encoding="utf-8").rstrip("\n") + "\n" + block)
    return f"добавлен {name} — ниже его настройки"


def current_value(cfg: config.Config, data: tuple):
    """Значение настройки после загрузки конфига — с умолчаниями, а не только то, что написано в файле."""
    sec, key, kind, idx, repo = data
    obj = repo if repo else {"schedule": cfg.schedule, "tracker": cfg.tracker, "team": cfg.team}[sec]
    if kind == "statusfields":
        return obj.statuses, obj.fields
    if key.startswith(("statuses.", "fields.")):
        group, sub = key.split(".", 1)
        return getattr(obj, group).get(sub, [] if group == "statuses" else "")
    return getattr(obj, key)


def rows_for(cfg: config.Config) -> list[tuple]:
    rows = [("head", "Запуск", None)] + [("act", t, a) for t, a in ACTIONS]
    rows.append(("head", "Расписание", None))
    rows += [("set", t, (sec, key, kind, -1, None)) for t, sec, key, kind in GLOBAL]
    rows.append(("head", "Команда (для сводки и метрик)", None))
    rows += [("set", t, (sec, key, kind, -1, None)) for t, sec, key, kind in TEAM]
    rows.append(("head", "Трекер задач", None))
    tracker = TRACKER + (TRACKER_ON if cfg.tracker.kind != "none" else []) + (TRACKER_MCP if cfg.tracker.kind == "mcp" else [])
    rows += [("set", t, (sec, key, kind, -1, None)) for t, sec, key, kind in tracker]
    for i, r in enumerate(cfg.repos):
        rows.append(("head", f"Репозиторий {r.name}", None))
        rows += [("set", t, ("repo", key, kind, i, r)) for t, key, kind in PER_REPO]
        rows.append(("act", "удалить этот репозиторий из конфига", ("del-repo", i)))
    rows.append(("head", "Репозитории", None))
    rows.append(("act", "Добавить репозиторий", ("add-repo",)))
    return rows


def menu(stdscr):
    curses.set_escdelay(25)
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_GREEN, -1)
    curses.init_pair(3, curses.COLOR_RED, -1)
    cur, top, msg, err = 0, 0, "", False
    while True:
        cfg = config.load(need_repos=False)
        if not cfg.repos and not msg:
            msg = "репозиториев нет — «Добавить репозиторий» в конце меню"
        rows = rows_for(cfg)
        pick = [i for i, r in enumerate(rows) if r[0] != "head"]
        cur = min(cur, len(pick) - 1)
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        if h < 4 or w < 20:
            stdscr.addstr(0, 0, "окно мало"[:max(0, w - 1)])
            if read_key(stdscr) == ord("q"):
                return None
            continue
        stdscr.addstr(0, 0, " pullwarden — ↑↓ выбор, Enter/пробел изменить или запустить, q выход"[:w - 1], curses.A_BOLD)
        visible, sel = h - 2, pick[cur]
        if cur == 0:
            top = 0
        elif sel < top:
            top = sel
        elif sel >= top + visible:
            top = sel - visible + 1
        for y, (i, (typ, title, data)) in enumerate(list(enumerate(rows))[top:top + visible], start=1):
            if typ == "head":
                stdscr.addstr(y, 0, (f" ── {title} " + "─" * max(0, 40 - len(title)))[:w - 1], curses.color_pair(1))
                continue
            line = f"   {title}"
            if typ == "set":
                line = f"{line:<46}{shown(data[2], current_value(cfg, data))}"
            stdscr.addstr(y, 0, line[:w - 1], curses.A_REVERSE if i == sel else 0)
        if msg:
            stdscr.addstr(h - 1, 0, (" " + msg)[:w - 1], curses.color_pair(3 if err else 2))
        key = read_key(stdscr)
        msg, err = "", False
        if key in (curses.KEY_UP, ord("k")):
            cur = (cur - 1) % len(pick)
        elif key in (curses.KEY_DOWN, ord("j")):
            cur = (cur + 1) % len(pick)
        elif key == ord("q"):  # не Esc: нераспознанная последовательность клавиш приходит как Esc
            return None
        elif key in (10, 13, curses.KEY_ENTER, ord(" ")):
            typ, title, data = rows[sel]
            try:
                if typ == "act" and isinstance(data, tuple) and data[0] == "add-repo":
                    msg = add_repo(stdscr, cfg)
                    err = not msg.startswith(("добавлен", "отменено"))
                    continue
                if typ == "act" and isinstance(data, tuple) and data[0] == "del-repo":
                    name = cfg.repos[data[1]].name
                    if (ask(stdscr, f"удалить {name} из конфига? да/нет", "нет") or "").lower() not in ("да", "y", "yes"):
                        msg = "не удалено"
                        continue
                    text = tomledit.remove_table(cfg.path.resolve().read_text(encoding="utf-8"), "repo", data[1])
                    write_checked(cfg.path, text)
                    msg = f"{name} убран из конфига (клон не тронут)"
                    continue
                if typ == "act":
                    return data
                sec, key_, kind, idx, repo = data
                value, problem = change(stdscr, cfg, repo, kind, current_value(cfg, data), key_)
                if problem:
                    msg, err = problem, problem != "отменено"
                    continue
                if value == current_value(cfg, data):
                    msg = "без изменений"
                    continue
                if kind == "statusfields":
                    save(cfg, "tracker", "statuses", value[0], -1)
                    save(config.load(need_repos=False), "tracker", "fields", value[1], -1)
                    msg = f"сохранено: {title} → {shown(kind, value)}"
                    continue
                save(cfg, sec, key_, value, idx)
                msg = f"сохранено: {title} → {shown(kind, value)}"
                if sec == "schedule" and key_ in ("time", "days"):
                    msg, err = apply_schedule(msg)
            except (ValueError, KeyError, OSError, TypeError) as e:
                msg, err = f"не сохранено: {e}", True


def apply_schedule(msg: str) -> tuple[str, bool]:
    """Новое время сразу применяется — но только к уже стоящему расписанию (ставить его без спроса нельзя) и не во
    время прогона (переустановка задачи его оборвала бы)."""
    from . import schedule, util
    from .review import state_dir
    if not schedule.installed():
        return msg + "; расписание не стоит — «Поставить расписание», когда понадобится", False
    if util.running(state_dir("reports").parent / "run.lock"):
        return msg + "; идёт прогон — расписание обновится после «Поставить расписание»", True
    r = subprocess.run([sys.executable, "-m", "pullwarden", "schedule", "install"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (r.stdout or r.stderr).strip().splitlines()
    return msg + "; " + (out[-1] if out else "расписание обновлено"), r.returncode != 0


def age(iso: str) -> str:
    return f"{(datetime.now(timezone.utc) - datetime.fromisoformat(iso.replace('Z', '+00:00'))).days}д"


def pick_prs(stdscr, repo: config.Repo, nodes: list[dict], me: str) -> list[int]:
    """Выбор PR: пробел — отметить, a — все/никого, Enter — запустить, q — выход."""
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_GREEN, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)
    from .review import _reviewed_at
    rows = []
    for p in sorted(nodes, key=lambda p: p["updatedAt"], reverse=True):
        names = [l["name"] for l in p["labels"]["nodes"]]
        status = ", ".join(x for x in names if x in repo.status_labels) or "—"
        other = ", ".join(x for x in names if x not in repo.status_labels and x != repo.label)
        head = (f" #{p['number']:<6}{'d' if p['isDraft'] else ' '} {((p.get('author') or {}).get('login') or 'ghost')[:14]:<14} "
                f"{age(p['updatedAt']):>4} {(_reviewed_at(p, me, repo.marker)[:10] or '—'):<10} ")
        rows.append((p["number"], head, f"{status[:16]:<16} ", f"{other[:14]:<14} {p['title']}", status != "—"))
    cur, top, chosen = 0, 0, set()
    while True:
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        stdscr.addstr(0, 0, f" {repo.name}: пробел — отметить, a — все, Enter — запустить, q — выход"[:w - 1], curses.A_BOLD)
        stdscr.addstr(1, 0, f" {'':3} {'PR':<7} {'автор':<14} {'обн.':>4} {'ревью':<10} {'СТАТУС':<16} {'лейблы':<14} заголовок"[:w - 1],
                      curses.color_pair(1))
        n = h - 3
        top = min(max(top, cur - n + 1), cur)
        for y, i in enumerate(range(top, min(len(rows), top + n)), start=2):
            mark = "[x]" if i in chosen else "[ ]"
            attr = curses.A_REVERSE if i == cur else (curses.color_pair(2) if i in chosen else 0)
            _, head, status, tail, has_status = rows[i]
            line = f" {mark}{head}"
            stdscr.addstr(y, 0, line[:w - 1], attr)
            if len(line) < w - 1:  # статус жёлтым: сразу видно, что берёшь «В процессе»
                stdscr.addstr(y, len(line), status[:w - 1 - len(line)],
                              attr | (curses.A_BOLD | curses.color_pair(3) if has_status and i != cur else 0))
            if len(line) + len(status) < w - 1:
                stdscr.addstr(y, len(line) + len(status), tail[:w - 1 - len(line) - len(status)], attr)
        stdscr.addstr(h - 1, 0, f" выбрано: {len(chosen)} из {len(rows)}"[:w - 1], curses.A_DIM)
        key = read_key(stdscr)
        if key in (curses.KEY_UP, ord("k")):
            cur = max(0, cur - 1)
        elif key in (curses.KEY_DOWN, ord("j")):
            cur = min(len(rows) - 1, cur + 1)
        elif key == ord(" ") and rows:
            chosen ^= {cur}
        elif key == ord("a"):
            chosen = set() if len(chosen) == len(rows) else set(range(len(rows)))
        elif key in (10, 13, curses.KEY_ENTER):
            return [rows[i][0] for i in sorted(chosen)]
        elif key in (ord("q"), 27):
            return []


def choose_repo(stdscr, cfg: config.Config):
    if len(cfg.repos) <= 1:
        return cfg.repos[0] if cfg.repos else None
    got = checklist(stdscr, "репозиторий", [r.name for r in cfg.repos], [], single=True, manual=False)
    return next((r for r in cfg.repos if got and r.name == got[0]), None)


def wait_child(args: list[str]) -> int:
    """Ctrl+C получает и дочерний pullwarden (общая группа) и сам доводит прогон до отчёта: ждём его, а не убиваем."""
    proc = subprocess.Popen([sys.executable, "-m", "pullwarden", *args])
    while True:
        try:
            return proc.wait()
        except KeyboardInterrupt:
            continue


def main() -> int:
    from .review import state_dir
    path = config.config_path()
    if not path.exists():  # первый запуск: конфиг без репозиториев, дальше всё настраивается здесь же
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(config.EXAMPLE_BASE, encoding="utf-8")
    while True:
        action = curses.wrapper(menu)
        if action is None:
            return 0
        if isinstance(action, list):
            from . import util
            from .review import state_dir
            if action[0] in ("morning",) and util.running(state_dir("reports").parent / "run.lock"):
                print("прогон уже идёт, показываю его ход")
                action = ["watch"]
            wait_child(action)
        else:
            cfg = config.load(need_repos=False)
            repo = curses.wrapper(choose_repo, cfg)
            if repo is None:
                print("репозиториев нет" if not cfg.repos else "не выбран")
                input("\nEnter — вернуться в меню")
                continue
            print("загружаю PR…", file=sys.stderr)
            try:
                nodes = github.open_prs(repo.name, repo.label, state_dir("cache"))
                nodes = [p for p in nodes if not (repo.skip_drafts and p["isDraft"])]
                me = github.me()
            except github.GhError as e:
                print(f"не удалось получить PR: {e}")
                input("\nEnter — вернуться в меню")
                continue
            picked = curses.wrapper(pick_prs, repo, nodes, me) if nodes else []
            if not picked:
                print("ничего не выбрано" if nodes else "открытых PR нет")
            else:
                cmd = "review" if action == "pick-review" else "fix"
                wait_child([cmd, "--repo", repo.name, "--open", "--prs", ",".join(map(str, picked))]
                           + (["--dry"] if action == "pick-fix-dry" else []))
        input("\nEnter — вернуться в меню")

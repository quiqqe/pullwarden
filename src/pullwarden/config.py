"""Конфиг pullwarden: TOML (tomllib из стандартной библиотеки), один файл на пользователя, несколько репозиториев.

Путь: $PULLWARDEN_CONFIG, иначе ~/.config/pullwarden/config.toml (на Windows — %APPDATA%/pullwarden/config.toml).
"""
import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ENGINES = ("claude", "opencode", "codex")
# подавления линтеров и статанализа: правка «тут ругается phpcs» не должна чиниться выключением проверки
FORBID_DEFAULT = (r"phpcs:", r"@codingStandardsIgnore", r"@phpstan-ignore", r"eslint-disable", r"@ts-ignore",
                  r"@ts-expect-error", r"# *noqa", r"# *type: *ignore", r"//\s*nolint")


@dataclass
class Repo:
    """Репозиторий, который pullwarden ревьюит и в котором решает комментарии."""
    name: str                      # owner/name на GitHub
    path: str                      # локальный клон: из него делаются worktree
    engine: str = "claude"
    model: str = ""                # пусто — модель движка по умолчанию
    label: str = ""                # брать только PR с этим лейблом; пусто — все открытые
    rules: list[str] = field(default_factory=list)   # файлы правил репо для промпта (CLAUDE.md, AGENTS.md…)
    skills: list[str] = field(default_factory=lambda: ["correctness", "silent-failures", "test-quality"])  # навыки ревью: встроенные имена или пути к SKILL.md
    fix_skills: list[str] = field(default_factory=list)  # навыки для решения комментариев (правила кода репо и т.п.)
    # плагины Claude Code для ревью (имя@маркетплейс): подключаются к каждому ревью, даже если у человека выключены
    plugins: list[str] = field(default_factory=lambda: ["pr-review-toolkit@claude-plugins-official"])
    # «как у меня на хосте»: агент видит твои плагины, навыки, хуки и MCP-серверы проекта (MCP — только чтение).
    # Выключено — чистый запуск: ни твоих настроек, ни хуков, только plugins и навыки pullwarden
    host: bool = False
    subagents: int = 0             # сколько субагентов агент может запустить на один PR в ревью; 0 — без субагентов
    review_prompt: str = ""        # файл: свой раздел «что проверить» вместо стандартного (формат ответа pullwarden допишет сам)
    review_extra: str = ""         # файл: дополнение к разделу «что проверить» — акценты и правила команды
    fix_extra: str = ""            # файл: дополнение к промпту fix
    comment: bool = True           # публиковать в GitHub; False — только отчёт
    max_prs: int = 6
    # маркер «это наше ревью»: по нему отбор видит прошлые ревью, модель — свои старые находки. Переходишь с другого
    # инструмента — поставь его маркер, иначе все PR будут выглядеть непроверенными и находки повторятся
    marker: str = "<!-- pullwarden -->"
    skip_drafts: bool = True
    skip_labels: list[str] = field(default_factory=list)  # PR с этими лейблами не берутся в ревью по расписанию
    status_labels: list[str] = field(default_factory=list)  # группа лейблов-статусов: ставим один, остальные снимаем
    big_pr_lines: int = 1500       # больше — ревью по файлам, пометка «прочитан частично»
    # проверки правок fix перед пушем: [{glob = "*.php", cmd = ["php", "-n", "-l", "{file}"]}]; {file} — абсолютный путь.
    # Без count нарушение — команда падает на новой версии и проходила на старой. С count (регулярка строки-ошибки, например
    # для phpcs --report=emacs) — ошибок стало больше. new_cmd — для новых файлов (например, строгий стандарт)
    checks: list[dict] = field(default_factory=list)
    forbid_added: list[str] = field(default_factory=lambda: list(FORBID_DEFAULT))  # регулярки строк, которые fix добавлять не смеет
    labels_on_blockers: str = ""
    labels_on_merge_ok: str = ""


@dataclass
class Schedule:
    time: str = ""                 # "HH:MM"; пусто — расписания нет
    days: list[str] = field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri", "sat"])
    weekly_day: str = "mon"        # в этот день полный прогон добавляет недельные метрики


@dataclass
class Team:
    """Для сводки и метрик: один человек — одна строка; логины GitHub и YouTrack разные."""
    me: str = ""
    senior: str = ""
    devs: list[str] = field(default_factory=list)
    bots: list[str] = field(default_factory=list)   # их ревью и PR в метриках не считаются
    people: list[dict] = field(default_factory=list)  # [{github = "", tracker = "", name = ""}] — логин в трекере свой


TRACKERS = ("none", "youtrack", "mcp")


@dataclass
class Tracker:
    """Трекер задач для полного прогона — через MCP-сервер, только на чтение. Трекера может не быть вовсе.

    kind: none — шаг пропускается; youtrack — встроенная инструкция и набор инструментов YouTrack MCP;
    mcp — любой другой (Jira, своя CRM…): свои read_tools и prompt_file с инструкцией, что проверять.
    Токен pullwarden не хранит: token_cmd печатает его в stdout (менеджер паролей, Touch ID…)."""
    kind: str = "none"
    server: str = ""               # MCP-сервер трекера из настроек движка (claude mcp / opencode): берётся как есть
    # без server — свой сервер по url и токену из token_cmd (для машин, где трекер в движке не настроен)
    name: str = "tracker"          # имя MCP-сервера: инструменты будут mcp__<name>__<tool>
    url: str = ""
    token_cmd: list[str] = field(default_factory=list)
    read_tools: list[str] = field(default_factory=list)  # для youtrack по умолчанию — набор чтения YouTrack MCP
    prompt_file: str = ""          # для mcp — обязателен; для youtrack — вместо встроенной инструкции
    project: str = ""
    stuck_days: int = 3
    statuses: dict = field(default_factory=dict)
    # имена своих полей задач для метрик: estimate, spent, returns, cycle_time, review_time; нет поля — метрика пропускается
    fields: dict = field(default_factory=dict)


@dataclass
class Config:
    repos: list[Repo]
    schedule: Schedule
    path: Path
    team: Team = field(default_factory=Team)
    tracker: Tracker = field(default_factory=Tracker)
    text: str = ""                 # исходный текст конфига: целиком уходит в промпт сводки


def config_path() -> Path:
    if os.environ.get("PULLWARDEN_CONFIG"):
        return Path(os.environ["PULLWARDEN_CONFIG"])
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "pullwarden" / "config.toml"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "pullwarden" / "config.toml"


_TYPES = {bool: "true/false", int: "целое число", str: "строка", dict: "таблица"}


def check_types(cls, raw: dict, where: str) -> None:
    """Значение — того типа, что у поля: иначе comment = "false" стал бы «да» (bool("false") is True), а max_prs = "6"
    упал бы трассировкой посреди прогона."""
    import typing
    hints = typing.get_type_hints(cls)
    for key, value in raw.items():
        want = hints.get(key)
        origin, args = typing.get_origin(want), typing.get_args(want)
        if origin is list:
            item = args[0] if args else object
            ok = isinstance(value, list) and all(isinstance(x, typing.get_origin(item) or item) for x in value)
            name = "список строк" if item is str else "список таблиц" if (typing.get_origin(item) or item) is dict else "список"
        else:
            ok = isinstance(value, want) and not (want is int and isinstance(value, bool))
            name = _TYPES.get(want, str(want))
        if not ok:
            raise ValueError(f"{where}: {key} = {value!r} — нужен {name}")


def _repo(raw: dict, where: str) -> Repo:
    unknown = set(raw) - set(Repo.__dataclass_fields__)
    if unknown:
        raise ValueError(f"{where}: неизвестные ключи {sorted(unknown)}")
    for key in ("name", "path"):
        if not raw.get(key):
            raise ValueError(f"{where}: нужен ключ {key}")
    if "/" not in raw["name"]:
        raise ValueError(f"{where}: name должен быть owner/name, а не «{raw['name']}»")
    check_types(Repo, raw, where)
    for i, chk in enumerate(raw.get("checks", [])):
        if not (isinstance(chk.get("cmd"), list) and chk["cmd"] and all(isinstance(x, str) for x in chk["cmd"])):
            raise ValueError(f"{where}: checks[{i}].cmd — нужен непустой список строк, например [\"php\", \"-l\", \"{{file}}\"]")
    repo = Repo(**raw)
    if repo.subagents < 0:
        raise ValueError(f"{where}: subagents не может быть меньше 0")
    if repo.engine not in ENGINES:
        raise ValueError(f"{where}: engine «{repo.engine}» не поддерживается, есть: {', '.join(ENGINES)}")
    repo.path = str(Path(repo.path).expanduser())
    return repo


def load(path: Path | None = None, need_repos: bool = True) -> Config:
    """need_repos=False — для меню: репозитории добавляются в нём же."""
    path = path or config_path()
    if not path.exists():
        raise FileNotFoundError(f"конфига нет: {path}. Создать пример: pullwarden config init")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    repos = [_repo(r, f"{path}: repo[{i}]") for i, r in enumerate(data.get("repo", []))]
    if not repos and need_repos:
        raise ValueError(f"{path}: нужен хотя бы один [[repo]]")
    names = [r.name for r in repos]
    if len(set(names)) != len(names):
        raise ValueError(f"{path}: репозиторий указан дважды")
    sections = {}
    for key, cls in (("schedule", Schedule), ("team", Team), ("tracker", Tracker)):
        raw = data.get(key, {})
        unknown = set(raw) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"{path}: [{key}] неизвестные ключи {sorted(unknown)}")
        check_types(cls, raw, f"{path}: [{key}]")
        sections[key] = cls(**raw)
    t = sections["tracker"]
    if t.kind not in TRACKERS:
        raise ValueError(f"{path}: [tracker] kind «{t.kind}» — можно {', '.join(TRACKERS)}")
    return Config(repos=repos, path=path, text=path.read_text(encoding="utf-8"), **sections)


EXAMPLE_BASE = """# Конфиг pullwarden. Документация: README.md в репозитории pullwarden.

[schedule]
time = "12:00"                       # ежедневный прогон ревью; пусто — без расписания
days = ["mon", "tue", "wed", "thu", "fri", "sat"]
weekly_day = "mon"                   # в этот день полный прогон добавляет недельные метрики

[team]                               # для сводки и метрик; можно не заполнять
me = ""                              # твой логин GitHub
devs = []
bots = []                            # чьи ревью и PR в метриках не считаются
people = []                          # [{github = "login", tracker = "login", name = "Имя"}]

[tracker]                            # трекер задач в полном прогоне, через MCP, только чтение
kind = "none"                        # none — нет трекера; youtrack; mcp — любой другой (Jira, своя CRM…)
# name = "youtrack"                  # имя MCP-сервера
# url = "https://<домен>/mcp"
# token_cmd = ["op", "read", "op://vault/tracker/token"]   # команда, печатающая токен
# project = ""
# stuck_days = 3
# для kind = "mcp": read_tools = ["search", "get_issue"], prompt_file = "~/pullwarden/jira.md"
"""
EXAMPLE_REPO = """
[[repo]]
name = "owner/repo"                  # репозиторий на GitHub
path = "~/projects/repo"             # локальный клон
engine = "claude"                    # claude | opencode | codex
model = ""                           # пусто — модель движка по умолчанию
label = ""                           # брать только PR с этим лейблом
rules = ["CLAUDE.md", "AGENTS.md"]   # файлы правил репо, путь от корня клона
comment = true                       # false — ничего не писать в GitHub, только отчёт
"""
EXAMPLE = EXAMPLE_BASE + EXAMPLE_REPO

"""Конфиг pullwarden: TOML (tomllib из стандартной библиотеки), один файл на пользователя, несколько репозиториев.

Путь: $PULLWARDEN_CONFIG, иначе ~/.config/pullwarden/config.toml (на Windows — %APPDATA%/pullwarden/config.toml).
"""
import os
import sys
import tomllib
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path

from . import i18n
from .i18n import _t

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
    big_pr_lines: int = 1500       # больше — модели напоминают читать частями, но до конца
    # больше строк дифа — первое ревью делится на части по файлам, каждая своим прогоном с чистым контекстом:
    # на длинном контексте модель теряет внимание. Потом финальный проход сводит находки. 0 — не делить
    part_lines: int = 10000        # строк diff.patch с контекстом и заголовками: у правок вразброс их втрое больше +/- PR
    max_parts: int = 8             # сверх этого части не проверяются: их файлы уходят в недочитанное следующему ревью
    # проверки правок fix перед пушем: [{glob = "*.php", cmd = ["php", "-n", "-l", "{file}"]}]; {file} — абсолютный путь.
    # Без count нарушение — команда падает на новой версии и проходила на старой. С count (регулярка строки-ошибки, например
    # для phpcs --report=emacs) — ошибок стало больше. new_cmd — для новых файлов (например, строгий стандарт)
    checks: list[dict] = field(default_factory=list)
    # проверки всего PR после правок fix, из корня worktree: [{cmd = ["vendor/bin/phpunit", "--filter", "Token"]}].
    # Нарушение — команда падает после правок и проходила до них
    pr_checks: list[dict] = field(default_factory=list)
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
class Ui:
    language: str = i18n.DEFAULT   # en | ru: меню, сообщения, промпты и комментарии в PR


@dataclass
class Config:
    repos: list[Repo]
    schedule: Schedule
    path: Path
    team: Team = field(default_factory=Team)
    tracker: Tracker = field(default_factory=Tracker)
    ui: Ui = field(default_factory=Ui)
    text: str = ""                 # исходный текст конфига: целиком уходит в промпт сводки

    def repo(self, name: str) -> Repo:
        """[[repo]] по owner/name без учёта регистра; нет такого — ValueError."""
        found = next((r for r in self.repos if r.name.lower() == name.lower()), None)
        if found is None:
            raise ValueError(_t("репозитория {} нет в конфиге", name))
        return found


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
            name = _t("список строк") if item is str else _t("список таблиц") if (typing.get_origin(item) or item) is dict else _t("список")
        else:
            ok = isinstance(value, want) and not (want is int and isinstance(value, bool))
            name = _t(_TYPES.get(want, str(want)))
        if not ok:
            raise ValueError(_t("{}: {} = {!r} — нужен {}", where, key, value, name))


def _repo(raw: dict, where: str) -> Repo:
    unknown = set(raw) - set(Repo.__dataclass_fields__)
    if unknown:
        raise ValueError(_t("{}: неизвестные ключи {}", where, sorted(unknown)))
    for key in ("name", "path"):
        if not raw.get(key):
            raise ValueError(_t("{}: нужен ключ {}", where, key))
    if "/" not in raw["name"]:
        raise ValueError(_t("{}: name должен быть owner/name, а не «{}»", where, raw['name']))
    check_types(Repo, raw, where)
    for key in ("checks", "pr_checks"):
        for i, chk in enumerate(raw.get(key, [])):
            if not (isinstance(chk.get("cmd"), list) and chk["cmd"] and all(isinstance(x, str) for x in chk["cmd"])):
                raise ValueError(_t("{}: {}[{}].cmd — нужен непустой список строк, например [\"php\", \"-l\", \"{{file}}\"]", where, key, i))
    repo = Repo(**raw)
    if repo.subagents < 0:
        raise ValueError(_t("{}: subagents не может быть меньше 0", where))
    if repo.engine not in ENGINES:
        raise ValueError(_t("{}: engine «{}» не поддерживается, есть: {}", where, repo.engine, ', '.join(ENGINES)))
    repo.path = str(Path(repo.path).expanduser())
    return repo


def load(path: Path | None = None, need_repos: bool = True) -> Config:
    """need_repos=False — для меню: репозитории добавляются в нём же."""
    path = path or config_path()
    if not path.exists():
        raise FileNotFoundError(_t("конфига нет: {}. Создать пример: pullwarden config init", path))
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    language = (data.get("ui") or {}).get("language", i18n.DEFAULT) if isinstance(data.get("ui", {}), dict) else i18n.DEFAULT
    if language in i18n.LANGS:  # до проверок: об ошибке конфига — уже на языке человека
        i18n.set_lang(language)
    repos = [_repo(r, f"{path}: repo[{i}]") for i, r in enumerate(data.get("repo", []))]
    if not repos and need_repos:
        raise ValueError(_t("{}: нужен хотя бы один [[repo]]", path))
    names = [r.name for r in repos]
    if len(set(names)) != len(names):
        raise ValueError(_t("{}: репозиторий указан дважды", path))
    sections = {}
    for key, cls in (("ui", Ui), ("schedule", Schedule), ("team", Team), ("tracker", Tracker)):
        raw = data.get(key, {})
        unknown = set(raw) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(_t("{}: [{}] неизвестные ключи {}", path, key, sorted(unknown)))
        check_types(cls, raw, f"{path}: [{key}]")
        sections[key] = cls(**raw)
    if sections["ui"].language not in i18n.LANGS:
        raise ValueError(_t("{}: [ui] language «{}» — можно {}", path, sections['ui'].language, ', '.join(i18n.LANGS)))
    t = sections["tracker"]
    if t.kind not in TRACKERS:
        raise ValueError(_t("{}: [tracker] kind «{}» — можно {}", path, t.kind, ', '.join(TRACKERS)))
    return Config(repos=repos, path=path, text=path.read_text(encoding="utf-8"), **sections)


def example(with_repo: bool = True) -> str:
    """Пример конфига на текущем языке; без репозитория — для меню, там он добавляется."""
    folder = files("pullwarden").joinpath(f"prompts/{i18n.lang()}")
    return "".join(folder.joinpath(f).read_text(encoding="utf-8") for f in ["config.toml"] + (["config-repo.toml"] if with_repo else []))

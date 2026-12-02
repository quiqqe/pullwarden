"""Движки: адаптеры к AI-агентам. Один интерфейс — промпт, рабочий каталог, политика прав → текст ответа.

Политика задаётся по смыслу, а адаптер переводит её в настройки своего агента и обязан закрыть всё, чего в ней
нет: у агентов разные умолчания (OpenCode, например, по умолчанию разрешает всё).
"""
import time
from dataclasses import dataclass, field
from enum import Enum
from ..i18n import _t


class Mode(Enum):
    REVIEW = "review"    # только читать файлы в worktree PR (данные PR готовит pullwarden), без команд
    FIX = "fix"          # читать и править файлы только в worktree, без команд
    SUMMARY = "summary"  # сводка: читать отчёты, из команд — только чтение PR через gh (без gh api), трекер по MCP

# Команды сводки: у них нет флагов записи (в отличие от gh api: -XPOST, -ifbody=…) и выполнения (git grep --open…)
SUMMARY_BASH = ("gh pr list", "gh pr view", "gh search prs", "gh search issues", "gh run list", "date")


@dataclass
class Mcp:
    """MCP-сервер только на чтение. definition — описание из настроек движка человека, передаётся движку как есть;
    без него — удалённый сервер по url, токен в файле (модели не виден, читает только запуск сервера).
    read_tools — имена или шаблоны (get_*) разрешённых инструментов."""
    name: str
    read_tools: list[str]
    url: str = ""
    token_file: str = ""
    definition: dict | None = None


@dataclass
class Policy:
    mode: Mode
    workdir: str                                     # единственный каталог, где можно читать (и в FIX — править)
    read_extra: list[str] = field(default_factory=list)   # что ещё можно читать (сохранённые выводы агента и т.п.)
    bash_allow: list[str] = field(default_factory=list)   # только для REVIEW: префиксы читающих команд
    deny_read: list[str] = field(default_factory=list)    # явно закрыть, даже если агент пустил бы сам
    mcp: list[Mcp] = field(default_factory=list)          # только для REVIEW
    host: bool = False          # окружение человека: его плагины, навыки, хуки; в FIX не действует (там правят код)
    plugins: list[str] = field(default_factory=list)      # каталоги плагинов Claude Code для этого запуска; не в FIX
    subagents: int = 0          # сколько субагентов можно запустить (только REVIEW); больше — запуск прерывается


@dataclass
class Result:
    text: str
    cost: float = 0.0
    denied: list[str] = field(default_factory=list)  # отказы в правах: в отчёт, по ним видно, чего не хватило
    errors: list[str] = field(default_factory=list)  # упавшие вызовы инструментов (fetch, gh…): ревью на них могло ослепнуть
    error: str = ""                                  # движок сам сообщил об ошибке прогона
    subagents: list[str] = field(default_factory=list)  # запущенные субагенты (тип): для отчёта и лимита
    raw_path: str = ""


class Engine:
    name = ""

    def available(self) -> bool:
        raise NotImplementedError

    def run(self, prompt: str, policy: Policy, model: str = "", raw_path: str = "", timeout: int = 3600) -> Result:
        raise NotImplementedError


def get(name: str) -> Engine:
    from .claude import Claude
    from .codex import Codex
    from .opencode import OpenCode
    engines = {e.name: e for e in (Claude(), OpenCode(), Codex())}
    if name not in engines:
        raise ValueError(_t("движок «{}» не поддерживается, есть: {}", name, ', '.join(engines)))
    return engines[name]


# сбой на стороне сервера модели: проходит за минуту (OpenCode free 2026-11-30: «Unexpected server error», через минуту ок)
TRANSIENT = ("server error", "overloaded", "529", "502", "503", "504", "rate limit", "rate_limit", "econnreset",
             "socket hang up", "service unavailable", "bad gateway")
RETRY_PAUSE = 30


def transient(error: str) -> bool:
    return any(m in error.lower() for m in TRANSIENT)


def run_retry(engine: Engine, prompt: str, policy: Policy, model: str = "", raw_path: str = "", timeout: int = 3600,
              note=lambda msg: None) -> Result:
    """Один повтор при сбое сервера модели — иначе PR по расписанию остаётся без ревью до завтра. Ошибки прав, лимита
    субагентов, авторизации, общий таймаут не повторяются: повтор их не исправит."""
    for attempt in (1, 2):
        try:
            res = engine.run(prompt, policy, model=model, raw_path=raw_path, timeout=timeout)
            error = res.error
        except RuntimeError as e:
            if attempt == 2 or not transient(str(e)):
                raise
            error = str(e)
        else:
            if attempt == 2 or not transient(error):
                return res
        note(_t("сбой сервера модели, повтор через {} с: {}", RETRY_PAUSE, error[:160]))
        time.sleep(RETRY_PAUSE)

"""Полный прогон («утро»): ревью PR всех репозиториев по отбору, затем один запуск движка — YouTrack, недельные метрики
(в weekly_day) и сводка для руководителя по шаблону. Так же по расписанию."""
import os
import subprocess
import tempfile
from datetime import datetime
from importlib.resources import files
from pathlib import Path

from . import engines, hostenv, review, util
from .config import Config
from .engines import Mcp, Mode, Policy
from . import i18n
from .i18n import _t
from .results import MorningRun

YOUTRACK_READ = ["search_issues", "get_issue", "get_issue_comments", "get_project", "find_user", "get_current_user"]
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def tracker_token(cfg: Config) -> tuple[str, str]:
    """(файл с токеном или "", причина, если нет). Ждём до 3 минут: token_cmd может ждать Touch ID человека.
    Сервер из настроек движка (server) токен берёт сам — тогда файл не нужен."""
    t = cfg.tracker
    if t.kind == "none":
        return "", _t("трекер не используется")
    if t.server:
        return "", ""
    if not t.token_cmd:
        return "", _t("нет [tracker] token_cmd — откуда брать токен")
    try:
        r = subprocess.run([os.path.expanduser(x) for x in t.token_cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    except (OSError, subprocess.TimeoutExpired) as e:
        return "", _t("токен трекера не получен: {}", e)
    if r.returncode != 0 or not r.stdout.strip():
        return "", _t("токен трекера не получен: {}", (r.stderr or _t("пустой вывод")).strip()[:200])
    fd, path = tempfile.mkstemp(prefix="pullwarden-token-")  # mkstemp создаёт файл с правами 600
    with os.fdopen(fd, "w") as f:
        f.write(r.stdout.strip())
    return path, ""


def tracker_prompt(cfg: Config) -> str:
    t = cfg.tracker
    if t.prompt_file:
        return Path(t.prompt_file).expanduser().read_text(encoding="utf-8")
    return i18n.prompt("youtrack") if t.kind == "youtrack" else ""


def summary_prompt(cfg: Config, review_text: str, weekly: bool, tracker_note: str) -> str:
    now = datetime.now()
    parts = [_t("Ты запущен pullwarden {:%Y-%m-%d} ({:%A}) для руководителя команды. Работай без "
                "вопросов, всё решай сам.\nРазрешено только читать: репозиторий, GitHub через gh, трекер "
                "задач (если подключён). Ничего не публикуй и не меняй.\nВыведи только итоговый отчёт по "
                "шаблону шага «сводка», без промежуточных сообщений: всё, что ты напишешь, попадёт в "
                "отчёт.\n\n# Конфиг pullwarden\n```toml\n{}\n```\n\n# Результаты ревью (уже опубликованы "
                "pullwarden)\n{}\n", now, now, cfg.text, review_text)]
    if tracker_note:
        parts.append(_t("Трекер задач в этом прогоне недоступен: {}. Шаг трекера не выполняй, секции про задачи "
                        "не выводи, в «Проблемах прогона» так и напиши.", tracker_note))
    else:
        parts.append(tracker_prompt(cfg))
    if weekly:
        parts.append(i18n.prompt("weekly"))
    parts.append(i18n.prompt("summary"))
    return "\n\n".join(parts)


def run(cfg: Config, weekly: bool | None, dry: bool, stamp: str = "") -> MorningRun:
    stamp = stamp or datetime.now().strftime("%Y-%m-%d-%H%M%S")
    reports = review.state_dir("reports")
    reports.mkdir(parents=True, exist_ok=True)
    weekly = weekly if weekly is not None else DAYS[datetime.now().weekday()] == cfg.schedule.weekly_day
    util.progress(_t("полный прогон: {} репозиториев, недельные метрики: {}", len(cfg.repos), _t("да") if weekly else _t("нет")))
    reviewed = review.run(cfg.repos, None, dry, stamp=stamp)
    review_report = reviewed.report
    review_text = review_report.read_text(encoding="utf-8")
    token_file, note = tracker_token(cfg)
    util.progress(_t("трекер: ") + (note or _t("токен получен")))
    repo = cfg.repos[0]
    t = cfg.tracker
    tools = t.read_tools or (YOUTRACK_READ if t.kind == "youtrack" else [])
    dirs, mcp, _, _ = hostenv.for_run(repo)
    if t.kind != "none" and t.server:
        found = hostenv.servers(repo.engine, repo.path).get(t.server)
        if found:
            mcp = [m for m in mcp if m.name != t.server] + [Mcp(t.server, tools, definition=found.definition)]
        else:
            note = _t("MCP-сервера «{}» нет в настройках {} для {}", t.server, repo.engine, repo.path)
            util.progress(_t("трекер: ") + note)
    elif token_file:
        mcp = [m for m in mcp if m.name != t.name] + [Mcp(t.name, tools, url=t.url, token_file=token_file)]
    report = reports / f"morning-{stamp}.md"
    result = MorningRun(reviewed, weekly=weekly, report=report)
    failed = ""
    try:
        util.progress(_t("сводка: движок {}", repo.engine))
        res = engines.run_retry(engines.get(repo.engine), summary_prompt(cfg, review_text, weekly, note),
                                           # cwd — папка отчётов: шаг трекера сравнивает с прошлым днём;
                                           # из команд только чтение PR через gh (Mode.SUMMARY)
                                           Policy(Mode.SUMMARY, str(reports), mcp=mcp, host=repo.host, plugins=dirs),
                                           model=repo.model,
                                           raw_path=str(reports / f"morning-{stamp}.jsonl"),
                                           note=lambda m: util.progress(_t("сводка: {}", m)))
        body, cost = res.text.strip(), res.cost
        if res.error:
            failed = _t("движок вернул ошибку: {}", res.error[:200])
        elif not body.startswith("# "):
            # модель закончила без отчёта («жду ещё пять» и т.п.): это сбой, а не тихий успех
            failed = _t("сводка без заголовка — модель оборвалась, не выведя отчёт")
        if failed:
            body = _t("# ПРОГОН СВОДКИ УПАЛ\n\n{}. Что вывела модель:\n\n{}\n\nРевью при этом выполнено, его журнал "
                      "ниже.", failed, body or _t("(пусто)"))
        if res.denied:
            body += _t("\n\nОтказы в правах при сводке: ") + "; ".join(f"`{d[:120]}`" for d in res.denied[:10])
    except Exception as e:
        failed = _t("сводка упала: {}", e)
        body, cost = _t("# ПРОГОН СВОДКИ УПАЛ\n\n{}\n\nРевью при этом выполнено, его журнал ниже.", e), 0.0
    finally:
        if token_file:
            os.unlink(token_file)
    report.write_text(_t("{}\n\n## 7. Журнал ревью\n\nСводка: ${:.2f}. Полный отчёт ревью: {}\n\n", util.linkify(body, cfg.repos[0].name if len(cfg.repos) == 1 else ""), cost, util.file_link(review_report))
                      + review_text.split("\n", 1)[1] + "\n", encoding="utf-8")
    result.summary, result.summary_error, result.summary_cost_usd = body, failed, cost
    if failed:
        raise util.Failed(report, failed, result)
    return result

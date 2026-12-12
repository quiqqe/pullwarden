"""Ход прогона, уведомления и открытие файлов — одинаково на macOS, Linux и Windows."""
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from .i18n import _t

GH = "https://github.com"
# что linkify не трогает: код, готовые ссылки, <автоссылки> и голые URL
_SKIP = re.compile(r"```.*?```|`[^`\n]*`|\[[^\]\n]*\]\([^)\s]*\)|<[^>\s]+>|https?://\S+", re.S)
_REF = re.compile(r"(?<![\w/&])(?:([\w.-]+/[\w.-]+))?#(\d+)(?!\w)|(?<![\w/.-])([0-9a-f]{7,40})(?![\w-])")


def pr_link(repo: str, n: int) -> str:
    return f"[{repo}#{n}]({GH}/{repo}/pull/{n})"


def commit_link(repo: str, sha: str) -> str:
    return f"[`{sha[:10]}`]({GH}/{repo}/commit/{sha})"


def file_link(path) -> str:
    """Локальный файл отчёта ссылкой: кликается в просмотрщике markdown, путь виден целиком."""
    return f"[`{path}`]({Path(path).absolute().as_uri()})"


def linkify(text: str, repo: str = "") -> str:
    """Ссылки в тексте модели: owner/name#N — всегда, #N и хэш коммита — если известен репозиторий. GitHub сам
    перенаправит /issues/N на PR. Код, готовые ссылки и URL не трогаются, поэтому повторный вызов ничего не меняет."""
    def ref(m: re.Match) -> str:
        if m[3]:  # хэш: и буква, и цифра — иначе это число или слово
            return f"[`{m[3]}`]({GH}/{repo}/commit/{m[3]})" if repo and not m[3].isdigit() and not m[3].isalpha() else m[0]
        where = m[1] or repo
        return f"[{m[0]}]({GH}/{where}/issues/{m[2]})" if where else m[0]

    out, pos = [], 0
    for m in _SKIP.finditer(text):
        out += [_REF.sub(ref, text[pos:m.start()]), m[0]]
        pos = m.end()
    return "".join(out) + _REF.sub(ref, text[pos:])


_lock = threading.Lock()
_progress: Path | None = None


def start_progress(path: Path) -> None:
    """Свой файл хода у каждого прогона: его показывает `pullwarden watch`."""
    global _progress
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    _progress = path


def progress(msg: str) -> None:
    line = f"  {datetime.now():%H:%M:%S} {msg}"
    with _lock:
        print(line, file=sys.stderr, flush=True)
        if _progress:
            with open(_progress, "a", encoding="utf-8") as f:
                f.write(line + "\n")


def finish_progress(report: Path | None) -> None:
    """Закрыть файл хода; второй вызов ничего не делает — `watch` выходит по «== END ==»."""
    global _progress
    if report:
        progress(_t("готово, отчёт: {}", report))
    with _lock:
        if _progress and not _progress.read_text(encoding="utf-8").endswith("== END ==\n"):
            with open(_progress, "a", encoding="utf-8") as f:
                f.write("== END ==\n")


def notify(title: str, text: str) -> None:
    """Уведомление ОС; нет способа — молча пропускаем, это не ошибка прогона. PULLWARDEN_NO_NOTIFY=1 — не слать (тесты)."""
    if os.environ.get("PULLWARDEN_NO_NOTIFY"):
        return
    try:
        if sys.platform == "darwin":
            # текст аргументами, а не внутри скрипта: кавычки в тексте ошибки не ломают AppleScript
            _detached(["osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
                        "-e", "end run", title, text])
        elif sys.platform == "win32":
            ps = ("Add-Type -AssemblyName System.Windows.Forms; $n = New-Object System.Windows.Forms.NotifyIcon; "
                  "$n.Icon = [System.Drawing.SystemIcons]::Information; $n.Visible = $true; "
                  f"$n.ShowBalloonTip(10000, '{title.replace(chr(39), '')}', '{text.replace(chr(39), '')}', 'Info'); Start-Sleep 5")
            _detached(["powershell", "-NoProfile", "-Command", ps])
        else:
            _detached(["notify-send", title, text])
    except OSError:
        pass


def _detached(cmd: list[str]) -> None:
    """Не ждать: на Windows балун держит PowerShell 5 секунд, а прогон стартует после уведомления."""
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_file(path: Path) -> None:
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", str(path)], capture_output=True)
        elif sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606 — открыть отчёт программой по умолчанию
        else:
            subprocess.run(["xdg-open", str(path)], capture_output=True)
    except OSError:
        pass


class Failed(Exception):
    """Прогон дошёл до отчёта, но неудачно (сводка оборвана и т.п.): отчёт уже записан, уведомить «упал»."""

    def __init__(self, report: Path, why: str, result=None):
        super().__init__(why)
        self.report, self.result = report, result


RUN_TIMEOUT = 7200  # общий потолок прогона: зависший прогон не держит планировщик вечно


class RunLock:
    """Один прогон pullwarden за раз: два параллельных прогона опубликовали бы одно и то же дважды.
    Замок держит ОС (fcntl/msvcrt) — после падения процесса он снимается сам, «залипших» замков нет."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self.f = path, None

    def acquire(self) -> bool:
        self.f = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.f.close()
            self.f = None
            return False

    def release(self) -> None:
        if self.f:
            self.f.close()
            self.f = None


def running(lock_path: Path) -> bool:
    lk = RunLock(lock_path)
    if lk.acquire():
        lk.release()
        return False
    return True


def keep_awake() -> subprocess.Popen | None:
    """macOS: не дать уснуть по простою посреди прогона (прогон может проспать часы)."""
    if sys.platform != "darwin":
        return None
    try:
        return subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    except OSError:
        return None


class Busy(RuntimeError):
    """Идёт другой прогон, а ждать не велели или время ожидания вышло."""


@dataclass
class RunOutcome:
    """Итог прогона для CLI и `reports/<id>.json`: status — done | partial | failed | timeout | interrupted."""
    id: str
    kind: str
    status: str
    started_at: str
    finished_at: str = ""
    dry: bool = False
    result: object = None
    report: Path | None = None
    error: dict | None = None


EXIT = {"done": 0, "partial": 1, "failed": 3, "timeout": 4, "interrupted": 130}


def acquire(lock: "RunLock", wait: float) -> None:
    """Замок прогона; занят — ждать до wait секунд. Порядок ожидающих не гарантирован: замок ОС — не очередь."""
    end = time.monotonic() + wait
    while not lock.acquire():
        if time.monotonic() >= end:
            raise Busy(_t("прогон pullwarden уже идёт — смотри его ход: pullwarden watch"))
        time.sleep(1)


def write_json(path: Path, data) -> None:
    """Через временный файл: читатель не увидит половину."""
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def write_outcome(reports: Path, o: RunOutcome, payload: dict) -> None:
    write_json(reports / f"{o.id}.json", payload)


def lock_path(reports: Path | None = None) -> Path:
    """Замок прогона — рядом с reports/: один прогон на машину."""
    if reports is None:
        from .review import state_dir
        reports = state_dir("reports")
    return reports.parent / "run.lock"


def report_for(reports: Path, rid: str) -> Path | None:
    """Отчёт прогона: обычный или «ПРОГОН УПАЛ»."""
    return next((p for p in (reports / f"{rid}.md", reports / f"{rid}-crash.md") if p.exists()), None)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def answer(command: str, result=None, exit_code: int = 0, error: dict | None = None, run: dict | None = None,
           report: Path | None = None) -> dict:
    """Ответ любой команды с --json: одна обёртка на всё (docs/cli.md, «JSON»)."""
    from .results import SCHEMA, to_dict
    return {"schema": SCHEMA, "command": command, "ok": exit_code == 0, "exit_code": exit_code, "run": run,
            "result": to_dict(result) if result is not None and not isinstance(result, Path) else None,
            "error": error, "report": str(report) if report else None}


def envelope(o: RunOutcome) -> dict:
    """Ответ команды прогона: один и тот же в stdout (--json) и в reports/<id>.json."""
    return answer(o.kind, o.result, EXIT[o.status], o.error, report=o.report,
                  run={"id": o.id, "status": o.status, "started_at": o.started_at, "finished_at": o.finished_at, "dry": o.dry})


def runs(reports: Path, limit: int = 20) -> list[dict]:
    """Прогоны, новые первыми. У каждого есть *.progress.log; итог — из <id>.json. Без JSON (прогон идёт, оборван
    силой или был до появления JSON): running — если это последний лог, замок занят и конца нет; иначе по маркеру конца."""
    import json
    logs = sorted(reports.glob("*.progress.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:max(limit, 0)]
    live = running(lock_path(reports))
    out = []
    for i, log in enumerate(logs):
        rid = log.name.removesuffix(".progress.log")
        try:
            d = json.loads((reports / f"{rid}.json").read_text(encoding="utf-8"))
            out.append({**d["run"], "kind": d["command"], "exit_code": d["exit_code"], "report": d["report"]})
            continue
        except (OSError, ValueError, KeyError, TypeError):
            pass
        ended = log.read_text(encoding="utf-8").endswith("== END ==\n")
        status = "running" if i == 0 and live and not ended else ("unknown" if ended else "interrupted")
        report = report_for(reports, rid)
        out.append({"id": rid, "status": status, "started_at": None, "finished_at": None, "dry": None,
                    "kind": rid.split("-")[0], "exit_code": None, "report": str(report) if report else None})
    return out


def timeout(o: RunOutcome, limit: int = RUN_TIMEOUT) -> None:
    o.status, o.error, o.finished_at = "timeout", {"code": "timeout", "message": _t("прогон дольше {} мин", limit // 60)}, _now()


def guarded(kind: str, reports: Path, body, wait: float = 0, dry: bool = False, limit: int = RUN_TIMEOUT) -> RunOutcome:
    """Прогон под замком, с caffeinate, общим таймаутом (limit секунд) и отчётом «ПРОГОН УПАЛ» при любой ошибке.
    body(stamp) возвращает результат с .report (или путь к отчёту); итог пишется в reports/<id>.json при любом исходе."""
    import traceback
    lock = RunLock(lock_path(reports))
    acquire(lock, wait)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    o = RunOutcome(f"{kind}-{stamp}", kind, "done", _now(), dry=dry)
    start_progress(reports / f"{kind}-{stamp}.progress.log")
    notify("pullwarden", _t("Прогон {} запущен", kind))  # по расписанию прогон стартует без окна — иначе его не видно
    awake = keep_awake()
    timed_out = threading.Event()

    def overtime():
        # сначала гасим агентов (с детьми): каждый запуск движка упадёт, а его finally уберёт токен, worktree,
        # спрятанный .opencode — прогон дойдёт до отчёта сам. Выход силой — только если и это не помогло за 2 минуты
        from .engines._proc import kill_all
        timed_out.set()
        progress(_t("✗ прогон дольше {} мин: останавливаю агентов ({})", limit // 60, kill_all()))
        notify("pullwarden", _t("Прогон {} оборван по таймауту", kind))

        def hard_exit():
            timeout(o, limit)
            try:
                write_outcome(reports, o, envelope(o))
            except (OSError, TypeError, ValueError):
                pass  # выходим в любом случае: зависший прогон держит замок
            finish_progress(None)
            os._exit(4)
        hard = threading.Timer(120, hard_exit)
        hard.daemon = True
        hard.start()

    timer = threading.Timer(limit, overtime)  # после замка: ожидание не съедает время прогона
    timer.daemon = True
    timer.start()
    try:
        o.result = body(stamp)
        o.report = getattr(o.result, "report", o.result)
        if getattr(o.result, "failed", False):
            o.status = "partial"
        notify("pullwarden", _t("Отчёт {} {} готов", kind, stamp[:10]))
    except Failed as e:
        progress(f"✗ {e}")
        notify("pullwarden", _t("Прогон {} неудачен: {}", kind, str(e)[:80]))
        o.status, o.result, o.report, o.error = "failed", e.result, e.report, {"code": "crash", "message": str(e)}
    except BaseException as e:
        # отдельный файл: отчёт прогона (что уже запушено и опубликовано) мог успеть записаться — не затираем его
        report = reports / f"{kind}-{stamp}-crash.md"
        tail = _progress.read_text(encoding="utf-8")[-4000:] if _progress and _progress.exists() else ""
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(_t("# ПРОГОН УПАЛ ({}, {})\n\n{}: {}\n\n## Ход прогона\n\n```\n{}```\n\n## Трассировка\n\n```\n{}```\n", kind, stamp, type(e).__name__, e, tail, traceback.format_exc()[-4000:]), encoding="utf-8")
        progress(_t("✗ прогон упал: {}", e))
        notify("pullwarden", _t("Прогон {} упал: {}", kind, str(e)[:80]))
        interrupted = isinstance(e, KeyboardInterrupt)
        o.status, o.report, o.result = ("interrupted" if interrupted else "failed"), report, getattr(e, "partial", None)
        o.error = {"code": "interrupted" if interrupted else "crash", "message": f"{type(e).__name__}: {e}"}
    finally:
        if timed_out.is_set():
            timeout(o, limit)
        o.finished_at = _now()
        timer.cancel()
        try:
            write_outcome(reports, o, envelope(o))
        except OSError:
            pass  # итог в JSON — дополнение к отчёту; не записался — прогон от этого не хуже
        finish_progress(None)
        if awake:
            awake.terminate()
        lock.release()
    return o

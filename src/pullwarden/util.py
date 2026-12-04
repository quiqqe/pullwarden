"""Ход прогона, уведомления и открытие файлов — одинаково на macOS, Linux и Windows."""
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from .i18n import _t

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
            subprocess.run(["osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
                            "-e", "end run", title, text], capture_output=True, timeout=10)
        elif sys.platform == "win32":
            ps = ("Add-Type -AssemblyName System.Windows.Forms; $n = New-Object System.Windows.Forms.NotifyIcon; "
                  "$n.Icon = [System.Drawing.SystemIcons]::Information; $n.Visible = $true; "
                  f"$n.ShowBalloonTip(10000, '{title.replace(chr(39), '')}', '{text.replace(chr(39), '')}', 'Info'); Start-Sleep 5")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30)
        else:
            subprocess.run(["notify-send", title, text], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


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

    def __init__(self, report: Path, why: str):
        super().__init__(why)
        self.report = report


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


def guarded(kind: str, reports: Path, body) -> Path:
    """Прогон под замком, с caffeinate, общим таймаутом и отчётом «ПРОГОН УПАЛ» при любой ошибке."""
    import traceback
    lock = RunLock(reports.parent / "run.lock")
    if not lock.acquire():
        raise RuntimeError(_t("прогон pullwarden уже идёт — смотри его ход: pullwarden watch"))
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    start_progress(reports / f"{kind}-{stamp}.progress.log")
    notify("pullwarden", _t("Прогон {} запущен", kind))  # по расписанию прогон стартует без окна — иначе его не видно
    awake = keep_awake()

    def overtime():
        # сначала гасим агентов (с детьми): каждый запуск движка упадёт, а его finally уберёт токен, worktree,
        # спрятанный .opencode — прогон дойдёт до отчёта сам. Выход силой — только если и это не помогло за 2 минуты
        from .engines._proc import kill_all
        progress(_t("✗ прогон дольше {} мин: останавливаю агентов ({})", RUN_TIMEOUT // 60, kill_all()))
        notify("pullwarden", _t("Прогон {} оборван по таймауту", kind))
        hard = threading.Timer(120, lambda: (finish_progress(None), os._exit(4)))
        hard.daemon = True
        hard.start()

    timer = threading.Timer(RUN_TIMEOUT, overtime)
    timer.daemon = True
    timer.start()
    try:
        report = body(stamp)
        notify("pullwarden", _t("Отчёт {} {} готов", kind, stamp[:10]))
        return report
    except Failed as e:
        progress(f"✗ {e}")
        notify("pullwarden", _t("Прогон {} неудачен: {}", kind, str(e)[:80]))
        return e.report
    except BaseException as e:
        # отдельный файл: отчёт прогона (что уже запушено и опубликовано) мог успеть записаться — не затираем его
        report = reports / f"{kind}-{stamp}-crash.md"
        tail = _progress.read_text(encoding="utf-8")[-4000:] if _progress and _progress.exists() else ""
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(_t("# ПРОГОН УПАЛ ({}, {})\n\n{}: {}\n\n## Ход прогона\n\n```\n{}```\n\n## Трассировка\n\n```\n{}```\n", kind, stamp, type(e).__name__, e, tail, traceback.format_exc()[-4000:]), encoding="utf-8")
        progress(_t("✗ прогон упал: {}", e))
        notify("pullwarden", _t("Прогон {} упал: {}", kind, str(e)[:80]))
        if isinstance(e, KeyboardInterrupt):
            raise
        return report
    finally:
        timer.cancel()
        finish_progress(None)
        if awake:
            awake.terminate()
        lock.release()

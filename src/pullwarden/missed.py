"""Прогон по расписанию, пропущенный из-за выключенного компьютера: при входе в систему один раз за день спросить,
запустить ли его. Отметка дня: ran — прогон был, asked — уже спрашивали; спрашиваем, только если отметки нет."""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .config import Config
from .i18n import _t
from .schedule import DAYS, _hm

ASK_TIMEOUT = 3600  # окно никто не закрыл за час — считаем «нет»: платный прогон сам не стартует


def mark_path() -> Path:
    from .review import state_dir
    return state_dir("reports").parent / "today.json"


def state(now: datetime) -> str:
    try:
        d = json.loads(mark_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return d.get("state", "") if isinstance(d, dict) and d.get("date") == now.date().isoformat() else ""


def mark(value: str, now: datetime) -> None:
    p = mark_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"date": now.date().isoformat(), "state": value}), encoding="utf-8")
    os.replace(tmp, p)


def due(cfg: Config, now: datetime) -> bool:
    """Сегодня день расписания, его время прошло, а прогона и вопроса сегодня не было."""
    s = cfg.schedule
    if not s.time or DAYS[now.weekday()] not in s.days:
        return False
    return (now.hour, now.minute) >= _hm(s.time) and not state(now)


def ask(time: str) -> bool | None:
    """Окно «запустить сейчас?»: True — да, False — нет или время вышло, None — показать нечем."""
    text = _t("Ревью по расписанию в {} было пропущено. Запустить сейчас?", time)
    try:
        if sys.platform == "darwin":
            no, yes = _t("Не сегодня"), _t("Запустить")
            # текст аргументами, а не внутри скрипта: кавычки не ломают AppleScript
            r = subprocess.run(["osascript", "-e", "on run argv", "-e",
                                "display dialog (item 1 of argv) with title \"pullwarden\" buttons {item 2 of argv, item 3 of argv} "
                                "default button (item 3 of argv) cancel button (item 2 of argv) "
                                "giving up after (item 4 of argv as integer)", "-e", "end run",
                                text, no, yes, str(ASK_TIMEOUT)], capture_output=True, text=True, timeout=ASK_TIMEOUT + 60)
            return r.returncode == 0 and "gave up:true" not in r.stdout
        if sys.platform == "win32":
            # Popup: 4 — кнопки «Да/Нет», 32 — значок вопроса; 6 — «Да», -1 — время вышло
            ps = ("exit (New-Object -ComObject WScript.Shell).Popup($env:PULLWARDEN_ASK, "
                  f"{ASK_TIMEOUT}, 'pullwarden', 36)")
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                               env={**os.environ, "PULLWARDEN_ASK": text}, timeout=ASK_TIMEOUT + 60)
            return r.returncode == 6
    except (OSError, subprocess.SubprocessError):
        return None
    return None

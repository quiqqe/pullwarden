"""Расписание через планировщик самой ОС, без своего демона: launchd (macOS), systemd user timer или cron (Linux),
Task Scheduler (Windows). Каждый генератор отдаёт файлы и команды; install() применяет их."""
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape
from .i18n import _t

LABEL = "dev.pullwarden.review"
MISSED_LABEL = "dev.pullwarden.missed"
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


@dataclass
class Plan:
    kind: str
    files: dict[Path, str]
    commands: list[list[str]]      # выполнить после записи файлов
    remove: list[list[str]]        # снять расписание
    remove_files: list[Path]


def _hm(time: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", time or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(_t("время расписания «{}» — нужно ЧЧ:ММ", time))
    return int(m.group(1)), int(m.group(2))


def _days(days: list[str]) -> list[str]:
    bad = [d for d in days if d not in DAYS]
    if bad or not days:
        raise ValueError(_t("дни расписания: {}; можно {}", days, DAYS))
    return [d for d in DAYS if d in days]


def _plist(label: str, cmd: list[str], trigger: str, log: Path) -> str:
    args = "".join(f"<string>{escape(a)}</string>" for a in cmd)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{label}</string>
  <key>ProgramArguments</key><array>{args}</array>
  {trigger}
  <key>StandardOutPath</key><string>{log}.out</string>
  <key>StandardErrorPath</key><string>{log}.err</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>{escape(os.environ.get('PATH', ''))}</string></dict>
</dict></plist>
"""


def launchd(cmd: list[str], time: str, days: list[str], home: Path, missed: list[str] | None = None) -> Plan:
    """missed — вторая задача, при входе в систему: launchd не догоняет время, на которое Mac был выключен."""
    h, m = _hm(time)
    weekday = {d: (i + 1) % 7 for i, d in enumerate(DAYS)}  # launchd: 0 — воскресенье
    cal = "".join(f"<dict><key>Weekday</key><integer>{weekday[d]}</integer><key>Hour</key><integer>{h}</integer>"
                  f"<key>Minute</key><integer>{m}</integer></dict>" for d in _days(days))
    logs = home / "Library/Logs/pullwarden"
    agents = home / "Library/LaunchAgents"
    files = {agents / f"{LABEL}.plist": _plist(LABEL, cmd, f"<key>StartCalendarInterval</key><array>{cal}</array>", logs / "review")}
    if missed:
        files[agents / f"{MISSED_LABEL}.plist"] = _plist(MISSED_LABEL, missed, "<key>RunAtLoad</key><true/>", logs / "missed")
    uid = str(os.getuid()) if hasattr(os, "getuid") else "0"
    # обе метки снимаются всегда: при установке без missed старая задача входа не должна остаться
    labels = [LABEL, MISSED_LABEL]
    return Plan("launchd", files,
                [["mkdir", "-p", str(logs)]] + [["launchctl", "bootout", f"gui/{uid}/{x}"] for x in labels]
                + [["launchctl", "bootstrap", f"gui/{uid}", str(f)] for f in files],
                [["launchctl", "bootout", f"gui/{uid}/{x}"] for x in labels], [agents / f"{x}.plist" for x in labels])


def systemd(cmd: list[str], time: str, days: list[str], home: Path) -> Plan:
    h, m = _hm(time)
    unit = home / ".config/systemd/user"
    on = ",".join(d.capitalize() for d in _days(days))
    service = _t("[Unit]\nDescription=pullwarden: ревью PR\n\n[Service]\nType=oneshot\nExecStart={}\n"
                 "Environment=PATH={}\n", shlex.join(cmd), os.environ.get('PATH', ''))
    timer = _t("[Unit]\nDescription=pullwarden: ревью PR по расписанию\n\n[Timer]\nOnCalendar={} *-*-* "
               "{:02d}:{:02d}:00\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n", on, h, m)
    return Plan("systemd", {unit / "pullwarden.service": service, unit / "pullwarden.timer": timer},
                [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", "pullwarden.timer"]],
                [["systemctl", "--user", "disable", "--now", "pullwarden.timer"]],
                [unit / "pullwarden.service", unit / "pullwarden.timer"])


CRON_MARK = "# pullwarden"


def cron_line(cmd: list[str], time: str, days: list[str]) -> str:
    h, m = _hm(time)
    dow = ",".join(str((DAYS.index(d) + 1) % 7) for d in _days(days))  # cron: 0 — воскресенье
    # PATH явно: у cron он урезанный, gh/claude/npx из ~/.local/bin или npm без него не найдутся
    return f"{m} {h} * * {dow} PATH={shlex.quote(os.environ.get('PATH', '/usr/bin:/bin'))} {shlex.join(cmd)} {CRON_MARK}"


def schtasks(cmd: list[str], time: str, days: list[str], missed: list[str] | None = None) -> Plan:
    h, m = _hm(time)
    d = ",".join(x.upper() for x in _days(days))
    tr = subprocess.list2cmdline(cmd)
    create = [["schtasks", "/Create", "/F", "/TN", "pullwarden-review", "/SC", "WEEKLY", "/D", d, "/ST", f"{h:02d}:{m:02d}", "/TR", tr]]
    if missed:
        create.append(["schtasks", "/Create", "/F", "/TN", "pullwarden-missed", "/SC", "ONLOGON", "/TR", subprocess.list2cmdline(missed)])
    return Plan("schtasks", {}, create,
                [["schtasks", "/Delete", "/F", "/TN", x] for x in ("pullwarden-review", "pullwarden-missed")], [])


def plan(cmd: list[str], time: str, days: list[str], platform: str = sys.platform, home: Path | None = None,
         missed: list[str] | None = None) -> Plan:
    """missed — команда при входе в систему для пропущенного прогона; systemd догоняет сам (Persistent), cron не умеет."""
    home = home or Path.home()
    if platform == "darwin":
        return launchd(cmd, time, days, home, missed)
    if platform == "win32":
        return schtasks(cmd, time, days, missed)
    if shutil.which("systemctl") and (home / ".config").exists():
        return systemd(cmd, time, days, home)
    return Plan("cron", {}, [], [], [])


def _crontab(edit) -> None:
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    lines = [l for l in cur.splitlines() if not l.endswith(CRON_MARK)]
    new = "\n".join(edit(lines)) + "\n"
    subprocess.run(["crontab", "-"], input=new, text=True, encoding="utf-8", errors="replace", check=True)


def installed() -> bool:
    """Стоит ли уже задача pullwarden в планировщике ОС."""
    p = plan(["true"], "00:00", ["mon"])
    if p.kind == "cron":
        return CRON_MARK in subprocess.run(["crontab", "-l"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    if p.kind == "schtasks":
        return subprocess.run(["schtasks", "/Query", "/TN", "pullwarden-review"], capture_output=True).returncode == 0
    return any(f.exists() for f in p.remove_files)


def install(cmd: list[str], time: str, days: list[str], missed: list[str] | None = None) -> str:
    p = plan(cmd, time, days, missed=missed)
    if p.kind == "cron":
        _crontab(lambda lines: lines + [cron_line(cmd, time, days)])
        return _t("cron: строка добавлена в crontab")
    for f in p.remove_files:
        if f not in p.files:  # launchd грузит при входе всё из LaunchAgents: лишняя задача не должна остаться файлом
            f.unlink(missing_ok=True)
    for path, body in p.files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    for c in p.commands:
        r = subprocess.run(c, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0 and "bootout" not in c and c[0] != "mkdir":  # снять несуществующую задачу — норма
            raise RuntimeError(_t("{}: `{}` не прошла: {}", p.kind, ' '.join(c), (r.stderr or r.stdout).strip()[:300])
                               + (_t("\nвозможно, нет пользовательской шины systemd (ssh/WSL): `loginctl enable-linger`")
                                  if p.kind == "systemd" else ""))
    return _t("{}: установлено ", p.kind) + ", ".join(str(x) for x in p.files) if p.files else _t("{}: установлено", p.kind)


def remove() -> str:
    p = plan(["true"], "00:00", ["mon"])
    if p.kind == "cron":
        _crontab(lambda lines: lines)
        return _t("cron: строка удалена")
    for c in p.remove:
        subprocess.run(c, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for f in p.remove_files:
        f.unlink(missing_ok=True)
    return _t("{}: снято", p.kind)

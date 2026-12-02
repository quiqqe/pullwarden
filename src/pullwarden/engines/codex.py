"""Codex CLI (`codex exec --json`). Права — профиль песочницы самого Codex (`[permissions]`), её исполняет ОС:
macOS — Seatbelt, Linux/WSL2 — bubblewrap, Windows — только повышенная песочница Codex. Где профиль исполнить нельзя
(WSL1, Windows без повышенной), Codex не запускается вовсе — без тихого ослабления.

Чем Codex отличается: файлы он читает командами оболочки, а стандартные режимы (read-only, workspace-write) разрешают
читать весь диск. Поэтому профиль задаёт чтение явно: системный минимум и рабочий каталог; ~, $TMPDIR и /tmp закрыты.
Проверено без модели (`codex sandbox`, 0.172, macOS): ~/.ssh, ~/.zshrc, файл токена в $TMPDIR, /tmp, запись в .git и
вне worktree, сеть — отказ; чтение и поиск в worktree — работают.

НЕ ПРОВЕРЕНО ВЖИВУЮ с моделью (нужен вход в Codex): формат событий — из exec_events.rs (thread.started, turn.started,
error, turn.failed видены вживую без входа); ограничивает ли тот же профиль правки через apply_patch. Сводка (Mode.SUMMARY) не поддерживается: ей нужен gh с токеном, а в песочнице Codex
команды не ограничить списком, как у Claude Code и OpenCode — модель прочитала бы токен gh.
"""
import json
import os
import shutil
import tempfile

from . import Engine, Mode, Policy, Result
from ._proc import stream
from ..i18n import _t

SHADOW = (".codex",)  # конфиг и правила Codex из ветки PR — не для нашего запуска
PROFILE = "pullwarden"
CLOSED = ("/tmp", "/private/tmp")  # чужие временные файлы; $TMPDIR (macOS /var/folders) закрыт и так


def _toml(value) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(k)} = {_toml(v)}" for k, v in value.items()) + "}"
    return json.dumps(value)


def filesystem(policy: Policy) -> dict:
    wt = os.path.realpath(policy.workdir)
    fs = {":minimal": "read", wt: "write" if policy.mode is Mode.FIX else "read"}
    fs.update({os.path.realpath(p): "read" for p in policy.read_extra})
    fs.update({p: "none" for p in CLOSED if os.path.isdir(p)})
    for p in policy.deny_read:
        fs[os.path.realpath(os.path.expanduser(p))] = "none"
    return fs


def config_args(policy: Policy) -> list[str]:
    """-c поверх всего: у флагов высший приоритет, конфиг человека не грузится (--ignore-user-config)."""
    pairs = {"default_permissions": PROFILE, f"permissions.{PROFILE}.filesystem": filesystem(policy),
             f"permissions.{PROFILE}.network.enabled": False, "approval_policy": "never"}
    out = []
    for k, v in pairs.items():
        out += ["-c", f"{k}={_toml(v)}"]
    return out


class Codex(Engine):
    name = "codex"

    def available(self) -> bool:
        return shutil.which("codex") is not None

    def command(self, policy: Policy, model: str) -> list[str]:
        if policy.mode is Mode.SUMMARY:
            raise RuntimeError(_t("сводка движком codex не поддерживается: в его песочнице нельзя оставить gh только на "
                                  "чтение — для сводки поставь первому репозиторию claude или opencode"))
        return ([shutil.which("codex") or "codex", "exec", "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                 "--skip-git-repo-check", "-C", policy.workdir, *config_args(policy)]
                + (["-m", model] if model else []) + ["-"])  # промпт — из stdin: длинный текст не в аргументах

    def run(self, prompt: str, policy: Policy, model: str = "", raw_path: str = "", timeout: int = 3600) -> Result:
        res = Result(text="", raw_path=raw_path)
        parts: list[str] = []
        last_error, done = [""], [False]

        def on_event(ev):
            kind, item = ev.get("type"), ev.get("item") if isinstance(ev.get("item"), dict) else {}
            if kind == "turn.failed":  # проверено вживую: 401 без входа приходит так
                res.error = str((ev.get("error") or {}).get("message") or ev)[:500]
            elif kind == "error":  # не всегда конец: «Reconnecting... 2/5» и потом успех
                last_error[0] = str(ev.get("message") or ev)[:500]
            elif kind == "turn.completed":
                done[0] = True
            if kind != "item.completed":
                return
            if item.get("type") == "agent_message" and item.get("text"):
                parts.append(item["text"])
            elif item.get("type") == "command_execution" and item.get("exit_code") not in (0, None):
                out = " ".join(str(item.get("aggregated_output") or "").split())
                what = str(item.get("command") or "?")[:120]
                (res.denied if "Operation not permitted" in out or "Permission denied" in out else res.errors).append(
                    f"{what} → {out[:160]}")
            elif item.get("type") == "file_change":
                from .. import util
                for ch in item.get("changes") or []:
                    util.progress(f"  → {ch.get('kind', 'change')} {ch.get('path', '')}")
            elif item.get("type") == "error":
                res.errors.append(str(item.get("message"))[:200])

        hidden = tempfile.mkdtemp(prefix="pullwarden-shadow-")
        moved = []
        try:
            for name in SHADOW:
                src = os.path.join(policy.workdir, name)
                if os.path.lexists(src):
                    shutil.move(src, os.path.join(hidden, name))
                    moved.append(name)
            code = stream(self.command(policy, model), policy.workdir, dict(os.environ), prompt, raw_path, timeout, on_event)
        finally:
            for name in moved:
                shutil.move(os.path.join(hidden, name), os.path.join(policy.workdir, name))
            shutil.rmtree(hidden, ignore_errors=True)
        res.text = "\n\n".join(parts)  # блоки ответа могут прийти в нескольких сообщениях
        if not done[0] and not res.error and last_error[0]:
            res.error = last_error[0]
        if code and not res.text and not res.error:
            raise RuntimeError(_t("codex завершился с кодом {} без ответа", code))
        return res

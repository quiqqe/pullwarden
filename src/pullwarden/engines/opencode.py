"""OpenCode (`opencode run --format json`). Формат событий и права проверены вживую на 1.18.18
(tests/live_permissions.py opencode, бесплатная модель opencode/*-free); права — opencode.ai/docs/permissions.

Опасные умолчания OpenCode и как они закрыты:
— по умолчанию разрешено всё: поэтому каждый ключ прав задаётся явно, всё лишнее — deny;
— конфиг проекта (opencode.json в ветке PR) грузится после нашего и мог бы выдать права: OPENCODE_DISABLE_PROJECT_CONFIG=1,
  а свои права — через OPENCODE_CONFIG_CONTENT, он применяется последним из пользовательских;
— плагины (.opencode/plugins, внешние) — это исполняемый код: OPENCODE_PURE=1, каталог .opencode ветки на время запуска
  убирается из рабочего каталога и возвращается после;
— навыки из ~/.claude и ~/.agents сканируются сами: OPENCODE_DISABLE_EXTERNAL_SKILLS=1, навыки даёт pullwarden.
В правилах OpenCode побеждает ПОСЛЕДНЕЕ совпавшее, поэтому широкие правила первыми, узкие — последними.
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

from . import SUMMARY_BASH, Engine, Mode, Policy, Result
from ._proc import stream
from ..i18n import _t

SHADOW = (".opencode", "opencode.json", "opencode.jsonc")


def permissions(policy: Policy) -> dict:
    """Права OpenCode: «*»: deny первым — всё, чего тут нет (в том числе инструменты чужих MCP), запрещено."""
    base = {"*": "deny", "read": "allow", "glob": "allow", "grep": "allow", "list": "allow", "todowrite": "allow",
            "webfetch": "deny", "websearch": "deny", "question": "deny", "doom_loop": "deny", "lsp": "deny",
            "external_directory": "deny",
            # НЕ ПРОВЕРЕНО ВЖИВУЮ: субагенты OpenCode (task) наследуют права агента — как в Claude Code
            "task": "allow" if policy.mode is Mode.REVIEW and policy.subagents > 0 else "deny",
            "skill": "allow" if policy.host and policy.mode is not Mode.FIX else "deny"}
    if policy.mode is Mode.FIX:
        # .git worktree — ссылка на репозиторий. «**/.git/**» не ловит «.git/config» в корне (проверено вживую: запись прошла),
        # поэтому и относительные, и абсолютные шаблоны
        wt = os.path.realpath(policy.workdir)
        git = {pat: "deny" for pat in (".git", ".git/**", "**/.git", "**/.git/**", f"{wt}/.git", f"{wt}/.git/**", f"{wt}/**/.git",
                                       f"{wt}/**/.git/**")}
        return {**base, "bash": "deny", "edit": {"*": "allow", **git}}
    mcp = {f"{m.name}_{t}": "allow" for m in policy.mcp for t in m.read_tools}
    if policy.mode is Mode.REVIEW:
        return {**base, "bash": "deny", "edit": "deny", **mcp}
    return {**base, "edit": "deny", "bash": {"*": "deny", **{f"{c}*": "allow" for c in (policy.bash_allow or SUMMARY_BASH)}},
            **mcp}


def global_mcp_names() -> list[str]:
    """MCP-серверы из глобального конфига OpenCode: их надо выключить, иначе у модели окажутся чужие инструменты."""
    import re
    names = []
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "opencode"
    for f in (base / "opencode.json", base / "opencode.jsonc"):
        try:
            text = re.sub(r"(?m)^\s*//.*$", "", f.read_text(encoding="utf-8"))
            names += list((json.loads(text).get("mcp") or {}).keys())
        except (OSError, ValueError):
            continue
    return names


class _Limit(Exception):
    pass


class OpenCode(Engine):
    name = "opencode"

    def available(self) -> bool:
        return shutil.which("opencode") is not None

    def env(self, policy: Policy) -> dict:
        perms = permissions(policy)
        # права и на верхнем уровне, и на агенте build: права агента из глобального конфига иначе перекрыли бы наши
        content = {"$schema": "https://opencode.ai/config.json", "permission": perms,
                   "agent": {"build": {"permission": perms}},
                   "mcp": {name: {"enabled": False} for name in global_mcp_names()}}
        if policy.mcp and policy.mode is not Mode.FIX:
            # НЕ ПРОВЕРЕНО ВЖИВУЮ: MCP-инструменты OpenCode зовутся <сервер>_<инструмент>; права — в permissions()
            content["mcp"].update({m.name: {**m.definition, "enabled": True} if m.definition else
                                   {"type": "remote", "url": m.url, "enabled": True,
                                    "headers": {"Authorization": f"Bearer {open(m.token_file).read().strip()}"}}
                                   for m in policy.mcp})
        own = policy.host and policy.mode is not Mode.FIX
        env = dict(os.environ, OPENCODE_DISABLE_PROJECT_CONFIG="1", OPENCODE_PURE="1", OPENCODE_CONFIG_CONTENT=json.dumps(content))
        if not own:  # навыки pullwarden идут в промпте; свои навыки агента — только если разрешены и не в fix
            env.update(OPENCODE_DISABLE_EXTERNAL_SKILLS="1", OPENCODE_DISABLE_CLAUDE_CODE_SKILLS="1")
        return env

    def run(self, prompt: str, policy: Policy, model: str = "", raw_path: str = "", timeout: int = 3600) -> Result:
        res = Result(text="", raw_path=raw_path)
        parts: list[str] = []
        seen: set = set()

        def on_event(ev):
            part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
            if ev.get("type") == "error":
                err = ev.get("error") or {}
                raise RuntimeError(f"opencode: {(err.get('data') or {}).get('message') or err.get('name') or ev}")
            if ev.get("type") == "text" and part.get("text"):
                parts.append(part["text"])
            if isinstance(part.get("cost"), (int, float)):
                res.cost += part["cost"]
            if part.get("type") == "tool":  # проверено вживую (1.18): tool_use, state.status completed | error
                st = part.get("state") or {}
                inp = st.get("input") or {}
                what = f"{part.get('tool')} {inp.get('filePath') or inp.get('command') or inp.get('path') or inp.get('pattern') or ''}".strip()
                if part.get("tool") == "task" and part.get("callID") not in seen:
                    seen.add(part.get("callID"))
                    res.subagents.append(str(inp.get("subagent_type") or "general"))
                    if len(res.subagents) > policy.subagents:
                        raise _Limit()
                if st.get("status") == "error":
                    err = str(st.get("error") or "")
                    if "prevents you from using" in err or "permission" in err.lower():
                        res.denied.append(what)
                    else:
                        res.errors.append(f"{what[:120]} → {' '.join(err.split())[:160]}")
                elif st.get("status") == "completed" and part.get("tool") in ("edit", "write"):
                    from .. import util
                    util.progress(f"  → {part['tool']} {inp.get('filePath', '')}")

        hidden = tempfile.mkdtemp(prefix="pullwarden-shadow-")
        moved = []
        try:
            for name in SHADOW:  # плагины и конфиг из ветки — не для нашего запуска
                src = os.path.join(policy.workdir, name)
                if os.path.lexists(src):
                    shutil.move(src, os.path.join(hidden, name))
                    moved.append(name)
            cmd = [shutil.which("opencode") or "opencode", "run", "--format", "json", "--agent", "build", "--dir", policy.workdir] + (["-m", model] if model else []) + [prompt]
            try:
                code = stream(cmd, policy.workdir, self.env(policy), None, raw_path, timeout, on_event)
            except _Limit:
                res.error = _t("превышен лимит субагентов ({}): {}", policy.subagents, ', '.join(res.subagents))
                code = 0
        finally:
            for name in moved:
                shutil.move(os.path.join(hidden, name), os.path.join(policy.workdir, name))
            shutil.rmtree(hidden, ignore_errors=True)
        res.text = "".join(parts)
        if code and not res.text:
            raise RuntimeError(_t("opencode завершился с кодом {} без ответа", code))
        return res

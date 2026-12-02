"""Claude Code (`claude -p`). Права — флагами CLI; проверены живыми тестами (tests/live_permissions.py):
— без пути Read/Grep/Glob работают только внутри рабочего каталога, вне его отклоняются;
— --tools задаёт белый список встроенных инструментов, --disallowedTools без пути убирает инструмент из сессии;
— «читающие» Bash-команды (cat, git grep) Claude Code выполняет без разрешения и по любому пути, поэтому в FIX Bash нет.
"""
import json
import os
import re
import shutil
import sys
import tempfile

from . import SUMMARY_BASH, Engine, Mode, Policy, Result
from ._proc import stream
from ..i18n import _t

# всегда закрыто: публикация наружу, планировщики; секреты в ~ — явно, поверх того, что вне рабочего каталога Claude Code
# и так не читает без разрешения. Субагенты (Agent) — только в ревью и только при лимите > 0: права они наследуют
DENY = ("NotebookEdit,WebFetch,WebSearch,Workflow,CronCreate,CronDelete,RemoteTrigger,ScheduleWakeup,PushNotification,"
        "SendMessage,EnterWorktree,ExitWorktree,DesignSync,Artifact,ArtifactComments,ArtifactData,PowerShell,Monitor," + ",".join(f"Read(~/{d}/**)" for d in (".ssh", ".config", ".aws", ".gnupg", ".docker", ".kube",
                                                            ".secrets", ".local/share", ".npmrc", ".pypirc")) +
        ",Read(~/.netrc),Read(~/.git-credentials)")
FILE_TOOLS = {Mode.REVIEW: "Read,Grep,Glob", Mode.FIX: "Read,Grep,Glob,Edit,Write"}
# большие выводы инструментов Claude Code сохраняет вне рабочего каталога и читает их сам — без этого он слепнет
OWN_OUTPUTS = ("~/.claude/projects/*/*/tool-results/**", "//private/tmp/claude-*/**", "//tmp/claude-*/**")


def _path(p: str) -> str:
    """Путь в правиле Claude Code: «~/…» как есть, абсолютный — через «//» (одиночный «/» значит «от файла настроек»).
    Windows (НЕ ПРОВЕРЕНО вживую): C:\\Users\\x → //c/Users/x — правила путей у Claude Code в POSIX-форме."""
    if p.startswith("~") or p.startswith("//"):
        return p
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    if m:
        return f"//{m.group(1).lower()}/" + m.group(2).replace("\\", "/")
    return "/" + p


class _Limit(Exception):
    pass


class Claude(Engine):
    name = "claude"

    def available(self) -> bool:
        return shutil.which("claude") is not None

    def flags(self, policy: Policy) -> list[str]:
        wt = os.path.realpath(policy.workdir)
        extra = policy.mode is not Mode.FIX  # в fix правят код: ни навыков со скриптами, ни субагентов, ни MCP
        skill = extra and (policy.host or bool(policy.plugins))
        agents = policy.mode is Mode.REVIEW and policy.subagents > 0
        deny = DENY + "".join(f",Read({_path(p)})" for p in policy.deny_read) + ("" if agents else ",Agent,Task")
        deny += "" if skill else ",Skill"
        allow = [f"Read({_path(p)})" for p in (*policy.read_extra, *OWN_OUTPUTS)]
        allow += ["Skill"] if skill else []
        allow += ["Agent", "Task"] if agents else []
        if extra:
            allow += [f"mcp__{m.name}__{t}" for m in policy.mcp for t in m.read_tools]
            deny += "".join(f",Read({_path(m.token_file)})" for m in policy.mcp if m.token_file)
        extra_tools = (",Skill" if skill else "") + (",Agent" if agents else "")
        if policy.mode in FILE_TOOLS:
            allow.append(f"Read({_path(wt)}/**)")
            if policy.mode is Mode.FIX:
                allow += [f"Edit({_path(wt)}/**)", f"Write({_path(wt)}/**)"]
                # .git worktree — ссылка на репозиторий: подмена увела бы git pullwarden в чужой репозиторий
                deny += "".join(f",{t}({_path(wt)}/{p})" for t in ("Edit", "Write") for p in (".git", "**/.git", "**/.git/**"))
            deny += ",Bash" + ("" if policy.mode is Mode.FIX else ",Edit,Write")
            return ["--tools", FILE_TOOLS[policy.mode] + extra_tools, "--allowedTools", ",".join(allow),
                    "--disallowedTools", deny]
        # SUMMARY: из команд — только чтение PR через gh; ни git, ни gh api
        allow += [f"Bash({c}:*)" for c in SUMMARY_BASH]
        return ["--tools", "Read,Grep,Glob,Bash" + extra_tools, "--allowedTools", ",".join(allow),
                "--disallowedTools", deny + ",Write,Edit"]

    @staticmethod
    def mcp_config(policy: Policy) -> dict:
        """Сервер из настроек человека — как есть. Свой (по url) — через маленький Python-запускатель: читает токен из
        файла и запускает npx mcp-remote с заголовком. Токена нет ни в аргументах, ни в окружении модели."""
        launcher = ("import subprocess, sys, shutil; t = open(sys.argv[1], encoding='utf-8').read().strip(); "
                    "sys.exit(subprocess.call([shutil.which('npx') or 'npx', '-y', 'mcp-remote@0.1.17', sys.argv[2], "
                    "'--header', 'Authorization: Bearer ' + t]))")
        return {"mcpServers": {m.name: m.definition or {"type": "stdio", "command": sys.executable,
                                                        "args": ["-c", launcher, m.token_file, m.url]}
                               for m in policy.mcp}}

    def run(self, prompt: str, policy: Policy, model: str = "", raw_path: str = "", timeout: int = 3600) -> Result:
        # dontAsk: всё, что не разрешено явно, — отказ; режим из ~/.claude/settings.json (bypassPermissions…) не действует
        # без своих настроек — ни хуков, ни плагинов, ни прав человека (проверено вживую: с «user» хуки срабатывают);
        # «как на хосте» — его настройки уровня user; настройки проекта не берутся никогда: в worktree они из ветки PR
        extra = policy.mode is not Mode.FIX
        cmd = [shutil.which("claude") or "claude", "-p", "--permission-mode", "dontAsk",
               "--setting-sources", "user" if policy.host and extra else "",
               "--strict-mcp-config", "--output-format", "stream-json",
               "--verbose", *self.flags(policy)] + (["--model", model] if model else [])
        for d in policy.plugins if extra else []:
            cmd += ["--plugin-dir", d]
        mcp = policy.mcp if extra else []
        if mcp:
            fd, mcp_path = tempfile.mkstemp(suffix=".json")
            with os.fdopen(fd, "w") as f:
                json.dump(self.mcp_config(policy), f)
            cmd += ["--mcp-config", mcp_path]
        # MCP трекера может ждать Touch ID человека для токена: 30 с по умолчанию не хватит
        env = dict(os.environ, CLAUDE_CODE_DISABLE_BACKGROUND_TASKS="1", MCP_TIMEOUT="180000")
        res = Result(text="", raw_path=raw_path)
        uses: dict[str, str] = {}  # id вызова → что вызывали: в отказе Claude Code пишет только имя инструмента

        def on_event(ev):
            msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
            for b in msg.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    inp = b.get("input") or {}
                    uses[b.get("id")] = f"{b.get('name')} {inp.get('command') or inp.get('file_path') or inp.get('path') or ''}".strip()
                    if b.get("name") in ("Agent", "Task"):
                        res.subagents.append(str(inp.get("subagent_type") or "general-purpose"))
                        if len(res.subagents) > policy.subagents:
                            raise _Limit()
            for b in msg.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                    c = b.get("content")
                    c = " ".join(x.get("text", "") for x in c if isinstance(x, dict)) if isinstance(c, list) else str(c or "")
                    if not any(m in c for m in ("Permission", "requires approval", "denied", "deny rule")):
                        res.errors.append(f"{uses.get(b.get('tool_use_id'), '?')[:120]} → {' '.join(c.split())[:160]}")
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Edit", "Write"):
                    from .. import util
                    util.progress(f"  → {b['name']} {(b.get('input') or {}).get('file_path', '')}")
            if ev.get("type") == "system" and ev.get("subtype") == "permission_denied":
                res.denied.append(uses.get(ev.get("tool_use_id")) or str(ev.get("tool_name") or "?"))
            elif ev.get("type") == "result":
                res.text = ev.get("result") or res.text
                res.cost = ev.get("total_cost_usd") or res.cost
                if ev.get("is_error"):
                    res.error = str(ev.get("result") or ev.get("subtype") or "is_error")

        try:
            code = stream(cmd, policy.workdir, env, prompt, raw_path, timeout, on_event)
        except _Limit:  # stream уже погасил агента вместе с субагентами
            res.error = _t("превышен лимит субагентов ({}): {}", policy.subagents, ', '.join(res.subagents))
            return res
        finally:
            if mcp:
                os.unlink(mcp_path)
        if code and not res.text:
            raise RuntimeError(_t("claude завершился с кодом {} без ответа (таймаут {} с?)", code, timeout))
        return res

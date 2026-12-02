"""Что установлено у человека на хосте: MCP-серверы, плагины, навыки — так, как их видит сам движок в каталоге клона.

MCP Claude Code: user — ~/.claude.json mcpServers; project — <клон>/.mcp.json; local — ~/.claude.json
projects[<клон>].mcpServers. При одном имени побеждает более узкая область (local > project > user), как у Claude Code.
Файлы клона, а не worktree: в worktree лежит ветка PR, и её .mcp.json — чужие данные.
MCP OpenCode: ~/.config/opencode/opencode.json(c) и <клон>/opencode.json(c), ключ mcp.
"""
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from .i18n import _t

# плагины, которые советуем для ревью: агенты под разные стороны PR; ставит человек из меню, ничего не встроено
RECOMMENDED = {"pr-review-toolkit@claude-plugins-official":
               "агенты ревью от Anthropic: code-reviewer, silent-failure-hunter, pr-test-analyzer и др."}
# инструменты MCP только на чтение — по имени; права Claude Code понимают такие шаблоны (проверено вживую)
READ_PATTERNS = ["get_*", "list_*", "search_*", "find_*", "read_*"]


@dataclass
class Server:
    name: str
    scope: str        # user | project | local (claude), global | project (opencode)
    definition: dict  # как в конфиге движка: передаётся ему как есть, pullwarden её не разбирает


def _json(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    if path.suffix == ".jsonc":
        text = re.sub(r"(?m)^\s*//.*$", "", text)
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def servers(engine: str, clone: str) -> dict[str, Server]:
    clone = os.path.realpath(os.path.expanduser(clone))
    found: dict[str, Server] = {}
    if engine == "codex":
        return {}  # codex запускается без конфига человека (--ignore-user-config): его MCP недоступны и не нужны
    if engine == "claude":
        home = _json(Path.home() / ".claude.json")
        layers = [("user", home.get("mcpServers")), ("project", _json(Path(clone) / ".mcp.json").get("mcpServers")),
                  ("local", ((home.get("projects") or {}).get(clone) or {}).get("mcpServers"))]
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "opencode"
        layers = [("global", {**_json(base / "opencode.json").get("mcp", {}), **_json(base / "opencode.jsonc").get("mcp", {})}),
                  ("project", {**_json(Path(clone) / "opencode.json").get("mcp", {}),
                               **_json(Path(clone) / "opencode.jsonc").get("mcp", {})})]
    for scope, defs in layers:
        for name, d in (defs or {}).items():
            if isinstance(d, dict):
                found[name] = Server(name, scope, d)
    return found


@dataclass
class Plugin:
    id: str           # имя@маркетплейс
    path: str         # каталог установленного плагина; "" — не установлен
    scope: str        # user | project | local | "" (не установлен)
    note: str = ""
    enabled: bool = False  # включён у человека (виден в его обычной сессии)


def plugins(clone: str = "") -> list[Plugin]:
    """Установленные плагины Claude Code (видимые в этом клоне) и рекомендованные. Нет claude — пустой список."""
    clone = os.path.realpath(os.path.expanduser(clone)) if clone else ""
    try:
        r = subprocess.run([shutil.which("claude") or "claude", "plugin", "list", "--json"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
        data = json.loads(r.stdout) if r.returncode == 0 else []
        installed = data.get("installed", []) if isinstance(data, dict) else data  # с --available — словарь
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        installed = []
    out: dict[str, Plugin] = {}
    for p in installed:
        if p.get("id", "").endswith("@builtin") or not p.get("installPath"):
            continue  # встроенные в сам Claude Code: они есть всегда, выбирать нечего
        if p.get("scope") in ("project", "local") and p.get("projectPath") and os.path.realpath(p["projectPath"]) != clone:
            continue  # установлен для другого проекта
        out[p["id"]] = Plugin(p["id"], p.get("installPath") or "", p.get("scope") or "user",
                              enabled=bool(p.get("enabled") or p.get("projectEnabled")))
    for pid, note in RECOMMENDED.items():
        out.setdefault(pid, Plugin(pid, "", "", note))
        out[pid].note = note
    return list(out.values())


def install(plugin_id: str, scope: str, clone: str) -> str:
    """Штатная установка Claude Code. local/project — для клона (команда идёт из его каталога)."""
    r = subprocess.run([shutil.which("claude") or "claude", "plugin", "install", plugin_id, "--scope", scope],
                       cwd=os.path.expanduser(clone), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=300)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:] or _t("claude plugin install: код {}", r.returncode))
    return (r.stdout or _t("установлено")).strip().splitlines()[-1]


def plugin_agents(path: str) -> list[str]:
    """Агенты плагина: «плагин:имя» — так их видит инструмент Agent."""
    root = Path(path)
    meta = _json(root / ".claude-plugin" / "plugin.json")
    prefix = meta.get("name") or root.parent.name
    names = []
    for f in sorted((root / "agents").glob("*.md")):
        m = re.search(r"(?m)^name:\s*(\S+)", f.read_text(encoding="utf-8", errors="replace")[:2000])
        names.append(f"{prefix}:{m.group(1) if m else f.stem}")
    return names


def skill_dirs(clone: str = "") -> list[str]:
    """Навыки (папки с SKILL.md) у человека: свои, общие для агентов и из установленных плагинов."""
    roots = [Path.home() / ".claude" / "skills", Path.home() / ".agents" / "skills"]
    roots += [Path(p.path) / "skills" for p in plugins(clone) if p.path]
    found = []
    for root in roots:
        found += [str(d) for d in sorted(root.glob("*")) if (d / "SKILL.md").is_file()]
    return found


def for_run(repo) -> tuple[list[str], list, list[str], list[str]]:
    """Что подключить к запуску агента по репозиторию: (каталоги плагинов, MCP-серверы, агенты плагинов, проблемы).
    Плагины — только Claude Code. MCP — только при «как на хосте», инструменты по READ_PATTERNS."""
    from .engines import Mcp
    dirs, agents, problems = [], [], []
    if repo.engine == "claude":
        known = {p.id: p for p in plugins(repo.path)}
        wanted = list(repo.plugins)
        if repo.host:  # плагины, включённые для этого проекта: из worktree Claude Code их не увидит
            wanted += [p.id for p in known.values() if p.enabled and p.scope in ("project", "local")]
        for pid in dict.fromkeys(wanted):
            p = known.get(pid)
            if not (p and p.path):
                problems.append(_t("плагин {} не установлен — меню: «плагины для ревью»", pid))
                continue
            dirs.append(p.path)
            agents += plugin_agents(p.path)
    mcp = [Mcp(s.name, READ_PATTERNS, definition=s.definition) for s in servers(repo.engine, repo.path).values()] if repo.host else []
    return dirs, mcp, agents, problems

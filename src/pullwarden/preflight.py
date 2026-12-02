"""Проверка окружения до запуска: чего не хватает — сказать сразу и что поставить, а не падать посреди прогона.

Ничего не предполагаем установленным: ни gh, ни движок, ни трекер (его может не быть вовсе или быть не YouTrack)."""
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import engines
from .config import Config, Repo

INSTALL = {
    "git": "https://git-scm.com/downloads",
    "gh": "https://cli.github.com, затем `gh auth login`",
    "claude": "https://docs.claude.com/claude-code (npm i -g @anthropic-ai/claude-code)",
    "opencode": "https://opencode.ai/docs (npm i -g opencode-ai)",
    "codex": "https://developers.openai.com/codex (npm i -g @openai/codex), затем `codex login`",
    "npx": "Node.js (https://nodejs.org): MCP-сервер трекера запускается через npx mcp-remote",
}


@dataclass
class Check:
    what: str
    ok: bool
    hint: str = ""


def _run(*cmd: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None


def tool(name: str) -> Check:
    return Check(name, shutil.which(name) is not None, f"нет `{name}`: {INSTALL.get(name, 'установи и добавь в PATH')}")


def gh_auth() -> Check:
    if not shutil.which("gh"):
        return tool("gh")
    r = _run("gh", "auth", "status")
    return Check("gh: вход в GitHub", bool(r and r.returncode == 0), "gh не авторизован: `gh auth login`")


def repo_checks(repo: Repo) -> list[Check]:
    out = [Check(f"{repo.name}: клон {repo.path}", Path(repo.path).is_dir(), "нет каталога — поправь path в конфиге")]
    if out[0].ok:
        r = _run("git", "-C", repo.path, "rev-parse", "--git-dir")
        out.append(Check(f"{repo.name}: git-репозиторий", bool(r and r.returncode == 0), "path — не git-репозиторий"))
        remotes = (_run("git", "-C", repo.path, "remote", "-v") or subprocess.CompletedProcess([], 1, "", "")).stdout
        out.append(Check(f"{repo.name}: remote на GitHub", repo.name.lower() in remotes.lower() and "github" in remotes.lower(),
                         "в клоне нет remote на github.com/" + repo.name + ": сейчас поддерживается только GitHub"))
    from . import skills
    for name in repo.skills + repo.fix_skills:
        try:
            skills.load(name)
            out.append(Check(f"{repo.name}: навык {name}", True))
        except ValueError as e:
            out.append(Check(f"{repo.name}: навык {name}", False, str(e)))
    if out[0].ok and shutil.which("git"):
        r = subprocess.run(["git", "ls-remote", "--exit-code", f"https://github.com/{repo.name}.git", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                           env=dict(__import__("os").environ, GIT_TERMINAL_PROMPT="0"))
        out.append(Check(f"{repo.name}: git по HTTPS к GitHub", r.returncode == 0,
                         "git не достаёт https://github.com/" + repo.name + ": `gh auth setup-git` (fetch и push идут по HTTPS)"))
    eng = engines.get(repo.engine)
    out.append(Check(f"{repo.name}: движок {repo.engine}", eng.available(), INSTALL.get(repo.engine, "")))
    if repo.engine == "claude" and eng.available():
        from . import hostenv
        problems = hostenv.for_run(repo)[3]
        out += [Check(f"{repo.name}: {p.split(' — ')[0]}", False, p.split(" — ", 1)[-1]) for p in problems]
    for f in (repo.review_prompt, repo.review_extra, repo.fix_extra):
        if f:
            out.append(Check(f"{repo.name}: файл промпта {f}", Path(f).expanduser().is_file(), "нет файла"))
    return out


def fix_checks(repo: Repo) -> list[Check]:
    out = []
    for chk in repo.checks:
        exe = (chk.get("cmd") or [""])[0]
        found = bool(exe) and (shutil.which(exe) is not None or Path(exe).is_file())
        out.append(Check(f"{repo.name}: проверка {exe}", found, f"нет `{exe}` из [[repo]] checks — без неё fix не запушит правки"))
    return out


def tracker_checks(cfg: Config) -> list[Check]:
    t = cfg.tracker
    if t.kind == "none":
        return [Check("трекер: не используется", True)]
    repo = cfg.repos[0] if cfg.repos else None
    if t.server:
        from . import hostenv
        found = repo and t.server in hostenv.servers(repo.engine, repo.path)
        return [Check(f"трекер: MCP-сервер {t.server}", bool(found),
                      f"нет в настройках {repo.engine if repo else 'движка'} для этого проекта — меню → Трекер → сервер")]
    out = [Check("трекер: MCP-сервер", bool(t.url), "выбери сервер трекера в меню (Трекер → сервер)")]
    if t.kind == "mcp":
        out.append(Check("трекер: read_tools и prompt_file", bool(t.read_tools and t.prompt_file),
                         "для kind = mcp нужны read_tools (только чтение) и prompt_file (что проверять)"))
    if any(r.engine == "claude" for r in cfg.repos[:1]):
        out.append(tool("npx"))
    if t.token_cmd:
        exe = t.token_cmd[0]
        out.append(Check(f"трекер: команда токена {exe}", shutil.which(exe) is not None or Path(exe).expanduser().is_file(),
                         f"нет `{exe}` из [tracker] token_cmd"))
    else:
        out.append(Check("трекер: token_cmd", False, "нет [tracker] token_cmd — откуда брать токен"))
    if t.prompt_file:
        out.append(Check(f"трекер: инструкция {t.prompt_file}", Path(t.prompt_file).expanduser().is_file(), "нет файла prompt_file"))
    return out


def need(cmd: str, cfg: Config, repos: list[Repo]) -> list[Check]:
    checks = [tool("git"), gh_auth()]
    for r in repos:
        checks += repo_checks(r)
        if cmd == "fix":
            checks += fix_checks(r)
    if cmd == "morning":
        checks += tracker_checks(cfg)
        if cfg.repos and cfg.repos[0].engine == "codex":
            checks.append(Check("сводка: движок codex", False, "сводку пишет движок первого репозитория, а codex её не умеет "
                                "(gh в его песочнице не ограничить чтением) — поставь первым репозиторий с claude или opencode"))
    return checks


def require(cmd: str, cfg: Config, repos: list[Repo]) -> None:
    bad = [c for c in need(cmd, cfg, repos) if not c.ok]
    if bad:
        raise RuntimeError("не хватает окружения:\n" + "\n".join(f"  - {c.what}: {c.hint}" for c in bad))

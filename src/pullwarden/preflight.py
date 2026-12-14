"""Проверка окружения до запуска: чего не хватает — сказать сразу и что поставить, а не падать посреди прогона.

Ничего не предполагаем установленным: ни gh, ни движок, ни трекер (его может не быть вовсе или быть не YouTrack)."""
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import engines, github
from .config import Config, Repo
from .i18n import _t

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
    return Check(name, shutil.which(name) is not None, _t("нет `{}`: {}", name, _t(INSTALL.get(name, _t("установи и добавь в PATH")))))


def gh_auth() -> Check:
    if not shutil.which("gh"):
        return tool("gh")
    r = _run("gh", "auth", "status")
    return Check(_t("gh: вход в GitHub"), bool(r and r.returncode == 0), _t("gh не авторизован: `gh auth login`"))


def repo_checks(repo: Repo) -> list[Check]:
    out = [Check(_t("{}: клон {}", repo.name, repo.path), Path(repo.path).is_dir(), _t("нет каталога — поправь path в конфиге"))]
    if out[0].ok:
        r = _run("git", "-C", repo.path, "rev-parse", "--git-dir")
        out.append(Check(_t("{}: git-репозиторий", repo.name), bool(r and r.returncode == 0), _t("path — не git-репозиторий")))
        remotes = (_run("git", "-C", repo.path, "remote", "-v") or subprocess.CompletedProcess([], 1, "", "")).stdout
        out.append(Check(_t("{}: remote на GitHub", repo.name), repo.name.lower() in remotes.lower() and "github" in remotes.lower(),
                         _t("в клоне нет remote на github.com/") + repo.name + _t(": сейчас поддерживается только GitHub")))
    from . import skills
    for name in repo.skills + repo.fix_skills:
        try:
            skills.load(name)
            out.append(Check(_t("{}: навык {}", repo.name, name), True))
        except ValueError as e:
            out.append(Check(_t("{}: навык {}", repo.name, name), False, str(e)))
    if out[0].ok and shutil.which("git"):
        r = subprocess.run(["git", "ls-remote", "--exit-code", f"https://github.com/{repo.name}.git", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                           env=dict(__import__("os").environ, GIT_TERMINAL_PROMPT="0"))
        out.append(Check(_t("{}: git по HTTPS к GitHub", repo.name), r.returncode == 0,
                         _t("git не достаёт https://github.com/") + repo.name + _t(": `gh auth setup-git` (fetch и push идут по HTTPS)")))
    eng = engines.get(repo.engine)
    out.append(Check(_t("{}: движок {}", repo.name, repo.engine), eng.available(), _t(INSTALL.get(repo.engine, ""))))
    if repo.engine == "claude" and eng.available():
        from . import hostenv
        problems = hostenv.for_run(repo)[3]
        out += [Check(f"{repo.name}: {p.split(' — ')[0]}", False, p.split(" — ", 1)[-1]) for p in problems]
    for f in (repo.review_prompt, repo.review_extra, repo.fix_extra):
        if f:
            out.append(Check(_t("{}: файл промпта {}", repo.name, f), Path(f).expanduser().is_file(), _t("нет файла")))
    return out


def fix_checks(repo: Repo) -> list[Check]:
    out = []
    for chk in repo.checks:
        exe = (chk.get("cmd") or [""])[0]
        found = bool(exe) and (shutil.which(exe) is not None or Path(exe).is_file())
        out.append(Check(_t("{}: проверка {}", repo.name, exe), found, _t("нет `{}` из [[repo]] checks — без неё fix не запушит правки", exe)))
    return out


def tracker_checks(cfg: Config) -> list[Check]:
    t = cfg.tracker
    if t.kind == "none":
        return [Check(_t("трекер: не используется"), True)]
    repo = cfg.repos[0] if cfg.repos else None
    if t.server:
        from . import hostenv
        found = repo and t.server in hostenv.servers(repo.engine, repo.path)
        return [Check(_t("трекер: MCP-сервер {}", t.server), bool(found),
                      _t("нет в настройках {} для этого проекта — меню → Трекер → сервер", repo.engine if repo else _t("движка")))]
    out = [Check(_t("трекер: MCP-сервер"), bool(t.url), _t("выбери сервер трекера в меню (Трекер → сервер)"))]
    if t.kind == "mcp":
        out.append(Check(_t("трекер: read_tools и prompt_file"), bool(t.read_tools and t.prompt_file),
                         _t("для kind = mcp нужны read_tools (только чтение) и prompt_file (что проверять)")))
    if any(r.engine == "claude" for r in cfg.repos[:1]):
        out.append(tool("npx"))
    if t.token_cmd:
        exe = t.token_cmd[0]
        out.append(Check(_t("трекер: команда токена {}", exe), shutil.which(exe) is not None or Path(exe).expanduser().is_file(),
                         _t("нет `{}` из [tracker] token_cmd", exe)))
    else:
        out.append(Check(_t("трекер: token_cmd"), False, _t("нет [tracker] token_cmd — откуда брать токен")))
    if t.prompt_file:
        out.append(Check(_t("трекер: инструкция {}", t.prompt_file), Path(t.prompt_file).expanduser().is_file(), _t("нет файла prompt_file")))
    return out


def need(cmd: str, cfg: Config, repos: list[Repo]) -> list[Check]:
    checks = [tool("git"), gh_auth()]
    for r in repos:
        checks += repo_checks(r)
        if cmd in ("fix", "auto"):
            checks += fix_checks(r)
    if cmd == "morning":
        checks += tracker_checks(cfg)
        if cfg.repos and cfg.repos[0].engine == "codex":
            checks.append(Check(_t("сводка: движок codex"), False, _t("сводку пишет движок первого репозитория, а codex её не умеет (gh в его песочнице не "
                                                                              "ограничить чтением) — поставь первым репозиторий с claude или opencode")))
    return checks


def require(cmd: str, cfg: Config, repos: list[Repo]) -> None:
    github.wait_online()
    bad = [c for c in need(cmd, cfg, repos) if not c.ok]
    if bad:
        raise RuntimeError(_t("не хватает окружения:\n") + "\n".join(f"  - {c.what}: {c.hint}" for c in bad))

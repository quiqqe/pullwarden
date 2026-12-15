"""Настройки: схема (подпись, секция, ключ, вид), варианты, проверка значений и запись в config.toml. Общие для меню
и команд `config get/set/unset/options`, `repo`, `plugin`, `prompt init` — меню и команды пишут конфиг одним кодом.

Запись построчная (tomledit): меняется только значение, комментарии остаются. Перед записью новый текст проверяется тем
же загрузчиком, что и при запуске, — сломанный конфиг не сохраняется. Правка «прочитать — изменить — записать» идёт под
замком файла конфига: две команды одновременно иначе потеряли бы одну из правок."""
import dataclasses
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import config, github, hostenv, i18n, skills, tomledit
from .i18n import _t

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


RULE_FILES = ["CLAUDE.md", "AGENTS.md", "GEMINI.md", ".cursorrules", "CONTRIBUTING.md", ".github/copilot-instructions.md"]
STATUS_KEYS = [("active", "в работе"), ("in_review", "на ревью"), ("ready_to_merge", "готовы к слитию"),
               ("done", "готово"), ("cancelled", "отменены")]
FIELD_KEYS = [("estimate", "оценка"), ("spent", "фактическое время"), ("returns", "возвраты с ревью"),
              ("cycle_time", "cycle time"), ("review_time", "время на ревью")]
_cache: dict = {}


def _gh_lines(*args: str) -> list[str]:
    """Строки ответа gh; нет gh, сети или прав — пустой список: значение всё равно можно вписать руками."""
    if args not in _cache:
        try:
            _cache[args] = [x for x in dict.fromkeys(github.gh(*args).splitlines()) if x]
        except (github.GhError, OSError):
            _cache[args] = []
    return _cache[args]


def repo_labels(cfg, r) -> list[str]:
    return _gh_lines("label", "list", "--repo", r.name, "--limit", "500", "--json", "name", "--jq", ".[].name")


def people(cfg, r) -> list[str]:
    """Авторы и ревьюеры последних PR во всех репозиториях конфига, самые активные первыми."""
    seen = Counter()
    for repo in cfg.repos:
        key = ("pr", "list", "--repo", repo.name, "--state", "all", "--limit", "200", "--json", "author,latestReviews",
               "--jq", ".[] | (.author.login, .latestReviews[].author.login)")
        if key not in _cache:
            try:
                _cache[key] = [x for x in github.gh(*key).splitlines() if x]
            except (github.GhError, OSError):
                _cache[key] = []
        seen.update(_cache[key])
    return [login for login, _ in seen.most_common()]


def me_first(cfg, r) -> list[str]:
    me = _gh_lines("api", "user", "--jq", ".login")
    return me + [x for x in people(cfg, r) if x not in me]


def models(cfg, r) -> list[str]:
    """Модели под движок, без списка в коде: новая модель появляется сама. claude — псевдонимы Claude Code (opus — всегда
    последний Opus) и версии Anthropic из открытого каталога models.dev (его же берёт OpenCode), новые первыми;
    opencode — `opencode models`; codex — `codex debug models`. "" — модель движка по умолчанию; нет сети — вписать руками."""
    key = ("models", r.engine)
    if key not in _cache:
        found = {"claude": lambda: ["opus", "sonnet", "haiku"] + anthropic_models(), "codex": codex_models}.get(r.engine, opencode_models)
        _cache[key] = [""] + found()
    return _cache[key]


def anthropic_models() -> list[str]:
    import urllib.request
    try:
        # стандартный заголовок urllib сайт режет (403)
        req = urllib.request.Request("https://models.dev/api.json", headers={"User-Agent": "pullwarden"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            found = json.load(resp)["anthropic"]["models"]
    except (OSError, ValueError, KeyError):
        return []
    return [k for k, v in sorted(found.items(), key=lambda kv: kv[1].get("release_date") or "", reverse=True)]


def codex_models() -> list[str]:
    """Каталог самого Codex (`codex debug models`): только видимые в его выборе модели."""
    try:
        out = subprocess.run(["codex", "debug", "models"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        return [m["slug"] for m in json.loads(out.stdout).get("models", []) if m.get("slug") and m.get("visibility") == "list"]
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return []


def opencode_models() -> list[str]:
    try:
        out = subprocess.run(["opencode", "models"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [x.strip() for x in out.stdout.splitlines() if "/" in x]


def rule_files(cfg, r) -> list[str]:
    root = Path(r.path)
    return [f for f in RULE_FILES if (root / f).is_file()] + sorted(
        str(p.relative_to(root)) for p in root.glob(".cursor/rules/*") if p.is_file())


def tracker_servers(cfg) -> list[str]:
    """MCP-серверы, которые видит движок первого репозитория в каталоге его клона: глобальный сервер другого проекта
    сюда не попадёт, local перекрывает глобальный с тем же именем."""
    if not cfg.repos:
        return []
    r = cfg.repos[0]
    return [""] + list(hostenv.servers(r.engine, r.path))


def skill_options(r) -> list[str]:
    home = str(Path.home())
    return skills.BUILTIN_REVIEW + [d.replace(home, "~", 1) for d in hostenv.skill_dirs(r.path)]


def all_statuses(cfg, r) -> list[str]:
    return list(dict.fromkeys(s for v in cfg.tracker.statuses.values() if isinstance(v, list) for s in v))


# (подпись, секция, ключ, вид). Виды: bool, int, str, path, cmd, time, people,
# ("choice", варианты) — по кругу; ("pick", варианты) — один из списка; ("multi", варианты) — галочки.
UI = [("Язык / Language", "ui", "language", ("choice", lambda cfg, r: list(i18n.LANGS)))]
GLOBAL = [
    ("Время запуска по расписанию", "schedule", "time", "time"),
    ("Дни запуска", "schedule", "days", ("multi", lambda cfg, r: DAYS)),
    ("День недельных метрик", "schedule", "weekly_day", ("choice", lambda cfg, r: DAYS)),
]
TEAM = [
    ("я (логин GitHub)", "team", "me", ("pick", me_first)),
    ("старший", "team", "senior", ("pick", people)),
    ("разработчики", "team", "devs", ("multi", people)),
    ("боты (не считаются в метриках)", "team", "bots", ("multi", people)),
    ("логины в трекере и имена", "team", "people", "people"),
]
TRACKER = [("трекер задач", "tracker", "kind", ("choice", lambda cfg, r: list(config.TRACKERS)))]
TRACKER_ON = [
    ("сервер трекера (MCP из настроек движка)", "tracker", "server", ("pick", lambda cfg, r: tracker_servers(cfg))),
    ("проект", "tracker", "project", "str"),
    ("задача «застряла» через, дней", "tracker", "stuck_days", "int"),
    ("статусы и поля задач (необязательно)", "tracker", "statuses", "statusfields"),
]
TRACKER_MCP = [
    ("инструменты чтения", "tracker", "read_tools", ("multi", lambda cfg, r: list(hostenv.READ_PATTERNS))),
    ("файл инструкции для трекера", "tracker", "prompt_file", "path"),
]
PER_REPO = [
    ("репозиторий на GitHub (owner/name)", "name", "str"),
    ("локальный клон", "path", "path"),
    ("движок", "engine", ("choice", lambda cfg, r: list(config.ENGINES))),
    ("модель", "model", ("pick", models)),
    ("брать PR только с лейблом", "label", ("pick", lambda cfg, r: [""] + repo_labels(cfg, r))),
    ("лейблы-статусы PR", "status_labels", ("multi", repo_labels)),
    ("файлы правил для ревью", "rules", ("multi", rule_files)),
    ("писать в GitHub", "comment", "bool"),
    ("пропускать draft", "skip_drafts", "bool"),
    ("не брать PR с лейблами", "skip_labels", ("multi", lambda cfg, r: r.status_labels or repo_labels(cfg, r))),
    ("лимит PR за прогон", "max_prs", "int"),
    ("большой PR, строк", "big_pr_lines", "int"),
    ("делить ревью на части по строк diff.patch с контекстом (0 — нет)", "part_lines", "int0"),
    ("частей на PR", "max_parts", "int"),
    ("лейбл при блокерах", "labels_on_blockers", ("pick", lambda cfg, r: [""] + (r.status_labels or repo_labels(cfg, r)))),
    ("лейбл, если можно мержить", "labels_on_merge_ok", ("pick", lambda cfg, r: [""] + (r.status_labels or repo_labels(cfg, r)))),
    ("маркер своих комментариев", "marker", "str"),
    ("как у меня на хосте (плагины, навыки, хуки, MCP)", "host", "bool"),
    ("плагины для ревью (Claude Code)", "plugins", "plugins"),
    ("субагентов на PR (0 — без них)", "subagents", "int0"),
    ("навыки ревью", "skills", ("multi", lambda cfg, r: skill_options(r))),
    ("навыки fix", "fix_skills", ("multi", lambda cfg, r: skill_options(r))),
    ("свой раздел «что проверить» (файл)", "review_prompt", "prompt"),
    ("дополнение к промпту ревью (файл)", "review_extra", "prompt"),
    ("дополнение к промпту fix (файл)", "fix_extra", "prompt"),
]


def write_checked(path: Path, text: str) -> None:
    """Через временный файл и проверку загрузчиком: прогон, читающий конфиг в этот момент, не увидит его пустым."""
    target = path.resolve()  # конфиг-симлинк (dotfiles) остаётся симлинком: пишем в настоящий файл
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        config.load(Path(tmp), need_repos=False)
    except (ValueError, FileNotFoundError):
        os.unlink(tmp)
        raise
    if target.exists():
        os.chmod(tmp, target.stat().st_mode & 0o777)  # права файла — как были (mkstemp дал бы 600)
    os.replace(tmp, target)


def save(cfg: config.Config, section: str, key: str, value, index: int) -> None:
    """index — номер [[repo]] в cfg; под замком репозиторий ищется заново по имени (см. _repo_index)."""
    name = cfg.repos[index].name if section == "repo" else ""
    edit(cfg, lambda text: tomledit.set_value(text, section, key, value, _repo_index(text, name) if name else index))


def _repo_index(text: str, name: str) -> int:
    """Номер [[repo]] с этим именем в тексте, прочитанном под замком: номер из конфига, загруженного раньше, мог
    устареть — другой процесс добавил или убрал репозиторий, и правка ушла бы в чужой."""
    import tomllib
    for i, r in enumerate(tomllib.loads(text).get("repo", [])):
        if str(r.get("name", "")).lower() == name.lower():
            return i
    raise ValueError(_t("репозитория {} уже нет в конфиге", name))


def prompt_template(key: str) -> str:
    if key == "review_prompt":
        from .review import SECTIONS
        start, end = SECTIONS[i18n.lang()]
        check = i18n.prompt("review").split(start, 1)[1].split(end, 1)[0]
        return (_t("Свой раздел «что проверить»: заменяет стандартный ниже. Формат ответа (блоки "
                   "комментариев, вердикт)\npullwarden допишет сам — его здесь не нужно.\n\n") + check.replace("`{head_ref}`", "`PR`").strip() + "\n")
    what = _t("ревью") if key == "review_extra" else _t("решения комментариев")
    return _t("Дополнение к промпту {}: правила и акценты команды, что игнорировать. Пиши обычным "
              "текстом.\n", what)


def git_out(*args: str) -> str:
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def current_value(cfg: config.Config, data: tuple):
    """Значение настройки после загрузки конфига — с умолчаниями, а не только то, что написано в файле."""
    sec, key, kind, idx, repo = data
    obj = repo if repo else {"ui": cfg.ui, "schedule": cfg.schedule, "tracker": cfg.tracker, "team": cfg.team}[sec]
    if kind == "statusfields":
        return obj.statuses, obj.fields
    if key.startswith(("statuses.", "fields.")):
        group, sub = key.split(".", 1)
        return getattr(obj, group).get(sub, [] if group == "statuses" else "")
    return getattr(obj, key)



SECTIONS = ("ui", "schedule", "team", "tracker")
GLOBAL_ROWS = UI + GLOBAL + TEAM + TRACKER + TRACKER_ON + TRACKER_MCP
TRUE = ("true", "yes", "on", "1")
FALSE = ("false", "no", "off", "0")


@dataclasses.dataclass
class Setting:
    label: str
    section: str   # ui | schedule | team | tracker | repo
    key: str
    kind: object   # вид из таблиц выше; для полей вне меню — по типу: bool, int0, str, json
    index: int     # номер [[repo]]; -1 — таблица
    repo: config.Repo | None


def _repo(cfg: config.Config, name: str) -> tuple[int, config.Repo]:
    r = cfg.repo(name)
    return cfg.repos.index(r), r


def lookup(cfg: config.Config, key: str, repo: str = "") -> Setting:
    """Без repo ключ — `секция.ключ` (schedule.time); с repo — поле репозитория (model). Принимаются ровно поля config.py."""
    if repo:
        idx, r = _repo(cfg, repo)
        fields = {f.name: f for f in dataclasses.fields(config.Repo)}
        if key not in fields:
            raise ValueError(_t("у репозитория нет настройки {}; есть: {}", key, ", ".join(fields)))
        row = next((x for x in PER_REPO if x[1] == key), None)
        return Setting(row[0] if row else key, "repo", key, row[2] if row else _kind(getattr(r, key)), idx, r)
    section, _, name = key.partition(".")
    obj = {"ui": cfg.ui, "schedule": cfg.schedule, "team": cfg.team, "tracker": cfg.tracker}.get(section)
    if obj is None or name not in {f.name for f in dataclasses.fields(obj)}:
        known = [f"{s}.{f.name}" for s in SECTIONS for f in dataclasses.fields(type(getattr(cfg, s)))]
        raise ValueError(_t("нет настройки {}; есть: {} (настройки репозитория — с --repo)", key, ", ".join(known)))
    row = next((x for x in GLOBAL_ROWS if x[1] == section and x[2] == name), None)
    kind = row[3] if row and row[3] != "statusfields" else _kind(getattr(obj, name))
    return Setting(row[0] if row else key, section, name, kind, -1, None)


def _kind(value) -> str:
    return "bool" if isinstance(value, bool) else "int0" if isinstance(value, int) else "str" if isinstance(value, str) else "json"


def value_of(cfg: config.Config, s: Setting):
    """Значение после загрузки конфига — с умолчаниями, а не только то, что написано в файле."""
    return getattr(s.repo if s.repo else getattr(cfg, s.section), s.key)


def options(cfg: config.Config, s: Setting) -> list[str]:
    return list(s.kind[1](cfg, s.repo)) if isinstance(s.kind, tuple) else []


def parse(cfg: config.Config, s: Setting, raw: str):
    """Текст из командной строки или поля ввода → значение нужного типа; неверное — ValueError с подсказкой."""
    kind = s.kind[0] if isinstance(s.kind, tuple) else s.kind
    raw = raw.strip()
    if kind == "bool":
        if raw.lower() not in TRUE + FALSE:
            raise ValueError(_t("нужно true или false, а не «{}»", raw))
        return raw.lower() in TRUE
    if kind == "int":
        if not (raw.isdigit() and int(raw) > 0):
            raise ValueError(_t("нужно целое больше нуля, а не «{}»", raw))
        return int(raw)
    if kind == "int0":
        if not raw.isdigit():
            raise ValueError(_t("нужно целое 0 или больше, а не «{}»", raw))
        return int(raw)
    if kind == "time":
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", raw)
        if raw and not (m and int(m.group(1)) < 24 and int(m.group(2)) < 60):
            raise ValueError(_t("нужно ЧЧ:ММ, а не «{}»", raw))
        return f"{int(m.group(1)):02d}:{m.group(2)}" if raw else ""
    if kind == "path" and raw and not Path(raw).expanduser().exists():
        raise ValueError(_t("нет такого пути: {}", raw))
    if kind == "cmd":
        return _json(raw, list) if raw.startswith("[") else shlex.split(raw)
    if kind == "multi":
        got = _json(raw, list) if raw.startswith("[") else [x.strip() for x in raw.split(",") if x.strip()]
        if not all(isinstance(x, str) for x in got):
            raise ValueError(_t("нужен список строк, а не «{}»", raw))
        return got
    if kind == "choice":
        opts = options(cfg, s)
        if raw not in opts:
            raise ValueError(_t("нужно одно из: {}, а не «{}»", ", ".join(opts), raw))
        return raw
    if kind in ("json", "people", "plugins", "statusfields"):
        current = value_of(cfg, s)
        return _json(raw, type(current) if isinstance(current, (list, dict)) else object)
    return raw


def _json(raw: str, want: type):
    try:
        value = json.loads(raw)
    except ValueError:
        raise ValueError(_t("нужен JSON, а не «{}»", raw)) from None
    if want is not object and not isinstance(value, want):
        raise ValueError(_t("нужен JSON-список, а не «{}»", raw) if want is list else _t("нужен JSON-объект, а не «{}»", raw))
    return value


@contextmanager
def _locked(cfg: config.Config):
    from .util import RunLock
    target = cfg.path.resolve()
    lock = RunLock(target.with_name(target.name + ".lock"))
    for _ in range(100):
        if lock.acquire():
            break
        time.sleep(0.1)
    else:
        raise RuntimeError(_t("конфиг сейчас правит другой процесс: {}", target))
    try:
        yield target
    finally:
        lock.release()


def edit(cfg: config.Config, change) -> None:
    """change(текст конфига) → новый текст; под замком, со свежим чтением и проверкой загрузчиком."""
    with _locked(cfg) as target:
        write_checked(cfg.path, change(target.read_text(encoding="utf-8")))


def set_value(cfg: config.Config, s: Setting, value) -> list[str]:
    """Записать значение; вернуть заметки для человека (например, что расписание надо переустановить)."""
    if s.repo:
        edit(cfg, lambda text: tomledit.set_value(text, "repo", s.key, value, _repo_index(text, s.repo.name)))
    else:
        edit(cfg, lambda text: tomledit.set_value(text, s.section, s.key, value))
    return _notes(s)


def unset(cfg: config.Config, s: Setting) -> list[str]:
    """Убрать строку из файла: действует значение по умолчанию."""
    section, name = ("repo", s.repo.name) if s.repo else (s.section, "")

    def change(text: str) -> str:
        index = _repo_index(text, name) if name else -1
        out = tomledit.unset(text, section, s.key, index)
        if tomledit.get(out, section, s.key, index) is not None:
            # ключ записан не строкой «key = …» в своей секции, а подтаблицей ([tracker.statuses]) или через точку
            raise ValueError(_t("{} записан в конфиге отдельной таблицей — убери его вручную: {}", s.key, cfg.path))
        return out
    edit(cfg, change)
    return _notes(s)


def _notes(s: Setting) -> list[str]:
    from . import schedule
    if s.section == "schedule" and s.key in ("time", "days") and schedule.installed():
        return [_t("расписание в планировщике прежнее: pullwarden schedule install, чтобы применить")]
    return []


def origin_name(root: Path) -> str:
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", git_out("-C", str(root), "remote", "get-url", "origin"))
    return m.group(1) if m else ""


def add_repo(cfg: config.Config, path: str, name: str = "") -> str:
    """Репозиторий по пути к клону; owner/name по умолчанию — из origin. Файлы правил отмечаются те, что есть в клоне."""
    root = Path(path).expanduser()
    if not path or not (root / ".git").exists():
        raise ValueError(_t("не git-клон: «{}»", path))
    name = name or origin_name(root)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", name):
        raise ValueError(_t("нужно имя репозитория owner/name, а не «{}»", name))
    if name.lower() in (r.name.lower() for r in cfg.repos):
        raise ValueError(_t("{} уже есть", name))
    rules = [f for f in RULE_FILES if (root / f).is_file()]
    block = f"\n[[repo]]\nname = {tomledit.dump(name)}\npath = {tomledit.dump(path)}\nrules = {tomledit.dump(rules)}\n"
    edit(cfg, lambda text: text.rstrip("\n") + "\n" + block)
    return name


def remove_repo(cfg: config.Config, name: str) -> str:
    """Убрать [[repo]] из конфига; клон не трогается."""
    _, r = _repo(cfg, name)
    edit(cfg, lambda text: tomledit.remove_table(text, "repo", _repo_index(text, r.name)))
    return r.name


def prompt_default(repo: config.Repo, key: str) -> str:
    return str(config.config_path().parent / f"{repo.name.replace('/', '_')}-{key}.md").replace(str(Path.home()), "~", 1)


def prompt_init(cfg: config.Config, repo: str, key: str) -> Path:
    """Файл промпта из шаблона (если его нет) и путь к нему в настройке репозитория. Редактор не открывается."""
    if key not in ("review_prompt", "review_extra", "fix_extra"):
        raise ValueError(_t("промпт: review_prompt, review_extra или fix_extra, а не «{}»", key))
    s = lookup(cfg, key, repo)
    raw = value_of(cfg, s) or prompt_default(s.repo, key)
    p = Path(raw).expanduser()
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(prompt_template(key), encoding="utf-8")
    if value_of(cfg, s) != raw:
        set_value(cfg, s, raw)
    return p


def plugin_list(repo: config.Repo) -> list[dict]:
    return [dataclasses.asdict(p) | {"chosen": p.id in repo.plugins} for p in hostenv.plugins(repo.path)]


def plugin_install(cfg: config.Config, repo: str, plugin_id: str, scope: str) -> str:
    """Поставить плагин Claude Code штатно (`claude plugin install`) и отметить его для ревью этого репозитория."""
    s = lookup(cfg, "plugins", repo)
    if s.repo.engine != "claude":
        raise ValueError(_t("плагины есть только у движка claude; у opencode работают навыки"))
    if scope not in ("local", "project", "user"):
        raise ValueError(_t("область: local, project или user, а не «{}»", scope))
    out = hostenv.install(plugin_id, scope, s.repo.path)
    if plugin_id not in s.repo.plugins:
        set_value(cfg, s, s.repo.plugins + [plugin_id])
    return out

"""Командная строка pullwarden."""
import argparse
import json
import re
import shutil
import sys

from . import __version__, config, engines, schedule
from . import i18n
from .i18n import _t
from .util import RUN_TIMEOUT, Busy


class BadConfig(ValueError):
    """Конфиг не найден или не читается: код 2, error.code bad_config."""


def _load(**kw) -> config.Config:
    try:
        return config.load(**kw)
    except (FileNotFoundError, ValueError) as e:
        raise BadConfig(str(e)) from None


def _answer(args, result=None, code: int = 0, error: dict | None = None) -> int:
    """С --json — единственный JSON в stdout; без него ничего не печатает: текст для человека печатает команда."""
    if getattr(args, "json", False):
        from . import util
        print(json.dumps(util.answer(args.cmd, result, code, error), ensure_ascii=False, indent=1))
    return code


def cmd_config(args) -> int:
    path = config.config_path()
    if args.action == "init":
        if path.exists():
            raise ValueError(_t("уже есть: {}", path))
        if args.lang or (sys.stdin.isatty() and not args.json):
            i18n.set_lang(args.lang or ("ru" if input("Language / Язык: [1] English  [2] Русский: ").strip() == "2" else "en"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(config.example(), encoding="utf-8")
        if not args.json:
            print(_t("создан: {} — впиши свои репозитории", path))
        return _answer(args, {"path": str(path)})
    if args.action in ("get", "set", "unset", "options"):
        return _config_key(args)
    cfg = _load()
    if args.json:
        from .results import to_dict
        shown = to_dict(cfg)
        shown.pop("text", None)  # сырой конфиг: в нём аргументы token_cmd
        shown["tracker"]["token_cmd"] = cfg.tracker.token_cmd[:1]  # только программа: аргументы бывают секретом
        return _answer(args, shown)
    print(_t("конфиг: {}", cfg.path))
    for r in cfg.repos:
        print(_t("  {}  {}  движок {}{}{}{}", r.name, r.path, r.engine, ' ' + r.model if r.model else '', _t("  лейбл ") + r.label if r.label else '', '' if r.comment else _t("  (без записи в GitHub)")))
    print(_t("расписание: {} {}", cfg.schedule.time or _t("нет"), ','.join(cfg.schedule.days) if cfg.schedule.time else ''))
    return 0


def _config_key(args) -> int:
    from . import settings
    if not args.key:
        raise ValueError(_t("укажи настройку: schedule.time или с --repo — model"))
    cfg = _load(need_repos=False)
    st = settings.lookup(cfg, args.key, args.repo or "")
    shown = f"{st.repo.name} {st.key}" if st.repo else args.key
    repo = st.repo.name if st.repo else None
    value = settings.value_of(cfg, st)
    if (st.section, st.key) == ("tracker", "token_cmd"):
        value = value[:1]  # аргументы бывают секретом — как в config show --json
    if args.action == "get":
        if args.json:
            return _answer(args, {"key": args.key, "repo": repo, "value": value})
        print(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
        return 0
    if args.action == "options":
        kind = st.kind[0] if isinstance(st.kind, tuple) else st.kind
        result = {"key": args.key, "repo": repo, "kind": kind, "value": value,
                  "options": settings.options(cfg, st), "free": kind not in ("choice", "bool")}
        if args.json:
            return _answer(args, result)
        print(_t("{}: вид {}, сейчас {}", shown, kind, json.dumps(result["value"], ensure_ascii=False)))
        for o in result["options"]:
            print(f"  {o or '«»'}")
        return 0
    if args.action == "set":
        if args.value is None:
            raise ValueError(_t("укажи значение: pullwarden config set {} ЗНАЧЕНИЕ", args.key))
        value = settings.parse(cfg, st, args.value)
        notes = settings.set_value(cfg, st, value)
    else:
        value, notes = None, settings.unset(cfg, st)
    if args.json:
        return _answer(args, {"key": args.key, "repo": repo, "value": value, "notes": notes})
    print(_t("сохранено: {} → {}", shown, json.dumps(value, ensure_ascii=False)) if args.action == "set" else _t("убрано: {} (действует значение по умолчанию)", shown))
    for n in notes:
        print(n)
    return 0


def cmd_repo(args) -> int:
    from . import settings
    cfg = _load(need_repos=False)
    if args.action == "list":
        rows = [{"name": r.name, "path": r.path, "engine": r.engine, "model": r.model, "label": r.label, "comment": r.comment}
                for r in cfg.repos]
        if args.json:
            return _answer(args, {"repos": rows})
        for r in rows:
            print(f"{r['name']:<32} {r['path']}  {r['engine']} {r['model']}")
        return 0
    if not args.target:
        raise ValueError(_t("укажи путь к клону (add) или owner/name (remove)"))
    if args.action == "add":
        name = settings.add_repo(cfg, args.target, args.name or "")
        text = _t("добавлен {}", name)
    else:
        if not args.yes:
            raise ValueError(_t("удаление {} из конфига: повтори с --yes (клон не трогается)", args.target))
        name = settings.remove_repo(cfg, args.target)
        text = _t("{} убран из конфига (клон не тронут)", name)
    if args.json:
        return _answer(args, {"name": name})
    print(text)
    return 0


def cmd_plugin(args) -> int:
    from . import settings
    cfg = _load()
    if args.action == "list":
        rows = settings.plugin_list(_one_repo(cfg, args.repo))
        if args.json:
            return _answer(args, {"plugins": rows})
        for p in rows:
            print(f"{'[x]' if p['chosen'] else '[ ]'} {p['id']:<48} {p['scope'] or _t('не установлен')}")
        return 0
    if not args.id:
        raise ValueError(_t("укажи плагин: имя@маркетплейс"))
    out = settings.plugin_install(cfg, _one_repo(cfg, args.repo).name, args.id, args.scope)
    if args.json:
        return _answer(args, {"id": args.id, "scope": args.scope, "message": out})
    print(out)
    return 0


def cmd_doctor(args) -> int:
    from . import preflight
    try:
        cfg = config.load()
    except (FileNotFoundError, ValueError) as e:
        if not args.json:
            print(_t("  нет конфига: {}", e))
        cfg = None
    checks = [preflight.tool("git"), preflight.gh_auth()]
    if cfg:
        checks += [c for r in cfg.repos for c in preflight.repo_checks(r) + preflight.fix_checks(r)]
        checks += preflight.tracker_checks(cfg)
    else:
        checks += [preflight.Check(_t("движок {}", n), engines.get(n).available(), _t(preflight.INSTALL.get(n, ""))) for n in config.ENGINES]
    code = 0 if all(c.ok for c in checks) else 1
    if args.json:
        return _answer(args, {"config": cfg is not None, "checks": checks}, code)
    for c in checks:
        print(f"  {'ok ' if c.ok else _t('НЕТ')} {c.what}" + ("" if c.ok else f" — {c.hint}"))
    return code


def cmd_schedule(args) -> int:
    cfg = _load()
    # установленная команда (pipx), а не «python -m»: из планировщика пакет иначе не найдётся
    exe = shutil.which("pullwarden")
    base = [exe] if exe else [sys.executable, "-m", "pullwarden"]
    run, missed = base + ["morning", "--open"], base + ["morning", "--missed"]  # отчёт открывается сам
    from . import util
    if args.action in ("install", "remove") and util.running(util.lock_path()):
        # переустановка задачи launchd/systemd убила бы идущий по расписанию прогон посреди публикации
        raise Busy(_t("идёт прогон: менять расписание после него, иначе установка его оборвёт (pullwarden "
                           "watch)"))
    if args.action == "remove":
        text = schedule.remove()
        return _answer(args, {"message": text}) if args.json else print(text) or 0
    if not cfg.schedule.time:
        raise ValueError(_t("в конфиге нет [schedule] time"))
    if args.action == "show":
        p = schedule.plan(run, cfg.schedule.time, cfg.schedule.days, missed=missed)
        cron = schedule.cron_line(run, cfg.schedule.time, cfg.schedule.days) if p.kind == "cron" else ""
        if args.json:
            return _answer(args, {"kind": p.kind, "time": cfg.schedule.time, "days": cfg.schedule.days, "cron": cron,
                                  "files": {str(f): body for f, body in p.files.items()}, "commands": p.commands})
        print(_t("планировщик: {}", p.kind))
        if cron:
            print(cron)
        for f, body in p.files.items():
            print(f"--- {f}\n{body}")
        for c in p.commands:
            print("$ " + " ".join(c))
        return 0
    text = schedule.install(run, cfg.schedule.time, cfg.schedule.days, missed)
    return _answer(args, {"message": text}) if args.json else print(text) or 0


def _targets(args) -> list[str]:
    return list(args.targets) + ([args.prs] if args.prs else [])


def cmd_review(args) -> int:
    from . import preflight, prs, review
    cfg = _load()
    only = [cfg.repo(args.repo)] if args.repo else cfg.repos
    found = None
    if _targets(args):
        found = prs.parse(cfg, _targets(args), args.repo or "")
        repos = [r for r in cfg.repos if r.name in found]
    elif args.all:
        repos = only
    else:
        raise ValueError(_t("укажи PR (123, owner/name#123, ссылка) или --all (отбор по новым коммитам, как по расписанию)"))
    preflight.require("review", cfg, repos)
    return _run("review", args, lambda stamp: review.run(repos, found, args.dry, stamp, if_new=args.if_new))


def _run(kind: str, args, body, limit: int = RUN_TIMEOUT) -> int:
    """Прогон под guarded: путь к отчёту (или JSON), --open, код выхода по исходу (util.EXIT)."""
    from . import util
    from .review import state_dir
    o = util.guarded(kind, state_dir("reports"), body, wait=args.wait, dry=args.dry, limit=limit)
    if args.json:
        print(json.dumps(util.envelope(o), ensure_ascii=False, indent=1))
    else:
        print(_t("отчёт: {}", o.report))
    if args.open and o.report:
        util.open_file(o.report)
    return util.EXIT[o.status]


def _one_repo(cfg, name):
    if name:
        return cfg.repo(name)
    if len(cfg.repos) != 1:
        raise ValueError(_t("в конфиге несколько репозиториев — укажи --repo"))
    return cfg.repos[0]


def cmd_fix(args) -> int:
    from . import fix, preflight, prs
    cfg = _load()
    found = prs.parse(cfg, _targets(args), args.repo or "")
    if not found:
        raise ValueError(_t("укажи PR: 123, owner/name#123 или ссылку"))
    if len(found) > 1:
        raise ValueError(_t("fix за один вызов — PR одного репозитория"))
    name, numbers = next(iter(found.items()))
    repo = cfg.repo(name)
    preflight.require("fix", cfg, [repo])
    return _run("fix", args, lambda stamp: fix.run(repo, numbers, args.dry, stamp))


def _rounds(args) -> int:
    """Сколько кругов: --rounds N, --until-ready (0) или вопрос в терминале — так спрашивает и меню."""
    if args.rounds or args.until_ready:
        return args.rounds or 0
    if args.json or not sys.stdin.isatty():
        raise ValueError(_t("укажи --rounds N (не больше N кругов) или --until-ready (до готовности)"))
    from .auto import MAX_ROUNDS
    while True:
        text = input(_t("Сколько кругов «ревью → решение»? Число — не больше стольких, Enter — до готовности (не больше "
                        "{}): ", MAX_ROUNDS)).strip()
        if not text:
            return 0
        if text.isdigit() and int(text) > 0:
            return int(text)
        print(_t("нужно целое больше нуля или пусто"))


def cmd_auto(args) -> int:
    from . import auto, preflight, prs
    cfg = _load()
    found = prs.parse(cfg, _targets(args), args.repo or "")
    if not found:
        raise ValueError(_t("укажи PR: 123, owner/name#123 или ссылку"))
    if len(found) > 1:
        raise ValueError(_t("auto за один вызов — PR одного репозитория"))
    name, numbers = next(iter(found.items()))
    repo = cfg.repo(name)
    rounds = _rounds(args)
    preflight.require("auto", cfg, [repo])
    limit = RUN_TIMEOUT * (rounds or auto.MAX_ROUNDS)  # потолок прогона — на каждый круг, а не на все
    return _run("auto", args, lambda stamp: auto.run(repo, numbers, rounds, args.dry, stamp), limit)


def cmd_morning(args) -> int:
    from datetime import datetime
    from . import missed, morning, preflight
    cfg = _load()
    now = datetime.now()
    if args.missed:
        if not missed.due(cfg, now):
            return _answer(args, {"missed": "not_due"})
        missed.mark("asked", now)  # до окна: второй вход, пока окно висит, второго вопроса не даст
        if not missed.ask(cfg.schedule.time):
            if not args.json:
                print(_t("пропущенный прогон: не сегодня"))
            return _answer(args, {"missed": "declined"})
        args.open = True
    preflight.require("morning", cfg, cfg.repos)
    if not args.dry:
        missed.mark("ran", now)  # до прогона: вход в систему посреди двухчасового прогона не должен спросить о нём
    try:
        return _run("morning", args, lambda stamp: morning.run(cfg, True if args.weekly else None, args.dry, stamp))
    except Busy:
        if not args.dry:
            missed.mark("", now)  # прогон не состоялся: при входе спросить о нём, как о пропущенном
        raise


def cmd_prs(args) -> int:
    from concurrent.futures import ThreadPoolExecutor
    from . import github, prs
    from .review import load_seen
    cfg = _load()
    repos = [cfg.repo(args.repo)] if args.repo else cfg.repos
    me = github.me()  # как в review: иначе «проверен» в списке разошёлся бы с тем, что решит ревью
    seen = load_seen()
    with ThreadPoolExecutor(max_workers=4) as ex:  # каждый репозиторий — свой запрос к GitHub
        rows = [row for part in ex.map(lambda r: prs.listing(r, me, seen), repos) for row in part]
    if args.json:
        return _answer(args, {"prs": rows})
    for x in rows:
        checked = (_t("не дочитан") if x["unread"] else _t("проверен")) if x["reviewed_head"] == x["head"] else _t("ревью {}", x["reviewed_at"][:10]) if x["reviewed_at"] else ""
        print(f"{x['repo']}#{x['number']:<6} {'draft' if x['draft'] else '':<5} {x['author']:<14} {x['status_label'] or '—':<14} "
              f"{checked:<18} {x['title']}")
    return 0


def cmd_runs(args) -> int:
    from . import util
    from .review import state_dir
    rows = util.runs(state_dir("reports"), args.limit)
    if args.json:
        return _answer(args, {"runs": rows})
    if not rows:
        print(_t("прогонов ещё не было"))
    for x in rows:
        print(f"{x['id']:<32} {x['status']:<12} {x['report'] or ''}")
    return 0


def _latest(pattern: str):
    from .review import state_dir
    found = sorted(state_dir("reports").glob(pattern), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def cmd_watch(args) -> int:
    import time
    path = _latest("*.progress.log")
    if not path:
        print(_t("прогонов ещё не было"))
        return 1
    from . import util
    lock = util.lock_path()
    print(_t("== {} (Ctrl+C — выйти, прогон продолжится)", path.name))
    text = path.read_text(encoding="utf-8")
    print("\n".join(text.replace("== END ==\n", "").splitlines()[-40:]), flush=True)  # хвост, а не весь файл
    pos = len(text)
    try:
        while True:
            # выходим и по маркеру конца, и если прогона больше нет (убит, упал до маркера): иначе висели бы вечно
            if "== END ==" in text or not util.running(lock):
                print(_t("== прогон завершён") if "== END ==" in text else _t("== прогона нет (завершён или прерван)"))
                return 0
            time.sleep(1)
            text = path.read_text(encoding="utf-8")
            print(text[pos:].replace("== END ==\n", ""), end="", flush=True)
            pos = len(text)
    except KeyboardInterrupt:
        return 0


def cmd_report(args) -> int:
    from . import util
    from .review import state_dir
    reports = state_dir("reports")
    if args.id:
        if not re.fullmatch(r"[\w-]+", args.id):
            raise ValueError(_t("не id прогона: «{}» (смотри pullwarden runs)", args.id))
        rid = args.id
        path = util.report_for(reports, rid)
    else:
        path = _latest("*.md")
        rid = path.stem.removesuffix("-crash") if path else ""
    if args.json:
        saved = reports / f"{rid}.json"
        if not rid or not saved.exists():
            raise ValueError(_t("у прогона {} нет JSON-итога", rid or "—"))
        print(saved.read_text(encoding="utf-8"))
        return 0
    if not path and args.id:
        raise ValueError(_t("отчёта {} нет (смотри pullwarden runs)", args.id))
    if not path:
        print(_t("отчётов ещё нет"))
        return 1
    print(path)
    util.open_file(path)
    return 0


def cmd_prompt(args) -> int:
    from . import morning, review
    cfg = _load()
    if args.kind == "init":
        from . import settings
        path = settings.prompt_init(cfg, _one_repo(cfg, args.repo).name, args.key or "")
        if args.json:
            return _answer(args, {"path": str(path)})
        print(path)
        return 0
    if args.kind == "summary":
        return _text(args, morning.summary_prompt(cfg, _t("(здесь будут результаты ревью)"), True, ""))
    from . import github, prs
    if not args.pr:
        raise ValueError(_t("укажи --pr N"))
    name, numbers = next(iter(prs.parse(cfg, [args.pr], args.repo or "").items()))
    repo = cfg.repo(name)
    found = github.prs_by_number(repo.name, numbers[:1])
    if not found:
        raise ValueError(_t("PR #{} в {} не найден", numbers[0], repo.name))
    return _text(args, review.prompt(repo, found[0]))


def _text(args, text: str) -> int:
    """Текст для человека, с --json — тот же текст в обёртке: в stdout всё равно только JSON."""
    if args.json:
        return _answer(args, {"text": text})
    print(text)
    return 0


HELP_GROUPS = [
    ("Запуски", ["review", "fix", "auto", "morning"]),
    ("Что происходит", ["prs", "runs", "report", "watch", "doctor"]),
    ("Настройки", ["config", "repo", "plugin", "prompt", "schedule"]),
    ("Меню и справка", ["menu", "help"]),
]


def help_text(ap: argparse.ArgumentParser) -> str:
    """Обзор команд: подписи берутся из самого парсера — справка не отстаёт от команд."""
    sub = next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction))
    helps = {c.dest: c.help for c in sub._choices_actions}
    lines = [_t("pullwarden {} — ревью PR и решение комментариев силами AI-агентов", __version__), "",
             _t("Всё, что есть в меню, есть и командой. Подробно о команде: pullwarden help КОМАНДА"), ""]
    for title, names in HELP_GROUPS:
        lines.append(_t(title) + ":")
        lines += [f"  {n:<10} {helps[n]}" for n in names]
        lines.append("")
    lines += [_t("Примеры:"),
              "  pullwarden review 123                    " + _t("# PR единственного репозитория конфига"),
              "  pullwarden review owner/name#123 --dry   " + _t("# без записи в GitHub"),
              "  pullwarden fix https://github.com/owner/name/pull/123",
              "  pullwarden auto 123 --rounds 3             " + _t("# ревью и решение по кругу, не больше 3 кругов"),
              "  pullwarden review --all --json > result.json",
              "  pullwarden config set schedule.time 12:00",
              "  pullwarden config set --repo owner/name model opus",
              "",
              _t("Для скриптов: --json — один JSON в stdout, ход прогона — в stderr."),
              _t("Коды выхода: 0 сделано, 1 частично, 2 неверный вызов или окружение, 3 прогон упал, 4 таймаут, 5 идёт другой "
                 "прогон, 130 прервано."),
              _t("Документация: docs/cli.md в репозитории pullwarden.")]
    return "\n".join(lines)


def cmd_help(args) -> int:
    ap = parser()
    if args.topic:
        sub = next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction))
        if args.topic not in sub.choices:
            raise ValueError(_t("нет команды {}; список: pullwarden help", args.topic))
        text = sub.choices[args.topic].format_help()
    else:
        text = help_text(ap)
    if sys.stdout.isatty():
        import pydoc
        pydoc.pager(text)  # длинный текст — постранично (less), как man
    else:
        print(text)
    return 0


def _positive(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(_t("нужно целое больше нуля, а не «{}»", text))
    return int(text)


def _duration(text: str) -> int:
    """--wait: 90s, 30m, 1h → секунды. Единица обязательна: иначе `review --wait 123` молча принял бы номер PR за время."""
    m = re.fullmatch(r"(\d+)([smh])", text.strip())
    if not m:
        raise argparse.ArgumentTypeError(_t("время: 90s, 30m или 1h, а не «{}»", text))
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600}[m.group(2)]


def _language() -> None:
    """До разбора команд: справка и ошибки — на языке конфига, без конфига — на языке системы."""
    path = config.config_path()
    if not path.exists():
        i18n.set_lang(i18n.detect())
        return
    try:
        config.load(path, need_repos=False)
    except (ValueError, OSError):
        pass  # об ошибке скажет сама команда


ERRORS = [(Busy, 5, "busy"), (BadConfig, 2, "bad_config"), (FileNotFoundError, 2, "bad_config"),
          (ValueError, 2, "bad_request"), (RuntimeError, 2, "environment")]


def _run_flags(p, dry_help: str) -> None:
    p.add_argument("--dry", action="store_true", help=dry_help)
    p.add_argument("--open", action="store_true", help=_t("открыть отчёт после прогона"))
    p.add_argument("--wait", nargs="?", type=_duration, const=RUN_TIMEOUT, default=0, metavar=_t("ВРЕМЯ"),
                   help=_t("идёт другой прогон — ждать его (90s, 30m, 1h; без значения — до 2 часов)"))
    _json_flag(p)


def _json_flag(p) -> None:
    p.add_argument("--json", action="store_true", help=_t("ответ одним JSON в stdout (для скриптов; docs/cli.md)"))


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pullwarden", description=_t("Ревью PR и решение комментариев силами AI-агентов"),
                                 epilog=_t("Обзор с примерами и кодами выхода: pullwarden help"))
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("menu", help=_t("меню: запуск и настройки стрелками (то же, что pullwarden без аргументов)"))
    hp = sub.add_parser("help", help=_t("справка: обзор команд или подробно об одной"))
    hp.add_argument("topic", nargs="?", metavar=_t("КОМАНДА"))
    hp.set_defaults(func=cmd_help)
    c = sub.add_parser("config", help=_t("конфиг: init, show; настройки — get, set, unset, options"))
    c.add_argument("action", choices=["init", "show", "get", "set", "unset", "options"])
    c.add_argument("key", nargs="?", help=_t("настройка: schedule.time, team.me…; с --repo — поле репозитория (model)"))
    c.add_argument("value", nargs="?", help=_t("для set: строка, число, true/false; списки и таблицы — JSON"))
    c.add_argument("--repo", help=_t("owner/name: настройка этого репозитория"))
    c.add_argument("--lang", choices=list(i18n.LANGS), help=_t("язык: меню, сообщения, промпты и комментарии"))
    _json_flag(c)
    c.set_defaults(func=cmd_config)
    rp_ = sub.add_parser("repo", help=_t("репозитории в конфиге: list, add ПУТЬ, remove owner/name --yes"))
    rp_.add_argument("action", choices=["list", "add", "remove"])
    rp_.add_argument("target", nargs="?", help=_t("add — путь к клону; remove — owner/name"))
    rp_.add_argument("--name", help=_t("add: owner/name, если origin не на GitHub"))
    rp_.add_argument("--yes", action="store_true", help=_t("remove: подтвердить удаление"))
    _json_flag(rp_)
    rp_.set_defaults(func=cmd_repo)
    pl = sub.add_parser("plugin", help=_t("плагины Claude Code для ревью: list, install ИМЯ@МАРКЕТПЛЕЙС"))
    pl.add_argument("action", choices=["list", "install"])
    pl.add_argument("id", nargs="?", help=_t("плагин для install"))
    pl.add_argument("--repo", help=_t("owner/name из конфига; нужен, если репозиториев несколько"))
    pl.add_argument("--scope", default="local", choices=["local", "project", "user"],
                    help=_t("куда ставить: local — только у меня в этом проекте, project — всей команде, user — во всех проектах"))
    _json_flag(pl)
    pl.set_defaults(func=cmd_plugin)
    d = sub.add_parser("doctor", help=_t("проверить git, gh и движки"))
    _json_flag(d)
    d.set_defaults(func=cmd_doctor)
    s = sub.add_parser("schedule", help=_t("расписание ревью в планировщике ОС"))
    s.add_argument("action", choices=["install", "remove", "show"])
    _json_flag(s)
    s.set_defaults(func=cmd_schedule)
    r = sub.add_parser("review", help=_t("ревью PR: по адресам или --all — отбор по новым коммитам"))
    r.add_argument("targets", nargs="*", metavar="PR", help=_t("123, owner/name#123 или ссылка на PR; можно несколько"))
    r.add_argument("--repo", help=_t("owner/name из конфига; по умолчанию все"))
    r.add_argument("--prs", help=_t("номера PR через запятую: ревьюить ровно их"))
    r.add_argument("--all", action="store_true", help=_t("отбор по новым коммитам с последнего ревью"))
    r.add_argument("--if-new", action="store_true", help=_t("с адресами PR: пропустить draft, лейблы-исключения и уже "
                                                            "проверенный head — как при --all"))
    _run_flags(r, _t("ничего не писать в GitHub, только отчёт"))
    r.set_defaults(func=cmd_review)
    f = sub.add_parser("fix", help=_t("решить комментарии ревью в PR: правки, пуш, ответы в треды"))
    f.add_argument("targets", nargs="*", metavar="PR", help=_t("123, owner/name#123 или ссылка на PR; один репозиторий"))
    f.add_argument("--repo", help=_t("owner/name из конфига; нужен, если репозиториев несколько"))
    f.add_argument("--prs", help=_t("номера PR через запятую"))
    _run_flags(f, _t("ничего не коммитить, не пушить и не публиковать"))
    f.set_defaults(func=cmd_fix)
    a = sub.add_parser("auto", help=_t("автономно: ревью и решение комментариев по кругу, пока PR не готов к слиянию "
                                       "или не кончились круги"))
    a.add_argument("targets", nargs="*", metavar="PR", help=_t("123, owner/name#123 или ссылка на PR; один репозиторий"))
    a.add_argument("--repo", help=_t("owner/name из конфига; нужен, если репозиториев несколько"))
    a.add_argument("--prs", help=_t("номера PR через запятую"))
    n = a.add_mutually_exclusive_group()
    n.add_argument("--rounds", type=_positive, metavar="N", help=_t("не больше N кругов «ревью → решение»"))
    from .auto import MAX_ROUNDS
    n.add_argument("--until-ready", action="store_true", help=_t("до готовности к слиянию (не больше {} кругов); без "
                                                                 "--rounds и --until-ready в терминале спросит", MAX_ROUNDS))
    _run_flags(a, _t("один круг: ничего не публиковать, не коммитить и не пушить"))
    a.set_defaults(func=cmd_auto)
    m = sub.add_parser("morning", help=_t("полный прогон: ревью по отбору, YouTrack, недельные метрики, сводка (так идёт по "
                                          "расписанию)"))
    m.add_argument("--weekly", action="store_true", help=_t("добавить недельные метрики не в weekly_day"))
    m.add_argument("--missed", action="store_true", help=_t("при входе в систему: если прогон по расписанию сегодня "
                                                            "пропущен, один раз спросить, запустить ли его"))
    _run_flags(m, _t("ничего не писать в GitHub"))
    m.set_defaults(func=cmd_morning)
    ps = sub.add_parser("prs", help=_t("открытые PR из конфига: автор, статус, проверен ли нынешний head"))
    ps.add_argument("--repo", help=_t("owner/name из конфига; по умолчанию все"))
    _json_flag(ps)
    ps.set_defaults(func=cmd_prs)
    rs = sub.add_parser("runs", help=_t("прогоны: идёт, готово, частично, упал, прерван"))
    rs.add_argument("--limit", type=_positive, default=20, help=_t("сколько последних показать"))
    _json_flag(rs)
    rs.set_defaults(func=cmd_runs)
    sub.add_parser("watch", help=_t("смотреть ход последнего прогона")).set_defaults(func=cmd_watch)
    rp = sub.add_parser("report", help=_t("открыть отчёт: последний или по id из pullwarden runs"))
    rp.add_argument("id", nargs="?", default="", help=_t("id прогона; без него — последний"))
    _json_flag(rp)
    rp.set_defaults(func=cmd_report)
    pp = sub.add_parser("prompt", help=_t("промпт: review — для PR, summary — сводки, init — свой файл из шаблона"))
    pp.add_argument("kind", choices=["review", "summary", "init"])
    pp.add_argument("key", nargs="?", help=_t("для init: review_prompt, review_extra или fix_extra"))
    pp.add_argument("--repo", help=_t("owner/name из конфига; нужен, если репозиториев несколько"))
    pp.add_argument("--pr", default="", help=_t("PR для review: 123, owner/name#123 или ссылка"))
    _json_flag(pp)
    pp.set_defaults(func=cmd_prompt)
    return ap


def main(argv: list[str] | None = None) -> int:
    _language()
    args = parser().parse_args(argv)
    if args.cmd in (None, "menu"):
        from . import menu
        try:
            return menu.main()
        except KeyboardInterrupt:
            return 0
        except (FileNotFoundError, ValueError) as e:
            print(_t("ошибка: {}", e), file=sys.stderr)
            return 2
    try:
        return args.func(args)
    except KeyboardInterrupt:  # прогон уже записал отчёт (guarded); сюда — Ctrl+C вне прогона, например в --wait
        print(_t("\nпрервано"), file=sys.stderr)
        return _answer(args, None, 130, {"code": "interrupted", "message": "KeyboardInterrupt"})
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        code, kind = next((c, k) for t, c, k in ERRORS if isinstance(e, t))
        print(_t("ошибка: {}", e), file=sys.stderr)
        return _answer(args, None, code, {"code": kind, "message": str(e)})


if __name__ == "__main__":
    sys.exit(main())

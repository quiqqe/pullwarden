"""Командная строка pullwarden."""
import argparse
import shutil
import sys

from . import __version__, config, engines, schedule
from . import i18n
from .i18n import _t


def cmd_config(args) -> int:
    path = config.config_path()
    if args.action == "init":
        if path.exists():
            print(_t("уже есть: {}", path))
            return 1
        if args.lang or sys.stdin.isatty():
            i18n.set_lang(args.lang or ("ru" if input("Language / Язык: [1] English  [2] Русский: ").strip() == "2" else "en"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(config.example(), encoding="utf-8")
        print(_t("создан: {} — впиши свои репозитории", path))
        return 0
    cfg = config.load()
    print(_t("конфиг: {}", cfg.path))
    for r in cfg.repos:
        print(_t("  {}  {}  движок {}{}{}{}", r.name, r.path, r.engine, ' ' + r.model if r.model else '', _t("  лейбл ") + r.label if r.label else '', '' if r.comment else _t("  (без записи в GitHub)")))
    print(_t("расписание: {} {}", cfg.schedule.time or _t("нет"), ','.join(cfg.schedule.days) if cfg.schedule.time else ''))
    return 0


def cmd_doctor(args) -> int:
    from . import preflight
    try:
        cfg = config.load()
    except (FileNotFoundError, ValueError) as e:
        print(_t("  нет конфига: {}", e))
        cfg = None
    checks = [preflight.tool("git"), preflight.gh_auth()]
    if cfg:
        checks += [c for r in cfg.repos for c in preflight.repo_checks(r) + preflight.fix_checks(r)]
        checks += preflight.tracker_checks(cfg)
    else:
        checks += [preflight.Check(_t("движок {}", n), engines.get(n).available(), _t(preflight.INSTALL.get(n, ""))) for n in config.ENGINES]
    for c in checks:
        print(f"  {'ok ' if c.ok else _t('НЕТ')} {c.what}" + ("" if c.ok else f" — {c.hint}"))
    return 0 if all(c.ok for c in checks) else 1


def cmd_schedule(args) -> int:
    cfg = config.load()
    # установленная команда (pipx), а не «python -m»: из планировщика пакет иначе не найдётся
    exe = shutil.which("pullwarden")
    base = [exe] if exe else [sys.executable, "-m", "pullwarden"]
    run, missed = base + ["morning", "--open"], base + ["morning", "--missed"]  # отчёт открывается сам
    from . import util
    from .review import state_dir
    if args.action in ("install", "remove") and util.running(state_dir("reports").parent / "run.lock"):
        # переустановка задачи launchd/systemd убила бы идущий по расписанию прогон посреди публикации
        print(_t("идёт прогон: менять расписание после него, иначе установка его оборвёт (pullwarden "
                 "watch)"))
        return 1
    if args.action == "remove":
        print(schedule.remove())
        return 0
    if not cfg.schedule.time:
        print(_t("в конфиге нет [schedule] time"))
        return 1
    if args.action == "show":
        p = schedule.plan(run, cfg.schedule.time, cfg.schedule.days, missed=missed)
        print(_t("планировщик: {}", p.kind))
        if p.kind == "cron":
            print(schedule.cron_line(run, cfg.schedule.time, cfg.schedule.days))
        for f, body in p.files.items():
            print(f"--- {f}\n{body}")
        for c in p.commands:
            print("$ " + " ".join(c))
        return 0
    print(schedule.install(run, cfg.schedule.time, cfg.schedule.days, missed))
    return 0


def cmd_review(args) -> int:
    from . import review
    cfg = config.load()
    repos = [r for r in cfg.repos if not args.repo or r.name == args.repo]
    if args.repo and not repos:
        print(_t("репозитория {} нет в конфиге", args.repo))
        return 1
    prs = None
    if args.prs:
        if len(repos) != 1:
            print(_t("--prs вместе с --repo: в конфиге несколько репозиториев"))
            return 1
        prs = {repos[0].name: [int(x.strip().lstrip("#")) for x in args.prs.split(",") if x.strip()]}
    elif not args.all:
        print(_t("укажи --prs 1,2 (конкретные PR) или --all (отбор по новым коммитам, как по расписанию)"))
        return 1
    from . import preflight
    preflight.require("review", cfg, repos)
    from . import util
    report = util.guarded("review", review.state_dir("reports"), lambda stamp: review.run(repos, prs, args.dry, stamp))
    print(_t("отчёт: {}", report))
    if args.open:
        util.open_file(report)
    return 0


def _one_repo(cfg, name):
    repos = [r for r in cfg.repos if not name or r.name == name]
    if len(repos) != 1:
        raise ValueError(_t("репозиторий {} не найден в конфиге", name) if name else _t("в конфиге несколько репозиториев — укажи --repo"))
    return repos[0]


def _numbers(text: str) -> list[int]:
    try:
        return [int(x.strip().lstrip("#")) for x in text.split(",") if x.strip()]
    except ValueError:
        raise ValueError(_t("номера PR через запятую, а не «{}»", text)) from None


def cmd_fix(args) -> int:
    from . import fix
    from . import preflight
    cfg = config.load()
    repo = _one_repo(cfg, args.repo)
    preflight.require("fix", cfg, [repo])
    from . import util
    from .review import state_dir
    report = util.guarded("fix", state_dir("reports"), lambda stamp: fix.run(repo, _numbers(args.prs), args.dry, stamp))
    print(_t("отчёт: {}", report))
    if args.open:
        util.open_file(report)
    return 0


def cmd_morning(args) -> int:
    from datetime import datetime
    from . import missed, morning, preflight, util
    cfg = config.load()
    now = datetime.now()
    if args.missed:
        if not missed.due(cfg, now):
            return 0
        missed.mark("asked", now)  # до окна: второй вход, пока окно висит, второго вопроса не даст
        if not missed.ask(cfg.schedule.time):
            print(_t("пропущенный прогон: не сегодня"))
            return 0
        args.open = True
    preflight.require("morning", cfg, cfg.repos)
    if not args.dry:
        missed.mark("ran", now)
    from .review import state_dir
    report = util.guarded("morning", state_dir("reports"), lambda stamp: morning.run(cfg, True if args.weekly else None, args.dry, stamp))
    print(_t("отчёт: {}", report))
    if args.open:
        util.open_file(report)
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
    from .review import state_dir
    lock = state_dir("reports").parent / "run.lock"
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
    path = _latest("*.md")
    if not path:
        print(_t("отчётов ещё нет"))
        return 1
    print(path)
    util.open_file(path)
    return 0


def cmd_prompt(args) -> int:
    from . import morning, review
    cfg = config.load()
    if args.kind == "summary":
        print(morning.summary_prompt(cfg, _t("(здесь будут результаты ревью)"), True, ""))
        return 0
    repo = _one_repo(cfg, args.repo)
    from . import github
    numbers = _numbers(args.pr) if args.pr else []
    if not numbers:
        print(_t("укажи --pr N"))
        return 1
    found = github.prs_by_number(repo.name, numbers[:1])
    if not found:
        print(_t("PR #{} в {} не найден", numbers[0], repo.name))
        return 1
    print(review.prompt(repo, found[0]))
    return 0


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


def main(argv: list[str] | None = None) -> int:
    _language()
    ap = argparse.ArgumentParser(prog="pullwarden", description=_t("Ревью PR и решение комментариев силами AI-агентов"))
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("menu", help=_t("меню: запуск и настройки стрелками (то же, что pullwarden без аргументов)"))
    c = sub.add_parser("config", help=_t("конфиг: init — создать пример, show — показать"))
    c.add_argument("action", choices=["init", "show"])
    c.add_argument("--lang", choices=list(i18n.LANGS), help=_t("язык: меню, сообщения, промпты и комментарии"))
    c.set_defaults(func=cmd_config)
    d = sub.add_parser("doctor", help=_t("проверить git, gh и движки"))
    d.set_defaults(func=cmd_doctor)
    s = sub.add_parser("schedule", help=_t("расписание ревью в планировщике ОС"))
    s.add_argument("action", choices=["install", "remove", "show"])
    s.set_defaults(func=cmd_schedule)
    r = sub.add_parser("review", help=_t("ревью PR"))
    r.add_argument("--repo", help=_t("owner/name из конфига; по умолчанию все"))
    r.add_argument("--prs", help=_t("номера PR через запятую: ревьюить ровно их"))
    r.add_argument("--all", action="store_true", help=_t("отбор по новым коммитам с последнего ревью"))
    r.add_argument("--dry", action="store_true", help=_t("ничего не писать в GitHub, только отчёт"))
    r.add_argument("--open", action="store_true", help=_t("открыть отчёт после прогона"))
    r.set_defaults(func=cmd_review)
    f = sub.add_parser("fix", help=_t("решить комментарии ревью в PR: правки, пуш, ответы в треды"))
    f.add_argument("--repo", help=_t("owner/name из конфига; нужен, если репозиториев несколько"))
    f.add_argument("--prs", required=True, help=_t("номера PR через запятую"))
    f.add_argument("--dry", action="store_true", help=_t("ничего не коммитить, не пушить и не публиковать"))
    f.add_argument("--open", action="store_true", help=_t("открыть отчёт после прогона"))
    f.set_defaults(func=cmd_fix)
    m = sub.add_parser("morning", help=_t("полный прогон: ревью по отбору, YouTrack, недельные метрики, сводка (так идёт по "
                                          "расписанию)"))
    m.add_argument("--weekly", action="store_true", help=_t("добавить недельные метрики не в weekly_day"))
    m.add_argument("--dry", action="store_true", help=_t("ничего не писать в GitHub"))
    m.add_argument("--open", action="store_true", help=_t("открыть отчёт после прогона"))
    m.add_argument("--missed", action="store_true", help=_t("при входе в систему: если прогон по расписанию сегодня "
                                                            "пропущен, один раз спросить, запустить ли его"))
    m.set_defaults(func=cmd_morning)
    sub.add_parser("watch", help=_t("смотреть ход последнего прогона")).set_defaults(func=cmd_watch)
    sub.add_parser("report", help=_t("открыть последний отчёт")).set_defaults(func=cmd_report)
    pp = sub.add_parser("prompt", help=_t("показать промпт: review — для PR, summary — сводки"))
    pp.add_argument("kind", choices=["review", "summary"])
    pp.add_argument("--repo")
    pp.add_argument("--pr", default="", help=_t("номер PR для review"))
    pp.set_defaults(func=cmd_prompt)
    args = ap.parse_args(argv)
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
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(_t("ошибка: {}", e), file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # прогон уже записал отчёт (guarded); трассировка тут не нужна
        print(_t("\nпрервано"), file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())

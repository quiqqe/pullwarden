"""Автономный режим: ревью → решение комментариев → снова ревью, пока PR не готов к слиянию или не кончились круги.

Круг — обычные review.run и fix.run, с теми же защитами и отчётами. PR выходит из цикла, когда дальше без человека
нельзя: вердикт ✅ (сливает человек — pullwarden не мержит), ⏳ или без вердикта, ревью или fix упали, fix ничего не
закоммитил (новый круг дал бы то же самое), PR закрыт.
"""
from datetime import datetime

from . import fix, review, util
from .config import Repo
from .i18n import _t
from .results import AutoPr, AutoRound, AutoRun

# ponytail: потолок «до готовности» — каждый круг платный, а ревью может находить новое без конца; нужен больше — флаг
MAX_ROUNDS = 10

OUTCOMES = {
    "ready": "✅ готов к слиянию",
    "waiting": "⏳ ждёт другой PR",
    "no_verdict": "модель не вывела вердикт",
    "review_failed": "ревью упало",
    "closed": "PR закрыт или из форка",
    "stuck": "fix ничего не закоммитил — нужен человек",
    "fix_failed": "fix не смог запушить правки",
    "rounds_exhausted": "круги кончились",
    "running": "не завершён",
}


def after_review(p: AutoPr, r) -> bool:
    """Итог ревью для PR; True — нужен fix."""
    if r is None:
        p.outcome = "closed"  # GitHub больше не отдаёт PR открытым
        return False
    p.title, p.verdict = r.title or p.title, r.verdict
    if r.status != "done":
        p.outcome = "review_failed"
    elif r.verdict != "block":
        p.outcome = {"merge": "ready", "wait": "waiting"}.get(r.verdict, "no_verdict")
    return p.outcome == "running"


def after_fix(p: AutoPr, f, dry: bool) -> None:
    """Запушен коммит — PR идёт на следующий круг; иначе цикл для него закончен."""
    if f.status == "done" and (f.commit or dry):
        if f.commit:
            p.commits.append(f.commit)
    elif f.status == "skipped" and f.reason == "closed_or_fork":
        p.outcome = "closed"
    elif f.status in ("done", "nothing"):
        p.outcome = "stuck"
    else:
        p.outcome = "fix_failed"


def run(repo: Repo, numbers: list[int], limit: int, dry: bool, stamp: str = "") -> AutoRun:
    """limit — сколько кругов самое большее, 0 — до готовности (не больше MAX_ROUNDS). Сухой прогон — один круг:
    ничего не опубликовано, и второй круг увидел бы тот же PR."""
    stamp = stamp or datetime.now().strftime("%Y-%m-%d-%H%M%S")
    result = AutoRun(limit, [AutoPr(repo.name, n) for n in dict.fromkeys(numbers)],
                     report=review.state_dir("reports") / f"auto-{stamp}.md")
    total = 1 if dry else (limit or MAX_ROUNDS)
    try:
        for i in range(1, total + 1):
            active = [p for p in result.prs if p.outcome == "running"]
            if not active:
                break
            util.progress(_t("— круг {} из {}: ревью {}", i, total, ", ".join(f"#{p.number}" for p in active)))
            rv = review.run([repo], {repo.name: [p.number for p in active]}, dry, f"{stamp}-r{i}")
            rnd = AutoRound(i, rv)
            result.rounds.append(rnd)
            got = {r.number: r for r in rv.reviews}
            for p in active:
                p.rounds = i
            todo = [p for p in active if after_review(p, got.get(p.number))]
            if not todo:
                continue
            util.progress(_t("— круг {}: решаю комментарии {}", i, ", ".join(f"#{p.number}" for p in todo)))
            rnd.fix = fix.run(repo, [p.number for p in todo], dry, f"{stamp}-r{i}")
            done = {f.number: f for f in rnd.fix.fixes}
            for p in todo:
                after_fix(p, done[p.number], dry)
        for p in result.prs:
            if p.outcome == "running":
                p.outcome = "rounds_exhausted"
    except BaseException as e:
        e.partial = result  # guarded положит сделанное в JSON-итог: круги уже публиковали и пушили
        raise
    finally:
        write_report(result, repo, stamp, dry)
    return result


def write_report(result: AutoRun, repo: Repo, stamp: str, dry: bool) -> None:
    limit = _t("до готовности (не больше {})", MAX_ROUNDS) if not result.limit else _t("не больше {}", result.limit)
    lines = [_t("# Автономный режим {}{}", stamp, _t(" (сухой режим: один круг)") if dry else ""), "",
             _t("Кругов: {}. Стоимость: ${:.2f}. Сливает человек: pullwarden останавливается на ✅.", limit, result.cost_usd), "",
             _t("| PR | Итог | Кругов | Коммиты |"), "|---|---|---|---|"]
    for p in result.prs:
        commits = ", ".join(util.commit_link(repo.name, c) for c in p.commits) or "—"
        lines.append(f"| {util.pr_link(repo.name, p.number)} {p.title.replace('|', '/')} | {_t(OUTCOMES[p.outcome])} | {p.rounds} | {commits} |")
    lines.append("")
    for rnd in result.rounds:
        parts = [_t("ревью {}", util.file_link(rnd.review.report))]
        if rnd.fix:
            parts.append(_t("решение комментариев {}", util.file_link(rnd.fix.report)))
        lines.append(_t("- Круг {}: {}", rnd.number, "; ".join(parts)))
    result.report.parent.mkdir(parents=True, exist_ok=True)
    result.report.write_text("\n".join(lines) + "\n", encoding="utf-8")

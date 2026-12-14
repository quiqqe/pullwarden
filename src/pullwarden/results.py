"""Результаты прогонов данными — для `--json` и `reports/<id>.json`. Ключи и значения — контракт для программ (SCHEMA):
не переводятся; добавлять поля можно, переименовать или убрать — только с новой SCHEMA. Поля с «_» — внутренние."""
import dataclasses
import re
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = 1
VERDICTS = {"✅": "merge", "⏳": "wait", "❌": "block"}
LEVELS = {"🔴": "blocker", "🟡": "non_blocking", "🔵": "suggestion"}


@dataclass
class Finding:
    level: str
    title: str
    origin: str
    body: str
    path: str = ""
    start: int = 0
    end: int = 0


@dataclass
class Operation:
    what: str
    status: str   # ok | error | skipped | rejected
    detail: str = ""


@dataclass
class Review:
    repo: str
    number: int
    title: str = ""
    author: str = ""
    url: str = ""
    head: str = ""
    status: str = "done"   # done | failed | engine_error
    verdict: str = "none"  # merge | wait | block | none
    error: str = ""
    findings: list[Finding] = field(default_factory=list)
    operations: list[Operation] = field(default_factory=list)
    unposted: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    subagents: list[str] = field(default_factory=list)
    denied: list[str] = field(default_factory=list)
    tool_errors: list[str] = field(default_factory=list)
    raw: str = ""
    _lines: list[str] = field(default_factory=list)
    _answered: bool = False  # модель выдала отчёт и общий комментарий не упал — head считается проверенным
    _unread: list[str] | None = None  # что модель не дочитала; None — блока COVERAGE не было
    _stuck: bool = False  # повтор на том же head не дочитал ничего из прошлого списка

    @property
    def failed(self) -> bool:
        return self.status != "done" or any(o.status == "error" for o in self.operations)


@dataclass
class Skipped:
    repo: str
    number: int
    reason: str  # draft | label | already_reviewed | no_new_commits | limit
    detail: str = ""


@dataclass
class ReviewRun:
    reviews: list[Review] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)
    report: Path | None = None

    @property
    def cost_usd(self) -> float:
        return round(sum(r.cost_usd for r in self.reviews), 4)

    @property
    def failed(self) -> bool:
        return any(r.failed for r in self.reviews)


@dataclass
class Thread:
    id: str
    label: str
    decision: str  # fixed | not_fixed | question
    text: str
    path: str = ""
    line: int = 0
    published: bool = False
    reply_url: str = ""
    resolved: bool = False
    note: str = ""   # почему не опубликован
    error: str = ""


@dataclass
class Fix:
    repo: str
    number: int
    title: str = ""
    status: str = "done"  # done | nothing | skipped | rejected | checks_failed | failed | interrupted
    reason: str = ""      # closed_or_fork | busy | worktree_left | symlinks | head_changed | pr_closed | branch_moved | push_rejected
    commit: str = ""
    diff: str = ""
    threads: list[Thread] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    raw: str = ""
    error: str = ""
    _lines: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.status in ("rejected", "checks_failed", "failed", "interrupted") or (
            self.status == "skipped" and self.reason != "closed_or_fork") or any(t.error for t in self.threads)


@dataclass
class FixRun:
    fixes: list[Fix] = field(default_factory=list)
    report: Path | None = None

    @property
    def cost_usd(self) -> float:
        return round(sum(f.cost_usd for f in self.fixes), 4)

    @property
    def failed(self) -> bool:
        return any(f.failed for f in self.fixes)


@dataclass
class AutoPr:
    repo: str
    number: int
    title: str = ""
    outcome: str = "running"  # ready | waiting | no_verdict | review_failed | closed | stuck | fix_failed | rounds_exhausted | running
    rounds: int = 0
    verdict: str = "none"     # вердикт последнего ревью
    commits: list[str] = field(default_factory=list)


@dataclass
class AutoRound:
    number: int
    review: ReviewRun
    fix: FixRun | None = None


@dataclass
class AutoRun:
    limit: int  # 0 — до готовности (не больше auto.MAX_ROUNDS)
    prs: list[AutoPr] = field(default_factory=list)
    rounds: list[AutoRound] = field(default_factory=list)
    report: Path | None = None

    @property
    def cost_usd(self) -> float:
        return round(sum(r.review.cost_usd + (r.fix.cost_usd if r.fix else 0) for r in self.rounds), 4)

    @property
    def failed(self) -> bool:
        return any(r.review.failed or (r.fix and r.fix.failed) for r in self.rounds)


@dataclass
class MorningRun:
    review: ReviewRun
    summary: str = ""
    summary_error: str = ""
    weekly: bool = False
    summary_cost_usd: float = 0.0
    report: Path | None = None

    @property
    def cost_usd(self) -> float:
        return round(self.review.cost_usd + self.summary_cost_usd, 4)

    @property
    def failed(self) -> bool:
        return bool(self.summary_error) or self.review.failed


def findings(inline: list, notes: list) -> list[Finding]:
    """Находки из блоков INLINE и NOTE: первая строка `### 🔴 суть`, вторая `**Уровень** · происхождение · …`."""
    out = []
    for body, where in [(i.body, (i.path, i.start, i.end)) for i in inline] + [(t, ("", 0, 0)) for _, t in notes]:
        lines = [l.strip() for l in body.strip().splitlines() if l.strip()]
        first = lines[0].lstrip("#").strip() if lines else ""
        level = next((code for mark, code in LEVELS.items() if first.startswith(mark)), "unknown")
        title = first[1:].strip() if level != "unknown" else first
        origin = ""
        if len(lines) > 1 and "·" in lines[1]:
            origin = lines[1].split("·")[1].strip()
        out.append(Finding(level, title[:300], origin[:100], body.strip(), *where))
    return out


def to_dict(obj) -> object:
    """В JSON: датаклассы — словари без внутренних полей, Path — строка, свойства cost_usd и failed — значениями."""
    if dataclasses.is_dataclass(obj):
        out = {f.name: to_dict(getattr(obj, f.name)) for f in dataclasses.fields(obj) if not f.name.startswith("_")}
        for prop in ("cost_usd",):
            if isinstance(getattr(type(obj), prop, None), property):
                out[prop] = getattr(obj, prop)
        return out
    if isinstance(obj, (list, tuple)):
        return [to_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in obj.items()}
    if isinstance(obj, Path):
        return str(obj)
    return obj


def verdict(text: str) -> str:
    m = re.search(r"(?:Вердикт|Verdict):?\**\s*(❌|⏳|✅)", text)
    return VERDICTS[m.group(1)] if m else "none"

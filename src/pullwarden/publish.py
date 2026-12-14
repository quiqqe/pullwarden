"""Публикация блоков ревью в GitHub. Модель сама в GitHub не пишет; всё, что уходит наружу, проходит здесь.

Порядок и правила — с найденными на ревью случаями:
— комментарии на строках придерживаются, если не ушёл общий комментарий (review ссылается на него);
— строки сверяются с дифом PR по хункам; head сменился за прогон — удерживаются только строки в изменённых с тех пор
  файлах (могли сдвинуться), при переписанной истории — все;
— строка вне дифа — на строку поштучно, не принял GitHub — на файл; файла нет в PR или он не принят — обычным комментарием;
— review целиком отклонён с 422 из-за одного комментария — шлём по одному; при других ошибках — нет, review мог создаться;
— лейбл только из разрешённых, остальные статусы снимаются; чужие лейблы не трогаются.
"""
from dataclasses import dataclass, field
from urllib.parse import quote

from . import github
from .blocks import Parsed
from .config import Repo
from .i18n import _t


STATUS = {"ok": "OK", "error": "ОШИБКА", "rejected": "ОТКЛОНЕНО", "skipped": "ПРОПУЩЕН"}  # код журнала → текст отчёта


@dataclass
class Outcome:
    ops: list[tuple[str, str, str]] = field(default_factory=list)   # (операция, код из STATUS, результат)
    unposted: list[tuple[str, str]] = field(default_factory=list)   # (что, текст) — не ушло, лежит в отчёте
    # то же в виде, пригодном для ручной отправки: общий комментарий и комментарии на строках с commit_id
    held_comment: str = ""
    held_lines: list[dict] = field(default_factory=list)
    held_sha: str = ""
    comment_failed: bool = False  # GitHub не принял общий комментарий

    def op(self, what: str, status: str, result: str = ""):
        self.ops.append((what, status, result[:200]))


def _body(text: str, marker: str) -> str:
    return text if text.startswith(marker) else f"{marker}\n{text}"


def publish(repo: Repo, pr: int, parsed: Parsed, out: Outcome, dry: bool) -> None:
    for b in parsed.broken:
        out.op(_t("блок {}", b), "error", _t("без парного маркера или с неверным заголовком, не опубликован"))
    comment_ok = True
    for n, text in parsed.comments.items():
        if n != pr:
            out.op(_t("комментарий в чужой PR #{}", n), "rejected", _t("ревью шло по #{}", pr))
            continue
        if dry or not repo.comment:
            out.op(_t("комментарий #{}", n), "skipped", _t("запись в GitHub выключена"))
            out.unposted.append((_t("комментарий #{}", n), text))
            out.held_comment = text
            continue
        try:
            url = github.post_json(f"repos/{repo.name}/issues/{n}/comments", {"body": _body(text, repo.marker)})
            out.op(_t("комментарий #{}", n), "ok", url)
        except github.GhError as e:
            comment_ok, out.comment_failed = False, True
            out.op(_t("комментарий #{}", n), "error", str(e))
            out.unposted.append((_t("комментарий #{}", n), text))
            out.held_comment = text
    _inline(repo, pr, parsed, out, dry, comment_ok)
    _notes(repo, pr, parsed, out, dry, comment_ok)
    _label(repo, pr, parsed, out, dry)


def _inline(repo: Repo, pr: int, parsed: Parsed, out: Outcome, dry: bool, comment_ok: bool) -> None:
    items = [i for i in parsed.inline if i.pr == pr]
    if not items:
        return
    held = [(f"{i.path}:{i.start}", i.body) for i in items]
    out.held_sha = items[0].sha
    out.held_lines = [_line(repo, i) for i in items]
    if dry or not repo.comment:
        out.op(_t("строки #{} ({})", pr, len(items)), "skipped", _t("запись в GitHub выключена"))
        out.unposted += held
        try:  # готовая команда отправки — только со строками дифа: с другими GitHub отклонил бы её целиком
            out.held_lines = [_line(repo, i) for i in _split(github.diff_lines(repo.name, pr), items)[0]]
        except github.GhError:
            pass
        return
    if not comment_ok:
        out.op(_t("строки #{} ({})", pr, len(items)), "skipped", _t("общий комментарий не опубликован"))
        out.unposted += held
        return
    try:
        files, sha = github.diff_lines(repo.name, pr), github.head(repo.name, pr)
    except github.GhError as e:
        out.op(_t("строки #{}", pr), "error", _t("не прочитал диф или head: {}", e))
        out.unposted += held
        return
    stale = _stale(repo, items, sha)
    held_stale = [d for i, d in zip(items, out.held_lines) if i in stale]
    if stale:
        out.op(_t("строки #{} ({})", pr, len(stale)), "error", _t("head сменился за прогон ({} → {}), эти файлы с тех пор изменились или историю ветки "
                                                                        "переписали", stale[0].sha[:10], sha[:10]))
        out.unposted += [(f"{i.path}:{i.start}", i.body) for i in stale]
        out.held_lines = held_stale
        items = [i for i in items if i not in stale]
        if not items:
            return
    inside, outside = _split(files, items)
    if inside:
        _review(repo, pr, sha, inside, out, held_stale)
    else:
        out.held_lines = held_stale
    for i in outside:
        _outside(repo, pr, sha, i, i.path in files, out)


def _split(files: dict, items: list) -> tuple[list, list]:
    """(строки в хунках дифа — уйдут одним review, остальные — по одному: строка вне дифа, файл или обычный комментарий)."""
    inside = [i for i in items if i.start <= i.end and i.start in files.get(i.path, {})
              and files[i.path].get(i.end) == files[i.path][i.start]]
    return inside, [i for i in items if i not in inside]


def _line(repo: Repo, i) -> dict:
    return {"path": i.path, "line": i.end, "side": "RIGHT", "body": _body(i.body, repo.marker) + "\n",
            **({"start_line": i.start, "start_side": "RIGHT"} if i.start != i.end else {})}


def _review(repo: Repo, pr: int, sha: str, items: list, out: Outcome, held_stale: list) -> None:
    comments = [_line(repo, i) for i in items]
    payload = {"commit_id": sha, "event": "COMMENT", "comments": comments,
               "body": _t("{}\n**🛡️ Pullwarden** · комментариев к строкам: {}. Вердикт — в общем комментарии.", repo.marker, len(comments))}
    try:
        out.op(_t("строки #{} ({})", pr, len(comments)), "ok", github.post_json(f"repos/{repo.name}/pulls/{pr}/reviews", payload))
        out.held_lines = held_stale
        return
    except github.GhError as e:
        if "HTTP 422" not in str(e):
            out.op(_t("строки #{} ({})", pr, len(comments)), "error", _t("{}; review мог создаться — проверь PR, по одному не шлём", e))
            out.unposted += [(f"{c['path']}:{c['line']}", c["body"]) for c in comments]
            out.held_lines = held_stale + comments
            return
        # не ошибка: дальше каждый комментарий уходит сам, и его исход — отдельной строкой журнала
        out.op(_t("строки #{} ({})", pr, len(comments)), "skipped", _t("{}; шлю по одному", e))
    out.held_lines = held_stale
    for i in items:
        _outside(repo, pr, sha, i, True, out)


def _outside(repo: Repo, pr: int, sha: str, i, in_pr: bool, out: Outcome) -> None:
    """По одному, от точного места к общему: строка → файл → обычный комментарий. Вниз идём только при 422 (GitHub место
    не принял); при другой ошибке комментарий мог создаться. Файл вне PR GitHub не принимает вовсе — сразу обычный."""
    where = f"{i.path}:{i.start}" + (f"-{i.end}" if i.end != i.start else "")
    top = max(1, i.start - 3)  # три строки выше, как у обычного комментария на строке
    anchor = f"L{top}" + (f"-L{i.end}" if i.end != top else "")
    text = i.body.removeprefix(repo.marker).strip().replace("```suggestion", "```")  # suggestion живёт только на строке
    # голая ссылка отдельной строкой: так GitHub показывает сам код; ссылка с текстом или в списке остаётся просто ссылкой
    url = f"https://github.com/{repo.name}/blob/{sha}/{quote(i.path)}#{anchor}"
    head, _, rest = text.partition("\n\n")  # заголовок и уровень, потом место, потом суть
    ref = _body(f"{head}\n\n`{where}`\n\n{url}\n\n{rest}".rstrip() + "\n", repo.marker)
    tries = []
    if in_pr:
        tries = [(_t("строка кода"), f"pulls/{pr}/comments", dict(_line(repo, i), commit_id=sha)),
                 (_t("файл"), f"pulls/{pr}/comments", {"path": i.path, "subject_type": "file", "commit_id": sha, "body": ref})]
    tries.append((_t("комментарий"), f"issues/{pr}/comments", {"body": ref}))
    for kind, path, payload in tries:
        try:
            out.op(f"{kind} {where}", "ok", github.post_json(f"repos/{repo.name}/{path}", payload))
            return
        except github.GhError as e:
            error = str(e)
            if "HTTP 422" not in error:
                break
    out.op(f"{kind} {where}", "error", error)
    out.unposted.append((where, i.body))


def _notes(repo: Repo, pr: int, parsed: Parsed, out: Outcome, dry: bool, comment_ok: bool) -> None:
    for n, text in parsed.notes:
        what = _t("замечание #{}: {}", n, text.splitlines()[0].lstrip('# ')[:60]) if text else _t("замечание #{}", n)
        if n != pr:
            out.op(what, "rejected", _t("ревью шло по #{}", pr))
            continue
        if dry or not repo.comment or not comment_ok:
            out.op(what, "skipped", _t("запись в GitHub выключена") if comment_ok else _t("общий комментарий не опубликован"))
            out.unposted.append((what, text))
            continue
        try:
            out.op(what, "ok", github.post_json(f"repos/{repo.name}/issues/{n}/comments", {"body": _body(text, repo.marker) + "\n"}))
        except github.GhError as e:
            out.op(what, "error", str(e))
            out.unposted.append((what, text))


def _stale(repo: Repo, items: list, sha: str) -> list:
    """Комментарии, чьи строки могли сдвинуться: файл изменился между проверенной версией и нынешней. Влили main или
    поправили другой файл — номера строк прежние, комментарий на месте."""
    changed: dict[str, set[str] | None] = {}
    for old in {i.sha for i in items if not sha.startswith(i.sha)}:
        try:
            changed[old] = github.changed_between(repo.name, old, sha)
        except (github.GhError, ValueError, KeyError):
            changed[old] = None  # не узнали — не рискуем
    return [i for i in items if i.sha in changed and (changed[i.sha] is None or i.path in changed[i.sha])]


def _label(repo: Repo, pr: int, parsed: Parsed, out: Outcome, dry: bool) -> None:
    target = parsed.labels.get(pr)
    if not target:
        return
    allowed = {x for x in (repo.labels_on_blockers, repo.labels_on_merge_ok) if x}
    if target not in allowed:
        out.op(_t("лейбл #{} «{}»", pr, target), "rejected", _t("не из labels_on_blockers/labels_on_merge_ok"))
        return
    if dry or not repo.comment:
        out.op(_t("лейбл #{} «{}»", pr, target), "skipped", _t("запись в GitHub выключена"))
        return
    try:
        current = github.labels(repo.name, pr)
        remove = sorted((current & set(repo.status_labels)) - {target})
        if target in current and not remove:
            return
        args = ["pr", "edit", str(pr), "--repo", repo.name, "--add-label", target]
        for r in remove:
            args += ["--remove-label", r]
        github.gh(*args)
        out.op(_t("лейбл #{} +«{}»", pr, target) + "".join(f" −«{r}»" for r in remove), "ok")
    except github.GhError as e:
        out.op(_t("лейбл #{} «{}»", pr, target), "error", str(e))

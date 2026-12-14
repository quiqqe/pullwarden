"""Общее для ревью и fix: git в отдельном worktree рядом с клоном человека, без хуков и fsmonitor, по явному
--git-dir; свой ref вместо FETCH_HEAD; замок на PR; симлинки за пределы worktree.

Клон человека (repo.path) только источник объектов: его рабочую копию, ветки и индекс pullwarden не трогает.
"""
import os
import subprocess
from pathlib import Path

from .config import Repo

DIFF = ("--text", "--no-ext-diff")  # .gitattributes из ветки (-diff, внешний драйвер) не спрячет правку от проверок


class PrLock:
    """Замок на PR без ожидания: второй запуск по тому же PR не удалит чужой worktree. fcntl — Unix, msvcrt — Windows."""

    def __init__(self, path: Path):
        self.f = open(path, "a+")

    def __enter__(self):
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            return None
        return self

    def __exit__(self, *exc):
        self.f.close()


def sh(*cmd, cwd=None, check=False, inp=None):
    # своя сессия: Ctrl+C в терминале не прерывает git push и gh на полпути
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", input=inp or "", start_new_session=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, cmd[:4]))}: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def wgit(ctx, *args, check=False, inp=None):
    return sh("git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", "-c", "core.quotePath=false",
              f"--git-dir={ctx['gitdir']}",
              f"--work-tree={ctx['wt']}", *args, cwd=ctx["wt"], check=check, inp=inp)


def symlinks_outside(ctx) -> list[str]:
    bad = []
    for line in wgit(ctx, "ls-tree", "-r", "HEAD", check=True).stdout.splitlines():
        meta, path = line.split("\t", 1)
        if meta.startswith("120000"):
            target = os.path.realpath(os.path.join(ctx["wt"], path))
            if not target.startswith(os.path.realpath(ctx["wt"]) + os.sep):
                bad.append(path)
    return bad


def wt_root(repo: Repo) -> Path:
    return Path(repo.path).parent / f"{Path(repo.path).name}-pullwarden"


def git_quiet(*args: str) -> list[str]:
    """Префикс git для операций над клоном: хуки клона (husky, post-checkout) не запускаются в worktree PR."""
    return ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", *args]


def checkout(repo: Repo, n: int, branch: str, ref: str, wt: str, extra_fetch: tuple[str, ...] = (), sha: str = "") -> dict:
    """Ветка PR — в свой ref (параллельные fetch не трогают общий FETCH_HEAD), worktree на нём; возвращает ctx.

    sha — ровно эта версия, а не нынешняя вершина ветки: пока PR ждал очереди, в ветку могли запушить ещё. Её нет
    среди полученного (ветку переписали) — берётся отдельно по SHA."""
    url = f"https://github.com/{repo.name}.git"
    sh(*git_quiet("fetch", "-q", "--no-write-fetch-head", url, f"+refs/heads/{branch}:{ref}", *extra_fetch), cwd=repo.path, check=True)
    if sha and sh("git", "rev-parse", "--verify", "-q", f"{ref}^{{commit}}", cwd=repo.path).stdout.strip() != sha:
        if sh("git", "cat-file", "-e", f"{sha}^{{commit}}", cwd=repo.path).returncode != 0:
            sh(*git_quiet("fetch", "-q", "--no-write-fetch-head", url, sha), cwd=repo.path, check=True)
        sh("git", "update-ref", ref, sha, cwd=repo.path, check=True)
    sh(*git_quiet("worktree", "add", "-q", "--detach", wt, ref), cwd=repo.path, check=True)
    # каталог git этого worktree запоминаем до модели: дальше git ходит только по нему
    return {"wt": wt, "gitdir": sh("git", "rev-parse", "--absolute-git-dir", cwd=wt, check=True).stdout.strip()}


def remove(repo: Repo, wt: str, ref: str) -> None:
    sh("git", "worktree", "remove", "--force", wt, cwd=repo.path)
    sh("git", "update-ref", "-d", ref, cwd=repo.path)

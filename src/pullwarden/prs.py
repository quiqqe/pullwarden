"""Адреса PR в командах и список открытых PR (`pullwarden prs`)."""
import re

from .config import Config, Repo
from .i18n import _t

ADDRESS = re.compile(r"^(?:https?://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)(?:[/?#].*)?|([\w.-]+/[\w.-]+)#(\d+)|#?(\d+))$")


def parse(cfg: Config, targets: list[str], repo: str = "") -> dict[str, list[int]]:
    """Адреса `N`, `#N`, `owner/name#N`, ссылка на PR (через запятую тоже) → {репозиторий: номера}, без дублей.
    Голый номер — в репозиторий --repo или в единственный репозиторий конфига. Репозиторий вне конфига — ValueError."""
    known = {r.name.lower(): r.name for r in cfg.repos}
    if repo and repo.lower() not in known:
        raise ValueError(_t("репозитория {} нет в конфиге", repo))
    out: dict[str, list[int]] = {}
    for text in (x.strip() for t in targets for x in t.split(",")):
        if not text:
            continue
        m = ADDRESS.match(text)
        if not m:
            raise ValueError(_t("не адрес PR: «{}» (нужно N, owner/name#N или ссылка на PR)", text))
        name = m.group(1) or m.group(3)
        number = int(m.group(2) or m.group(4) or m.group(5))
        if number < 1:
            raise ValueError(_t("не адрес PR: «{}» (нужно N, owner/name#N или ссылка на PR)", text))
        if name:
            if name.lower() not in known:
                raise ValueError(_t("репозитория {} нет в конфиге", name))
            name = known[name.lower()]
        elif repo:
            name = known[repo.lower()]
        elif len(cfg.repos) == 1:
            name = cfg.repos[0].name
        else:
            raise ValueError(_t("номер {} без репозитория: в конфиге несколько — укажи owner/name#N или --repo", text))
        nums = out.setdefault(name, [])
        if number not in nums:
            nums.append(number)
    return out


def listing(repo: Repo, me: str) -> list[dict]:
    """Открытые PR репозитория (по его лейблу) с отметкой, какой head уже проверен."""
    from . import github
    from .review import _reviewed_at, load_seen, state_dir
    seen = load_seen()
    out = []
    for p in github.open_prs(repo.name, repo.label, state_dir("cache")):
        names = [l["name"] for l in p["labels"]["nodes"]]
        out.append({
            "repo": repo.name, "number": p["number"], "title": p["title"],
            "author": (p.get("author") or {}).get("login") or "ghost", "draft": p["isDraft"],
            "created_at": p["createdAt"], "updated_at": p["updatedAt"], "head": p["headRefOid"], "labels": names,
            "status_label": next((x for x in names if x in repo.status_labels), ""),
            "reviewed_at": _reviewed_at(p, me, repo.marker), "reviewed_head": seen.get(f"{repo.name}#{p['number']}", ""),
            "url": f"https://github.com/{repo.name}/pull/{p['number']}",
        })
    return out

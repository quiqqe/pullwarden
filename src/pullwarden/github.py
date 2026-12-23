"""GitHub через gh CLI: авторизацию и токены держит gh, pullwarden их не видит."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from .i18n import _t
from .util import progress

MARKER = "<!-- pullwarden -->"
# сбой сети, а не ответ GitHub по существу. Сбои сервера модели — свой список, engines.TRANSIENT: там есть rate limit,
# которого у чтений gh не бывает
TRANSIENT = re.compile(r"connection reset|connection refused|timed? ?out|unexpected EOF|no such host|network is unreachable"
                       r"|TLS handshake|error connecting|HTTP 50[234]", re.I)
RETRY_DELAYS = (5, 15, 30, 60)  # всего около двух минут: столько обычно поднимается Wi-Fi или VPN после сна
patient = False  # включает wait_online в начале прогона; в меню и `prs` человек повторит сам, а не ждёт минутами


class GhError(RuntimeError):
    pass


def gh(*args: str, input: str | None = None, read: bool = False) -> str:
    """read=True — только чтение: в прогоне при сбое сети повторяется. Запись не повторяется никогда: ответ мог
    потеряться после того, как GitHub её принял, и повтор создал бы дубль комментария."""
    delays = RETRY_DELAYS if read and patient else ()
    for delay in (*delays, None):
        # без input — пустой stdin, а не терминал человека: параллельные gh не должны трогать его режим
        r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", input=input or "",
                           start_new_session=True)
        if r.returncode == 0:
            return r.stdout
        error = (r.stderr or r.stdout).strip()
        if delay is None or not TRANSIENT.search(error):
            raise GhError(f"gh {' '.join(args[:3])}: {error[:300]}")
        progress(_t("сеть недоступна ({}), повтор через {} с", error[:120], delay))
        time.sleep(delay)


def graphql(query: str, **variables) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    return json.loads(gh(*args, read=not query.lstrip().startswith("mutation")))["data"]


def post_json(path: str, payload: dict, jq: str = ".html_url") -> str:
    """POST с телом из файла: тексты комментариев не идут через аргументы командной строки."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    try:
        return gh("api", "-X", "POST", path, "--input", f.name, "--jq", jq).strip()
    finally:
        os.unlink(f.name)


def wait_online() -> None:
    """Начало прогона: дождаться сети и дальше повторять упавшие чтения. Время, проспанное Mac, launchd догоняет сразу
    при пробуждении, раньше Wi-Fi и VPN; без ожидания падали бы и git fetch, и preflight («gh не авторизован»).
    Нет gh, нет входа или сеть так и не поднялась — дальше без ожидания: что не так, скажет preflight."""
    global patient
    patient = True
    try:
        gh("api", "user", "--jq", ".login", read=True)
    except (GhError, OSError):
        pass


def me() -> str:
    return gh("api", "user", "--jq", ".login", read=True).strip()


FIELDS = """number title isDraft updatedAt createdAt headRefOid headRefName baseRefOid baseRefName additions deletions
  author { login }
  labels(first: 20) { nodes { name } }
  commits(last: 1) { nodes { commit { committedDate } } }
  comments(last: 100) { nodes { author { login } createdAt body } }"""
PAGE = 100  # больше за один запрос GitHub не отдаёт
SEARCH = """query($q: String!%s) { search(query: $q, type: ISSUE, first: 100%s) { pageInfo { hasNextPage endCursor }
  nodes { ... on PullRequest { %s } } } }"""


def search_prs(q: str, fields: str) -> list[dict]:
    """Все страницы поиска. Порядок задан явно, чтобы обновление PR между запросами не сдвигало страницы; PR, попавший
    на две страницы, берётся один раз. ponytail: поиск GitHub отдаёт не больше 1000 PR."""
    out, cursor = {}, ""
    while True:
        query = SEARCH % ((", $after: String!", ", after: $after", fields) if cursor else ("", "", fields))
        page = graphql(query, q=q + " sort:created-desc", **({"after": cursor} if cursor else {}))["search"]
        for n in page["nodes"]:
            if n:
                out.setdefault(n["number"], n)
        if not page["pageInfo"]["hasNextPage"]:
            return list(out.values())
        cursor = page["pageInfo"]["endCursor"]


def prs_by_number(repo: str, numbers: list[int]) -> list[dict]:
    owner, name = repo.split("/")
    out = []
    for i in range(0, len(numbers), PAGE):
        parts = " ".join(f"p{n}: pullRequest(number: {n}) {{ {FIELDS} }}" for n in numbers[i:i + PAGE])
        data = graphql(f'query {{ repository(owner: "{owner}", name: "{name}") {{ {parts} }} }}')
        out += [v for v in data["repository"].values() if v]
    return out


def open_prs(repo: str, label: str, cache_dir: Path) -> list[dict]:
    """Открытые PR. Кэш: лёгкий запрос «какие открыты и когда менялись», полные данные — только по изменившимся;
    хэш FIELDS в имени файла: после смены полей старый кэш не читается."""
    q = f"repo:{repo} is:pr is:open" + (f" label:{label}" if label else "")
    version = hashlib.sha1(FIELDS.encode()).hexdigest()[:8]
    path = cache_dir / (re.sub(r"[^\w.-]+", "_", q) + f".{version}.json")
    try:
        cached = {int(k): v for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError):
        cached = None
    if cached is None:
        nodes = search_prs(q, FIELDS)
    else:
        light = search_prs(q, "number updatedAt")
        changed = [n["number"] for n in light if cached.get(n["number"], {}).get("updatedAt") != n["updatedAt"]]
        fresh = {n["number"]: n for n in prs_by_number(repo, changed)} if changed else {}
        nodes = [fresh.get(n["number"]) or cached[n["number"]] for n in light if n["number"] in fresh or n["number"] in cached]
    cache_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".tmp")  # свой у каждого процесса: прогоны могут писать разом
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({n["number"]: n for n in nodes}, f, ensure_ascii=False)
    os.replace(tmp, path)
    return nodes


def diff_lines(repo: str, n: int) -> dict[str, dict[int, int]]:
    """{файл: {строка версии ветки: номер хунка}} — строки, на которые GitHub принимает комментарий."""
    out = gh("api", f"repos/{repo}/pulls/{n}/files", "--paginate", "--jq", ".[] | {filename, patch}", read=True)
    files = {}
    for row in out.splitlines():
        f = json.loads(row)
        lines, cur, idx = {}, 0, 0
        for line in (f.get("patch") or "").split("\n"):
            hunk = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            if hunk:
                cur, idx = int(hunk.group(1)), idx + 1
            elif cur and not line.startswith(("-", "\\")):
                lines[cur] = idx
                cur += 1
        files[f["filename"]] = lines
    return files


def head(repo: str, n: int) -> str:
    return gh("pr", "view", str(n), "--repo", repo, "--json", "headRefOid", "--jq", ".headRefOid", read=True).strip()


THREADS = """query($owner: String!, $name: String!, $n: Int!%s) { repository(owner: $owner, name: $name) {
  pullRequest(number: $n) { reviewThreads(first: 100%s) { pageInfo { hasNextPage endCursor }
    nodes { isResolved path line originalLine comments(first: 50) { nodes { author { login } createdAt body } } } } } } }"""


def line_comments(repo: str, n: int) -> list[dict]:
    """Комментарии на строках со статусом треда (REST его не отдаёт): закрытый тред — не то же, что открытый."""
    owner, name = repo.split("/")
    out, cursor = [], ""
    while True:
        query = THREADS % ((", $after: String!", ", after: $after") if cursor else ("", ""))
        page = graphql(query, owner=owner, name=name, n=n, **({"after": cursor} if cursor else {}))
        threads = page["repository"]["pullRequest"]["reviewThreads"]
        for t in threads["nodes"]:
            out += [{"user": (c["author"] or {}).get("login", "ghost"), "path": t["path"], "line": t["line"] or t["originalLine"],
                     "resolved": t["isResolved"], "created_at": c["createdAt"], "body": c["body"]} for c in t["comments"]["nodes"]]
        if not threads["pageInfo"]["hasNextPage"]:
            return out
        cursor = threads["pageInfo"]["endCursor"]


def changed_between(repo: str, old: str, new: str) -> set[str] | None:
    """Файлы, изменённые между двумя версиями ветки. None — сказать нельзя: историю переписали или список обрезан
    (GitHub отдаёт не больше 300 файлов)."""
    data = json.loads(gh("api", f"repos/{repo}/compare/{old}...{new}", "--jq",
                         "{status, files: [.files[]? | .filename, (.previous_filename // empty)], n: (.files | length)}", read=True))
    if data["status"] not in ("ahead", "identical") or data["n"] >= 300:
        return None
    return set(data["files"])


def labels(repo: str, n: int) -> set[str]:
    return set(gh("pr", "view", str(n), "--repo", repo, "--json", "labels", "--jq", ".labels[].name", read=True).split("\n")) - {""}

"""Блоки в ответе модели: модель ничего не публикует сама, она отдаёт тексты блоками, публикует pullwarden.

  <<<COMMENT n>>> … <<<END>>>                     общий комментарий в PR n
  <<<INLINE n@SHA путь:строка[-строка]>>> … <<<END>>>  комментарий на строке, SHA — версия, по которой считались строки
  <<<NOTE n>>> … <<<END>>>                        находка без места в коде: обычный комментарий в PR n
  <<<THREAD id fixed|not_fixed|question>>> … <<<END>>> решение по треду ревью
  <<<LABEL n: имя>>>                              целевой лейбл-статус PR
  <<<COVERAGE n>>> … <<<END>>>                    что ревью PR n не дочитало, по пути на строку; «всё» — прочитано всё
"""
import re
from dataclasses import dataclass, field

# тело без наших маркеров: блок без END не заглотит следующий; PHP heredoc <<<EOT в тексте допустим
_BODY = r"((?:(?!<<<(?:END|COMMENT|INLINE|NOTE|THREAD|LABEL|COVERAGE)\b).)*?)"
COMMENT = re.compile(r"<<<COMMENT (\d+)>>>\n" + _BODY + r"\n<<<END>>>", re.S)
INLINE = re.compile(r"<<<INLINE (\d+)@([0-9a-f]{7,40}) (\S+?):(\d+)(?:-(\d+))?>>>\n" + _BODY + r"\n<<<END>>>", re.S)
NOTE = re.compile(r"<<<NOTE (\d+)>>>\n" + _BODY + r"\n<<<END>>>", re.S)
THREAD = re.compile(r"<<<THREAD (\S+) (fixed|not_fixed|question)>>>\n" + _BODY + r"\n?<<<END>>>", re.S)
COVERAGE = re.compile(r"<<<COVERAGE (\d+)>>>\n" + _BODY + r"\n<<<END>>>", re.S)
LABEL = re.compile(r"^<<<LABEL (\d+): *(.+?) *>>>$", re.M)
# строка «прочитано всё» в COVERAGE — по первому слову: «Всё.», «всё прочитано»; модель пишет на языке промпта
ALL = {"всё", "все", "all", "everything", "-", "—"}
_LEFTOVER = re.compile(r"^<<<(?:COMMENT|INLINE|NOTE|THREAD|LABEL|COVERAGE|END)\b.*$", re.M)


@dataclass
class Inline:
    pr: int
    sha: str
    path: str
    start: int
    end: int
    body: str


@dataclass
class Parsed:
    comments: dict[int, str]
    inline: list[Inline]
    threads: dict[str, tuple[str, str]]
    labels: dict[int, str]
    broken: list[str]      # маркеры, которые не сложились в блок: в журнал как ошибка, не публикуются
    text: str              # ответ без блоков — это отчёт
    notes: list[tuple[int, str]] = field(default_factory=list)  # (PR, текст)
    unread: dict[int, list[str]] = field(default_factory=dict)  # PR → недочитанные пути; PR без блока — неизвестно


def _paths(body: str) -> list[str]:
    """Строки COVERAGE «путь — что осталось», возможно пунктами списка и в обратных кавычках → пути."""
    out = []
    for line in body.splitlines():
        words = line.strip().lstrip("-*• ").split()
        if words and words[0].strip(".,;:!").lower() not in ALL:
            out.append(words[0].strip("`,;:"))
    return out


def parse(text: str) -> Parsed:
    comments = {int(n): body.strip() + "\n" for n, body in COMMENT.findall(text)}
    inline = [Inline(int(n), sha, path, int(a), int(b or a), body.strip())
              for n, sha, path, a, b, body in INLINE.findall(text)]
    threads = {tid: (st, body.strip()) for tid, st, body in THREAD.findall(text)}
    labels = {int(n): name for n, name in LABEL.findall(text)}
    unread = {int(n): _paths(body) for n, body in COVERAGE.findall(text)}
    rest = COVERAGE.sub("", LABEL.sub("", THREAD.sub("", NOTE.sub("", INLINE.sub("", COMMENT.sub("", text))))))
    broken = [m.replace("<<<", "").replace(">>>", "") for m in _LEFTOVER.findall(rest)]
    rest = re.sub(r"\n{3,}", "\n\n", _LEFTOVER.sub("", rest)).strip() + "\n"
    return Parsed(comments, inline, threads, labels, broken, rest, [(int(n), b.strip()) for n, b in NOTE.findall(text)], unread)

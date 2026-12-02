"""Навыки в формате Agent Skills (папка с SKILL.md: фронтматтер name/description и тело-инструкция).

pullwarden сам читает SKILL.md и вставляет инструкцию в промпт — так навык работает с любым движком и ничего не надо
раскладывать по каталогам агента (и тем более по клону человека). Навыки и плагины, установленные у самого агента,
подключаются иначе: Repo.plugins и Repo.host — их видит только агент, который их поддерживает.

Имя в конфиге: встроенное («correctness») или путь к папке/файлу навыка («~/skills/php-rules»). Скрипты навыка
pullwarden не запускает: в инструкцию идёт только текст SKILL.md.
"""
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from . import i18n
from .i18n import _t

BUILTIN_REVIEW = ["correctness", "silent-failures", "test-quality"]


@dataclass
class Skill:
    name: str
    description: str
    body: str


def parse(text: str, fallback: str) -> Skill:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    meta, body = (m.group(1), m.group(2)) if m else ("", text)
    fields = dict(re.findall(r"^(\w+):\s*(.*?)\s*$", meta, re.M))
    return Skill(fields.get("name") or fallback, fields.get("description", ""), body.strip())


def load(name: str) -> Skill:
    if "/" in name or name.startswith("~"):
        p = Path(name).expanduser()
        p = p / "SKILL.md" if p.is_dir() else p
        if not p.is_file():
            raise ValueError(_t("навык {}: нет файла {}", name, p))
        return parse(p.read_text(encoding="utf-8"), p.parent.name)
    builtin = files("pullwarden").joinpath(f"skills/{name}/SKILL.{i18n.lang()}.md")
    if not builtin.is_file():
        known = ", ".join(sorted(x.name for x in files("pullwarden").joinpath("skills").iterdir() if x.is_dir()))
        raise ValueError(_t("навык «{}» не найден: встроенные — {}; свой — путь к папке с SKILL.md", name, known))
    return parse(builtin.read_text(encoding="utf-8"), name)


def section(names: list[str]) -> str:
    """Блок «Навыки» для промпта; пусто — пустая строка."""
    skills = [load(n) for n in names]
    if not skills:
        return ""
    parts = [_t("## Навыки\n\nПрименяй каждый к дифу PR, находки из них — в общие уровни и формат ниже.")]
    parts += [f"### {s.name}{' — ' + s.description if s.description else ''}\n\n{s.body}" for s in skills]
    return "\n\n".join(parts) + "\n"

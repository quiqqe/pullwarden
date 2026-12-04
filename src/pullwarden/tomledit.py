"""Правка одного значения в TOML-конфиге построчно: меняется только значение, комментарии, порядок и пустые строки
остаются. Секции: таблица `[name]` или N-я `[[name]]`. Нет ключа — строка добавляется в конец секции."""
import json
import re
import tomllib
from .i18n import _t

HEADER = re.compile(r"^\s*\[(\[)?\s*([\w.-]+)\s*\]?\]\s*(#.*)?$")
BARE = re.compile(r"[A-Za-z0-9_-]+")
KEYLINE = re.compile(r"^(\s*)([\w-]+)(\s*=\s*)(.*?)(\s+#.*)?$")


def _bounds(lines: list[str], section: str, index: int) -> tuple[int, int]:
    """(первая строка тела, конец) секции; KeyError — нет такой."""
    seen, start = -1, None
    for i, line in enumerate(lines):
        m = HEADER.match(line)
        if not m:
            continue
        if start is not None:
            return start, i
        if m.group(2) == section and (index < 0 or (m.group(1) and (seen := seen + 1) == index)):
            start = i + 1
    if start is None:
        raise KeyError(f"[{section}]" + (f" #{index}" if index >= 0 else ""))
    return start, len(lines)


def _value_end(lines: list[str], i: int, col: int) -> tuple[int, str]:
    """(последняя строка значения, хвост-комментарий). Конец значения — по разбору TOML, а не по первому «#»: «#» бывает
    внутри строки ("a #b"), а массив — на нескольких строках."""
    text = lines[i][col:]
    for last in range(i, len(lines)):
        if last > i:
            text += "\n" + lines[last]
        cuts = [k for k, ch in enumerate(text) if ch == "#"] + [len(text)]
        for cut in cuts:
            try:
                tomllib.loads("v = " + text[:cut])
            except tomllib.TOMLDecodeError:
                continue
            tail = text[cut:]
            return last, (" " * (len(text[:cut]) - len(text[:cut].rstrip())) + tail.rstrip()) if tail.strip() else ""
    raise ValueError(_t("не разобрать значение в строке {}", i + 1))


def dump(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)  # базовая строка TOML совместима с JSON-строкой
    if isinstance(value, list):
        return "[" + ", ".join(dump(x) for x in value) + "]"
    if isinstance(value, dict):  # inline-таблица: people, statuses
        return "{" + ", ".join(f"{k if BARE.fullmatch(k) else dump(k)} = {dump(v)}" for k, v in value.items()) + "}"
    raise TypeError(_t("значение {!r} не поддерживается редактором", value))


def get(text: str, section: str, key: str, index: int = -1):
    data = tomllib.loads(text)
    node = data.get(section, [] if index >= 0 else {})
    if index >= 0:
        node = node[index] if index < len(node) else {}
    return node.get(key)


def set_value(text: str, section: str, key: str, value, index: int = -1) -> str:
    """index < 0 — таблица [section]; иначе index-я [[section]]. Результат проверяется разбором TOML."""
    lines = text.split("\n")
    try:
        start, end = _bounds(lines, section, index)
    except KeyError:
        if index >= 0:
            raise
        lines += ["", f"[{section}]"]  # таблицы нет — заводим в конце файла
        start, end = len(lines), len(lines)
    for i in range(start, end):
        m = KEYLINE.match(lines[i])
        if m and m.group(2) == key:  # закомментированная «# key = …» сюда не попадает: KEYLINE требует имя первым
            last, comment = _value_end(lines, i, len(m.group(1)) + len(key) + len(m.group(3)))
            lines[i:last + 1] = [f"{m.group(1)}{key}{m.group(3)}{dump(value)}{comment}"]
            break
    else:
        at = end
        while at > start and not lines[at - 1].strip():
            at -= 1  # перед пустыми строками, которые отделяют следующую секцию
        lines.insert(at, f"{key} = {dump(value)}")
    out = "\n".join(lines)
    tomllib.loads(out)  # сломанный TOML не сохраняем
    return out


def unset(text: str, section: str, key: str, index: int = -1) -> str:
    """Убрать ключ из секции (вместе с многострочным значением); нет ключа или секции — текст как был."""
    lines = text.split("\n")
    try:
        start, end = _bounds(lines, section, index)
    except KeyError:
        if index >= 0:
            raise
        return text
    for i in range(start, end):
        m = KEYLINE.match(lines[i])
        if m and m.group(2) == key:
            last, _ = _value_end(lines, i, len(m.group(1)) + len(key) + len(m.group(3)))
            del lines[i:last + 1]
            break
    out = "\n".join(lines)
    tomllib.loads(out)
    return out


def remove_table(text: str, section: str, index: int) -> str:
    """Убрать index-ю [[section]] целиком, с заголовком."""
    lines = text.split("\n")
    start, end = _bounds(lines, section, index)
    while end > start and not lines[end - 1].strip():
        end -= 1
    del lines[start - 1:end]
    out = "\n".join(lines)
    tomllib.loads(out)
    return out

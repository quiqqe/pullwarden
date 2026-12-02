"""Язык интерфейса, промптов и комментариев. Ключ перевода — русский текст в коде, английский — в catalog_en.py."""
import os
from importlib.resources import files

LANGS = {"en": "English", "ru": "Русский"}
DEFAULT = "ru"  # конфиги, созданные до выбора языка
_lang = DEFAULT


def set_lang(code: str) -> None:
    global _lang
    _lang = code


def lang() -> str:
    return _lang


def detect() -> str:
    """Конфига ещё нет: язык системы."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(var):
            return "ru" if os.environ[var].lower().startswith("ru") else "en"
    return "en"


def _t(text: str, *args) -> str:
    if _lang == "en":
        from .catalog_en import EN
        text = EN.get(text, text)
    return text.format(*args) if args else text


def prompt(name: str) -> str:
    return files("pullwarden").joinpath(f"prompts/{_lang}/{name}.md").read_text(encoding="utf-8")

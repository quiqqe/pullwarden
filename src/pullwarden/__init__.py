"""pullwarden: ревью PR и решение комментариев ревью силами AI-агентов."""
import sys

if sys.version_info < (3, 11):  # tomllib и синтаксис типов — с 3.11; без этого падало бы трассировкой
    sys.exit(f"pullwarden нужен Python 3.11+, а запущен {sys.version.split()[0]} ({sys.executable})")

__version__ = "0.1.0"

"""Importar este pacote registra os adaptadores de linguagem disponiveis (mesmo padrao de
`dbbridge/dialects/__init__.py`). Java/C#/Go/PHP/Ruby/Rust seguem o mesmo contrato (`base.py`) mas
ainda nao tem adaptador concreto nesta versao."""

from . import javascript, python, typescript  # noqa: F401
from .base import LanguageAdapter, all_languages, get_language, language_for_file, register_language

__all__ = ["LanguageAdapter", "all_languages", "get_language", "language_for_file", "register_language"]

"""Adaptador TypeScript — mesma deteccao por regex do adaptador JavaScript (ver `javascript.py`),
so muda a extensao de arquivo reconhecida. Nao duplica logica: reusa `_JsFamilyAdapter` inteira."""

from __future__ import annotations

from .base import register_language
from .javascript import _JsFamilyAdapter


class TypeScriptLanguageAdapter(_JsFamilyAdapter):
    name = "typescript"
    file_extensions = (".ts", ".tsx")


register_language(TypeScriptLanguageAdapter())

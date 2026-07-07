"""Dialeto SQL Server — estrutura preparada (Fase 5 do roadmap), ainda não implementado.

Quando chegar a hora: `IDENTITY(1,1)` como autoincrement, `NVARCHAR`/`DATETIME2`/`UNIQUEIDENTIFIER`
no mapa de tipos, `[colchetes]` como quoting de identificador (já previsto nos regexes de
dialects/sqlite.py como referência de padrão a seguir), e `TOP n` no lugar de `LIMIT` (fora do
escopo de DDL, mas relevante pro scanner/codemod quando entrar em cena).
"""
from __future__ import annotations

from ..core.parser import register_parser
from ..core.renderer import register_renderer
from ._stub import NotImplementedDialectParser, NotImplementedDialectRenderer

register_parser("sqlserver", NotImplementedDialectParser("sqlserver", "Fase 5"))
register_renderer("sqlserver", NotImplementedDialectRenderer("sqlserver", "Fase 5"))

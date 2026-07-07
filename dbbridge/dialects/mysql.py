"""Dialeto MySQL — estrutura preparada (Fase 2 do roadmap), ainda não implementado.

Quando chegar a hora: mapa de tipos (INT/TINYINT/AUTO_INCREMENT/ENUM nativo/JSON/DATETIME), parser
de CREATE TABLE no mesmo padrão de dialects/sqlite.py e dialects/postgres.py (reaproveitando
core/sql_lex.py pra split de statements/colunas), tratamento de `ON UPDATE CURRENT_TIMESTAMP`
(peculiaridade MySQL sem equivalente direto) e `ENGINE=InnoDB`/charset (ignorados na IR — são
metadados de armazenamento, não de schema lógico).
"""
from __future__ import annotations

from ..core.parser import register_parser
from ..core.renderer import register_renderer
from ._stub import NotImplementedDialectParser, NotImplementedDialectRenderer

register_parser("mysql", NotImplementedDialectParser("mysql", "Fase 2"))
register_renderer("mysql", NotImplementedDialectRenderer("mysql", "Fase 2"))

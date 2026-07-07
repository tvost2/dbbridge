"""DBBridge — plataforma genérica de conversão/análise/migração entre bancos de dados, baseada numa
Intermediate Representation (IR) canônica.

    Banco origem -> Parser do dialeto origem -> IR -> Renderer do dialeto destino -> Banco destino

Não é uma evolução ad-hoc pareada (SQLite->Postgres, SQLite->MySQL, ...) — é uma arquitetura N-para-N
através de UM modelo comum. Ver core/ir.py pra IR, core/planner.py pro pipeline completo.

    from dbbridge.core.planner import translate
    result = translate(sql, source_dialect="sqlite", target_dialect="postgres")
    print(result.sql)

Fase 1 (atual): IR completa + SQLite <-> PostgreSQL, scanner, codemod, CLI, rollback.
Dialetos MySQL/SQL Server: estrutura registrada, implementação nas Fases 2/5 (ver README.md).
"""
from . import dialects  # noqa: F401 — registra sqlite/postgres/mysql(stub)/sqlserver(stub)
from .compat.runtime import connect
from .core.planner import TranslationResult, translate

__version__ = "0.1.0"

__all__ = ["translate", "TranslationResult", "connect"]

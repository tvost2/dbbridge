"""Registro de capacidades por banco de dados — descreve honestamente o que a DBBridgeKit consegue
fazer hoje pra cada banco (parser/renderer reais, migração de schema/dados, validação, execução em
produção), usado pelo comando `dbbridge targets` e pelo roteamento de `dbbridge plan`.

Ver `docs/compatibility-matrix.md` pra matriz completa de suporte por banco.
"""

from .capabilities import (
    DatabaseCapabilities,
    SupportLevel,
    databases_by_family,
    get_database_capabilities,
    known_databases,
    level_at_least,
    normalize_database_name,
)

__all__ = [
    "DatabaseCapabilities",
    "SupportLevel",
    "databases_by_family",
    "get_database_capabilities",
    "known_databases",
    "level_at_least",
    "normalize_database_name",
]

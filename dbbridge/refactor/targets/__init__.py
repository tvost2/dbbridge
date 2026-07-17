"""Importar este pacote registra os geradores de estilo native-driver concretos (mesmo padrao de
`dbbridge/dialects/__init__.py`). janusgraph/couchdb/firestore/dynamodb nao tem gerador concreto
ainda (ver `capabilities.py`, continuam `blueprint_only`) — `get_target_style()` cai no fallback
`UnsupportedTargetStyleGenerator` pra esses."""

from . import document, graph, key_value, relational, search, wide_column  # noqa: F401
from .base import TargetStyleGenerator, get_target_style, register_target_style

__all__ = ["TargetStyleGenerator", "get_target_style", "register_target_style"]

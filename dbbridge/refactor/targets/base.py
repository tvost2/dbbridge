"""Contrato de "estilo de saida" do `eject` — gera o TEXTO de import/conexao nativa pro banco-alvo
numa linguagem especifica. So bancos com `rewrite=True` em `capabilities.py` tem gerador concreto
aqui (sqlite/postgres/mysql/mongodb); os demais levantam `NotImplementedError` com mensagem clara,
mesmo principio de `dialects/_stub.py` — nunca gerar codigo fingindo que sabemos a API nativa certa.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class TargetStyleGenerator(ABC):
    database: str

    @abstractmethod
    def native_import(self, language: str) -> str | None:
        """Statement de import/require a inserir no lugar do import do dbbridge. `None` quando a
        linguagem nao precisa de import extra (ex: sqlite3 ja e stdlib do Python)."""
        raise NotImplementedError

    @abstractmethod
    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        """Expressao de conexao nativa — `dsn_expr_text` e o texto EXATO (nao reavaliado) do
        argumento `dsn=`/`target_dsn` original, preservado como estava (variavel, literal, etc.)."""
        raise NotImplementedError


class UnsupportedTargetStyleGenerator(TargetStyleGenerator):
    def __init__(self, database: str, family: str):
        self.database = database
        self._family = family

    def native_import(self, language: str) -> str | None:
        raise NotImplementedError(
            f"Rewrite nativo para '{self.database}' ({self._family}) ainda nao implementado — "
            "plano fica em blueprint/manual_review, nunca em codigo gerado."
        )

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        raise NotImplementedError(
            f"Rewrite nativo para '{self.database}' ({self._family}) ainda nao implementado — "
            "plano fica em blueprint/manual_review, nunca em codigo gerado."
        )


_GENERATORS: dict[str, TargetStyleGenerator] = {}


def register_target_style(generator: TargetStyleGenerator) -> None:
    _GENERATORS[generator.database] = generator


def get_target_style(database: str) -> TargetStyleGenerator:
    from ..capabilities import get_database_capabilities

    if database in _GENERATORS:
        return _GENERATORS[database]
    caps = get_database_capabilities(database)
    family = caps.family.value if caps else "desconhecida"
    return UnsupportedTargetStyleGenerator(database, family)

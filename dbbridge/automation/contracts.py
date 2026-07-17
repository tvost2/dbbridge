"""Contratos comuns pra executores de destino "ao vivo" (conecta em servidor real, aplica
schema/dados reais, valida por conteudo).

Isto documenta e tipa uma forma que `neo4j_execution.py`/`opensearch_execution.py`/
`cassandra_execution.py` JA seguem informalmente hoje (cada um com sua classe
`<Db>SimulationExecutor.simulate()` + funcao `translate_error()` no modulo) — nao e uma reescrita
deles. `LiveDatabaseExecutor` formaliza esse padrao via `Protocol` estrutural (duck typing: as 3
classes ja conformam, sem precisar herdar de nada) pra guiar QUALQUER destino novo (SQL Server,
Oracle, Db2, Elasticsearch, ScyllaDB, CouchDB, DynamoDB, Firestore, ...) a produzir a mesma forma
testavel desde o primeiro commit, em vez de inventar uma forma ad-hoc por banco.

`ExecutionReceipt` e um recibo estruturado MAIS RICO que o `server_validation: dict` solto que os
3 executores atuais devolvem hoje (contagem + checksum + booleano de match, sem duracao/
retryability/idempotencia/versao do servidor — ver `docs/limitations.md`). Ele fica disponivel
pra uso imediato em qualquer executor NOVO; migrar os 3 existentes pra usa-lo e trabalho futuro
registrado separadamente (nao feito aqui de proposito, pra nao arriscar regressao nos testes
`test_cassandra_execution.py`/`test_neo4j_execution.py`/`test_opensearch_execution.py` que ja
passam contra servidor real hoje).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable


@dataclass
class ExecutionReceipt:
    """Recibo estruturado de UMA operacao contra um servidor real (aplicar schema, escrever lote,
    validar, etc.) — nunca um `True`/`False` solto. Pensado pra ser serializavel (`to_dict`) e
    reproduzivel/auditavel (mesmo principio do manifesto de migracao da Fase 10 do roadmap)."""

    operation: str  # ex: "apply_schema", "write_batch", "validate", "cleanup"
    target: str  # recurso afetado (keyspace/index/database/tabela — especifico do destino)
    ok: bool
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    duration_seconds: float | None = None
    records_affected: int | None = None
    checksum: str | None = None
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    retryable: bool = False
    idempotent: bool = False
    server_version: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "operation": self.operation,
            "target": self.target,
            "ok": self.ok,
            "started_at": self.started_at,
            "duration_seconds": self.duration_seconds,
            "records_affected": self.records_affected,
            "checksum": self.checksum,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "retryable": self.retryable,
            "idempotent": self.idempotent,
            "server_version": self.server_version,
            "metadata": self.metadata,
        }


@runtime_checkable
class LiveDatabaseExecutor(Protocol):
    """Forma estrutural que `Neo4jSimulationExecutor`/`OpenSearchSimulationExecutor`/
    `CassandraSimulationExecutor` ja seguem hoje: um metodo `simulate(...)` que conecta, aplica
    schema+dados reais contra um servidor real, e retorna um relatorio com validacao de conteudo.
    Novo executor (`sqlserver_execution.py`, etc.) deve implementar o mesmo verbo pra se manter
    consistente — mesma razao de nao ter `connect`/`apply`/`validate` como metodos separados aqui:
    os 3 destinos reais atuais fazem tudo dentro de uma unica chamada transacional/atomica por
    design (nao ha um meio-termo seguro de manter conexao aberta entre etapas nesta versao)."""

    def simulate(self, blueprint: Any, **kwargs: Any) -> Any: ...


@runtime_checkable
class SafetyGate(Protocol):
    """Forma estrutural de `is_safe_neo4j_target`/`is_safe_opensearch_target`/
    `is_safe_cassandra_target`/`is_safe_simulation_uri` (mongodb): recebe o endereco do destino e
    levanta se parecer producao, a menos que `confirm_production=True` seja passado explicitamente.
    Nunca retorna um booleano silencioso — a seguranca por padrao e o proprio efeito de levantar."""

    def __call__(self, target: str, *, confirm_production: bool = False) -> None: ...


@runtime_checkable
class ErrorTranslator(Protocol):
    """Forma estrutural de `translate_error()` em cada modulo `*_execution.py` — traduz excecao
    NATIVA do driver pra hierarquia canonica de `core/errors.py`. Nunca deve fazer `except
    Exception` genérico e esconder o tipo real (ver `core/errors.py::translate_error` central, que
    despacha pra cada modulo por dialeto)."""

    def __call__(self, exc: Exception) -> Exception: ...


__all__ = ["ExecutionReceipt", "LiveDatabaseExecutor", "SafetyGate", "ErrorTranslator"]

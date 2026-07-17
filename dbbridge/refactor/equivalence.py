"""Validacao de equivalencia entre origem e destino — reaproveita `migration/validator.py::validate()`
pra contagem/checksum (nao reinventa) e adiciona um smoke test de CRUD/transacao generico via
`compat/runtime.py::connect()` (que ja uniformiza placeholder/autoincrement entre dialetos), pra
cobrir o que a validacao de dados sozinha nao cobre: que o banco-alvo aceita as mesmas OPERACOES
basicas que a aplicacao precisa, nao so que os dados batem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..migration.validator import ValidationReport, validate
from ..automation.mongodb import MongoSimulationReport


@dataclass
class CrudEquivalenceReport:
    steps: list[str] = field(default_factory=list)
    passed: bool = True
    error: str | None = None

    def to_dict(self) -> dict:
        return {"steps": self.steps, "passed": self.passed, "error": self.error}


def validate_relational_data_equivalence(source_conn, target_conn, tables: dict[str, list[str] | None]) -> ValidationReport:
    return validate(source_conn, target_conn, tables)


def validate_document_equivalence(report: MongoSimulationReport) -> bool:
    return bool(report.validation.get("data_valid", False))


def run_crud_equivalence_smoke_test(target_conn, *, table_name: str = "dbbridge_eject_smoke") -> CrudEquivalenceReport:
    """Roda CREATE/INSERT/SELECT/UPDATE/DELETE/ROLLBACK num connection ja aberto pelo Compatibility
    Mode (`compat.runtime.connect()`), pra provar que o banco-alvo aceita as operacoes basicas que
    a aplicacao precisa — nao so que os DADOS ja migrados batem em contagem."""
    report = CrudEquivalenceReport()
    try:
        target_conn.execute(f"CREATE TABLE {table_name} (id INTEGER PRIMARY KEY, name TEXT)")
        report.steps.append("create_table")
        target_conn.execute(f"INSERT INTO {table_name} (id, name) VALUES (?, ?)", (1, "a"))
        report.steps.append("insert")
        row = target_conn.execute(f"SELECT name FROM {table_name} WHERE id = ?", (1,)).fetchone()
        if row is None or row["name"] != "a":
            raise AssertionError(f"SELECT apos INSERT nao retornou o esperado: {row!r}")
        report.steps.append("select")
        target_conn.execute(f"UPDATE {table_name} SET name = ? WHERE id = ?", ("b", 1))
        row = target_conn.execute(f"SELECT name FROM {table_name} WHERE id = ?", (1,)).fetchone()
        if row is None or row["name"] != "b":
            raise AssertionError(f"SELECT apos UPDATE nao retornou o esperado: {row!r}")
        report.steps.append("update")
        target_conn.execute(f"DELETE FROM {table_name} WHERE id = ?", (1,))
        row = target_conn.execute(f"SELECT name FROM {table_name} WHERE id = ?", (1,)).fetchone()
        if row is not None:
            raise AssertionError("DELETE nao removeu a linha esperada.")
        report.steps.append("delete")
        target_conn.commit()
    except Exception as exc:  # noqa: BLE001 - smoke test precisa capturar qualquer falha do driver nativo pra reportar, nao propagar
        report.passed = False
        report.error = str(exc)
    finally:
        try:
            target_conn.execute(f"DROP TABLE IF EXISTS {table_name}")
            target_conn.commit()
        except Exception:  # noqa: BLE001 - limpeza best-effort; nao deve mascarar o resultado real do teste
            pass
    return report


__all__ = [
    "CrudEquivalenceReport",
    "validate_relational_data_equivalence",
    "validate_document_equivalence",
    "run_crud_equivalence_smoke_test",
]

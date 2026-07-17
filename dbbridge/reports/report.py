"""Geração de relatório unificado — usado pelos comandos `scan`, `report`, `migrate-data`, `validate`
da CLI. Formato comum (texto/JSON) pra qualquer um dos resultados do pacote (ScanReport,
SchemaMigrationResult, DataMigrationResult, ValidationReport), sem cada comando reinventar a própria
formatação de saída.
"""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone


def _to_jsonable(obj):
    if is_dataclass(obj) and not isinstance(obj, type):
        return {k: _to_jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(v) for v in obj]
    if hasattr(obj, "__fspath__"):  # Path
        return str(obj)
    return obj


def render_report(title: str, payload, fmt: str = "text") -> str:
    """`payload` pode ser um objeto com `.to_dict()` (ScanReport/ValidationReport) ou qualquer
    dataclass (SchemaMigrationResult/DataMigrationResult) — normaliza os dois casos."""
    data = payload.to_dict() if hasattr(payload, "to_dict") else _to_jsonable(payload)

    if fmt == "json":
        return json.dumps(
            {
                "title": title,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "data": data,
            },
            indent=2,
            ensure_ascii=False,
        )

    lines = [f"=== {title} ===", f"Gerado em: {datetime.now(timezone.utc).isoformat()}", ""]
    lines.append(_dict_to_text(data))
    return "\n".join(lines)


def _dict_to_text(data, indent: int = 0) -> str:
    prefix = "  " * indent
    lines = []
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                lines.append(f"{prefix}{k}:")
                lines.append(_dict_to_text(v, indent + 1))
            else:
                lines.append(f"{prefix}{k}: {v}")
    elif isinstance(data, list):
        for item in data:
            lines.append(_dict_to_text(item, indent))
            lines.append("")
    else:
        lines.append(f"{prefix}{data}")
    return "\n".join(lines)

"""IA de transformacao do `eject` — usada SOMENTE pros casos que o planner determinista marcou como
ambiguos (`ConfidenceLevel.LOW`/precisa de decisao). Reaproveita o MESMO modelo de seguranca de
`automation/hybrid.py`: segredo sempre mascarado antes de sair da maquina do cliente, backend do
PROPRIO cliente (nunca a chave da OpenAI direto, exceto modo dev documentado), resposta validada por
schema antes de virar `Patch`.

A IA aqui SO pode propor UMA operacao (`rewrite_query`) sobre UM span especifico ja identificado
pelo scanner — nunca "edite o arquivo como quiser". `validate_ai_rewrite_response` rejeita qualquer
resposta que: falte campo obrigatorio, aponte pra arquivo/linha fora do que foi pedido, tenha
confianca fora de [0, 1], ou introduza um padrao destrutivo/segredo que nao existia no original.
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass, field

from ..automation.hybrid import sanitize_text
from .safety import detect_destructive_statements

__all__ = [
    "AIRewriteValidationError",
    "AIRewriteRequest",
    "AIRewriteResult",
    "build_ai_rewrite_payload",
    "validate_ai_rewrite_response",
    "request_ai_rewrite",
]


class AIRewriteValidationError(ValueError):
    pass


@dataclass
class AIRewriteRequest:
    file: str
    start_line: int
    end_line: int
    original_text: str
    target_database: str
    language: str
    source_database: str | None = None
    framework: str | None = None
    constraints: tuple[str, ...] = ()
    related_tests: tuple[str, ...] = ()
    rules_already_tried: tuple[str, ...] = ()
    semantic_differences: tuple[str, ...] = ()
    # Contexto da camada semantica (ver dbbridge/semantic/) — a IA recebe a OPERACAO estruturada,
    # o veredito de capacidade JA CALCULADO e a estrategia JA ESCOLHIDA, nunca so o texto cru da
    # query. Isso e o que impede a IA de "inventar" uma capacidade que o banco-alvo nao tem: o
    # veredito ja diz o que e possivel antes da IA ser consultada.
    semantic_operation: dict | None = None
    capability_verdict: dict | None = None
    strategy_decision: dict | None = None
    objective: str | None = None

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "original_text": sanitize_text(self.original_text),
            "target_database": self.target_database,
            "language": self.language,
            "source_database": self.source_database,
            "framework": self.framework,
            "constraints": list(self.constraints),
            "related_tests": list(self.related_tests),
            "rules_already_tried": list(self.rules_already_tried),
            "semantic_differences": list(self.semantic_differences),
            "semantic_operation": self.semantic_operation,
            "capability_verdict": self.capability_verdict,
            "strategy_decision": self.strategy_decision,
            "objective": self.objective,
        }


@dataclass
class AIRewriteResult:
    operation: str
    file: str
    start_line: int
    end_line: int
    replacement: str
    reason: str
    confidence: float
    semantic_changes: list[str] = field(default_factory=list)
    required_tests: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "operation": self.operation,
            "file": self.file,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "replacement": self.replacement,
            "reason": self.reason,
            "confidence": self.confidence,
            "semantic_changes": self.semantic_changes,
            "required_tests": self.required_tests,
        }


_ALLOWED_OPERATIONS = {"rewrite_query"}
_REQUIRED_FIELDS = {
    "operation",
    "file",
    "start_line",
    "end_line",
    "replacement",
    "reason",
    "confidence",
    "semantic_changes",
    "required_tests",
}


def build_ai_rewrite_payload(request: AIRewriteRequest) -> dict:
    return {"version": "1", "request": request.to_dict()}


def validate_ai_rewrite_response(raw: dict, request: AIRewriteRequest) -> AIRewriteResult:
    # A IA nunca pode "resolver" uma operacao que a camada semantica ja determinou ser
    # estruturalmente impossivel pro banco-alvo (ver dbbridge/semantic/capability_analyzer.py) —
    # nao importa quao confiante a resposta pareca, isso seria inventar uma capacidade inexistente.
    if request.capability_verdict is not None and request.capability_verdict.get("verdict") == "blocked":
        raise AIRewriteValidationError(
            "Operacao marcada como BLOCKED pelo Capability Analyzer — IA nao pode propor rewrite "
            f"pra algo estruturalmente impossivel no banco-alvo (motivo: {request.capability_verdict.get('reason')})."
        )

    missing = _REQUIRED_FIELDS - set(raw)
    if missing:
        raise AIRewriteValidationError(f"Resposta da IA sem campos obrigatorios: {sorted(missing)}")

    if raw["operation"] not in _ALLOWED_OPERATIONS:
        raise AIRewriteValidationError(f"Operacao '{raw['operation']}' nao permitida — so {_ALLOWED_OPERATIONS}.")

    # Escopo: a IA so pode reescrever EXATAMENTE o arquivo/span que foi pedido, nunca outro lugar.
    if raw["file"] != request.file or raw["start_line"] != request.start_line or raw["end_line"] != request.end_line:
        raise AIRewriteValidationError(
            "IA tentou editar arquivo/linhas fora do escopo pedido — "
            f"pedido={request.file}:{request.start_line}-{request.end_line}, "
            f"resposta={raw.get('file')}:{raw.get('start_line')}-{raw.get('end_line')}"
        )

    if not isinstance(raw["confidence"], (int, float)) or not (0.0 <= float(raw["confidence"]) <= 1.0):
        raise AIRewriteValidationError("confidence precisa ser numero entre 0 e 1.")

    if not isinstance(raw["replacement"], str) or not raw["replacement"].strip():
        raise AIRewriteValidationError("replacement precisa ser texto nao vazio.")

    original_destructive = set(detect_destructive_statements(request.original_text))
    new_destructive = set(detect_destructive_statements(raw["replacement"])) - original_destructive
    if new_destructive:
        raise AIRewriteValidationError(
            f"IA introduziu operacao destrutiva nao presente no original: {sorted(new_destructive)}"
        )

    sanitized_replacement = sanitize_text(raw["replacement"])
    if sanitized_replacement != raw["replacement"]:
        raise AIRewriteValidationError("IA tentou introduzir segredo/credencial no codigo — rejeitado.")

    if not isinstance(raw["semantic_changes"], list) or not isinstance(raw["required_tests"], list):
        raise AIRewriteValidationError("semantic_changes/required_tests precisam ser listas.")

    return AIRewriteResult(
        operation=raw["operation"],
        file=raw["file"],
        start_line=raw["start_line"],
        end_line=raw["end_line"],
        replacement=raw["replacement"],
        reason=str(raw["reason"]),
        confidence=float(raw["confidence"]),
        semantic_changes=list(raw["semantic_changes"]),
        required_tests=list(raw["required_tests"]),
    )


def request_ai_rewrite(
    request: AIRewriteRequest, *, backend_url: str | None = None, client_token: str | None = None
) -> AIRewriteResult:
    """Mesma politica de `automation/hybrid.py::request_ai_advice`: SO fala com o backend do
    PROPRIO cliente (`DBBRIDGE_AI_ENDPOINT`/`DBBRIDGE_CLIENT_TOKEN`), nunca a OpenAI direto — a
    unica excecao documentada em todo o projeto e modo desenvolvimento local via `OPENAI_API_KEY`,
    que continua sendo responsabilidade de `advisor.py`, nao deste modulo."""
    backend_url = backend_url or os.environ.get("DBBRIDGE_AI_ENDPOINT")
    client_token = client_token or os.environ.get("DBBRIDGE_CLIENT_TOKEN")
    if not backend_url or not client_token:
        raise AIRewriteValidationError("DBBRIDGE_AI_ENDPOINT/DBBRIDGE_CLIENT_TOKEN nao configurados")

    payload = build_ai_rewrite_payload(request)
    req = urllib.request.Request(
        backend_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {client_token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    return validate_ai_rewrite_response(raw, request)

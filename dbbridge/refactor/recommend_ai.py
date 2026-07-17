"""Enriquecimento por IA do `RecommendationReport` (`refactor/recommend.py`) — mesmo padrão de
`automation/hybrid.py::request_ai_advice` (POST com Bearer token pro mesmo `DBBRIDGE_AI_ENDPOINT`,
resposta validada no lado do CLIENTE mesmo já validada no servidor — defesa em profundidade), mas
com um contrato de payload/resposta PRÓPRIO: aqui a IA só explica/narra um ranking DETERMINÍSTICO
já calculado, nunca decide o ranking sozinha.

Rota do servidor: `POST {DBBRIDGE_AI_ENDPOINT}/recommend` (ver `dbbridge/aiserver/server.py`) — path
diferente da rota raiz usada pelo contrato de conciliação de migração único, pra não colidir.
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass, field

from .recommend import RecommendationReport


class RecommendationAIError(ValueError):
    pass


@dataclass
class RecommendationAdvice:
    overall_recommendation: str
    narrative: str
    caveats: list[str] = field(default_factory=list)
    confidence: float = 0.0

    def to_dict(self) -> dict:
        return {
            "overall_recommendation": self.overall_recommendation,
            "narrative": self.narrative,
            "caveats": self.caveats,
            "confidence": self.confidence,
        }


def build_recommendation_payload(report: RecommendationReport) -> dict:
    return {
        "version": "1",
        "source_dialect": report.source_dialect,
        "candidates": [c.to_dict() for c in report.candidates],
        "most_recommended": report.most_recommended,
        "easiest_migration": report.easiest_migration,
    }


def validate_recommendation_response(raw: dict, report: RecommendationReport) -> RecommendationAdvice:
    """Mesma disciplina de `automation/hybrid.py::validate_ai_response`: nunca confia cegamente na
    resposta do servidor (mesmo que o servidor de referência já valide o mesmo contrato) —
    `overall_recommendation` que não bate com nenhum candidato REAL deste relatório é rejeitado
    aqui também, caindo pro pick determinístico em vez de propagar uma alucinação."""
    required = {"overall_recommendation", "narrative", "caveats", "confidence"}
    missing = required - set(raw)
    if missing:
        raise RecommendationAIError(f"Resposta da IA sem campos obrigatórios: {sorted(missing)}")

    valid_targets = {c.target for c in report.candidates}
    recommendation = raw["overall_recommendation"]
    if recommendation not in valid_targets:
        recommendation = report.most_recommended

    return RecommendationAdvice(
        overall_recommendation=str(recommendation),
        narrative=str(raw["narrative"]),
        caveats=[str(c) for c in (raw.get("caveats") or [])],
        confidence=float(raw.get("confidence", 0.0)),
    )


def request_recommendation_advice(
    report: RecommendationReport,
    *,
    backend_url: str | None = None,
    client_token: str | None = None,
    timeout: float = 60.0,
) -> RecommendationAdvice:
    backend_url = backend_url or os.environ.get("DBBRIDGE_AI_ENDPOINT")
    client_token = client_token or os.environ.get("DBBRIDGE_CLIENT_TOKEN")
    if not backend_url or not client_token:
        raise RecommendationAIError("DBBRIDGE_AI_ENDPOINT/DBBRIDGE_CLIENT_TOKEN nao configurados")

    payload = build_recommendation_payload(report)
    url = backend_url.rstrip("/") + "/recommend"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {client_token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    return validate_recommendation_response(raw, report)


__all__ = [
    "RecommendationAIError",
    "RecommendationAdvice",
    "build_recommendation_payload",
    "validate_recommendation_response",
    "request_recommendation_advice",
]

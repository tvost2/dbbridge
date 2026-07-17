"""Niveis de confianca de uma transformacao proposta pelo `eject`, e o gate que decide se ela pode
ser aplicada automaticamente — a mesma logica vale pra decisao deterministica (regra formal) e pra
decisao da IA (`ai_rewrite.py`), pra nao ter dois criterios de "posso aplicar isso?" divergentes.
"""

from __future__ import annotations

from enum import Enum


class ConfidenceLevel(str, Enum):
    DETERMINISTIC = "deterministic"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    MANUAL = "manual"
    BLOCKED = "blocked"


_ORDER = {
    ConfidenceLevel.BLOCKED: 0,
    ConfidenceLevel.MANUAL: 1,
    ConfidenceLevel.LOW: 2,
    ConfidenceLevel.MEDIUM: 3,
    ConfidenceLevel.HIGH: 4,
    ConfidenceLevel.DETERMINISTIC: 5,
}

# Score numerico so pra classificar decisao de IA (regra formal sempre entra como DETERMINISTIC,
# sem score) — ver `confidence_from_score`.
_SCORE_THRESHOLDS: tuple[tuple[float, ConfidenceLevel], ...] = (
    (0.90, ConfidenceLevel.HIGH),
    (0.70, ConfidenceLevel.MEDIUM),
)


def confidence_from_score(score: float) -> ConfidenceLevel:
    for threshold, level in _SCORE_THRESHOLDS:
        if score >= threshold:
            return level
    return ConfidenceLevel.LOW


def meets_minimum(level: ConfidenceLevel, minimum: ConfidenceLevel) -> bool:
    return _ORDER[level] >= _ORDER[minimum]


def can_auto_apply(
    level: ConfidenceLevel, *, min_confidence: ConfidenceLevel = ConfidenceLevel.HIGH, allow_medium: bool = False
) -> bool:
    """Regra padrao (ver spec `eject`):
    - `deterministic`/`high` podem ser aplicados por padrao (`min_confidence` default = `high`).
    - `medium` exige `--allow-medium-confidence` OU `--min-confidence medium` (ou mais permissivo).
    - `low`/`manual`/`blocked` NUNCA sao aplicados automaticamente, nao importa a flag.
    """
    if level in (ConfidenceLevel.LOW, ConfidenceLevel.MANUAL, ConfidenceLevel.BLOCKED):
        return False
    if level == ConfidenceLevel.MEDIUM:
        return allow_medium or meets_minimum(ConfidenceLevel.MEDIUM, min_confidence)
    return meets_minimum(level, min_confidence)

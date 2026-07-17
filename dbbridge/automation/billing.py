"""Billing e empacotamento comercial do modo auto."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class BillingTier:
    name: str
    audience: str
    monthly_usd: int | None
    included_auto_runs: int | str
    features: tuple[str, ...]
    limits: tuple[str, ...] = ()
    upgrade_triggers: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "audience": self.audience,
            "monthly_usd": self.monthly_usd,
            "included_auto_runs": self.included_auto_runs,
            "features": list(self.features),
            "limits": list(self.limits),
            "upgrade_triggers": list(self.upgrade_triggers),
        }


@dataclass(frozen=True)
class AutoModeBillingPlan:
    product: str
    positioning: str
    tiers: tuple[BillingTier, ...]
    usage_metering: tuple[str, ...]
    billable_events: tuple[str, ...]
    non_billable_events: tuple[str, ...]
    sales_advantages: tuple[str, ...]
    quality_evidence: dict = field(default_factory=dict)
    safety_guards: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "product": self.product,
            "positioning": self.positioning,
            "tiers": [tier.to_dict() for tier in self.tiers],
            "usage_metering": list(self.usage_metering),
            "billable_events": list(self.billable_events),
            "non_billable_events": list(self.non_billable_events),
            "sales_advantages": list(self.sales_advantages),
            "quality_evidence": self.quality_evidence,
            "safety_guards": list(self.safety_guards),
        }


def build_auto_mode_billing_plan(
    *,
    pytest_passed: int = 314,
    pytest_skipped: int = 12,
    verified_date: str = "2026-07-12",
) -> AutoModeBillingPlan:
    evidence = {
        "verified_date": verified_date,
        "pytest_passed": pytest_passed,
        "pytest_skipped_optional": pytest_skipped,
        "ruff": "passed",
        "mypy": "passed",
        "commercial_targets": ["sqlite", "postgres", "mysql", "mongodb"],
    }
    return AutoModeBillingPlan(
        product="DBBridgeKit Auto",
        positioning=(
            "Um comando so (`dbbridge auto`) planeja, aplica, migra dados e valida a troca de "
            "banco sem atrito pros 4 bancos comerciais: SQLite, PostgreSQL, MySQL (schema+dados "
            "reais de ponta a ponta) e MongoDB (simulacao real via PyMongo). Nas tiers premium, o "
            "mesmo comando tambem concilia decisoes de modelagem com IA (embed/reference, "
            "particionamento) sem nunca aplicar uma decisao conflitante sozinho."
        ),
        tiers=(
            BillingTier(
                name="Developer",
                audience="Indie devs e projetos pequenos validando uma migracao pontual.",
                monthly_usd=49,
                included_auto_runs=20,
                features=(
                    "plan/auto dry-run ilimitado local",
                    "SQLite <-> PostgreSQL <-> MySQL schema apply",
                    "relatorios JSON/texto",
                    "MongoDB memory simulation via auto (--mongo-target-uri memory://)",
                ),
                limits=(
                    "sem migracao de dados entre servidores (--source-dsn/--target-dsn)",
                    "sem backend de IA hospedado nem conciliacao por IA",
                    "sem suporte prioritario",
                ),
                upgrade_triggers=("precisa migrar dados de verdade", "precisa de IA hospedada"),
            ),
            BillingTier(
                name="Professional",
                audience="Times pequenos migrando apps reais com revisao e validacao.",
                monthly_usd=199,
                included_auto_runs=250,
                features=(
                    "tudo do Developer",
                    "`auto` de ponta a ponta pra SQLite/PostgreSQL/MySQL: schema + copia de dados "
                    "+ validacao de contagem/checksum, sem atrito, no mesmo comando",
                    "simulacao MongoDB REAL (banco temporario via PyMongo) direto por "
                    "`auto --mongo-target-uri`, sem precisar de um comando `simulate` separado",
                    "backend de IA via token do cliente (`--ai`, readiness simples)",
                    "scan/codemod com backup",
                ),
                limits=(
                    "sem conciliacao por IA decisao-a-decisao (`--ai-conciliation` e Business+)",
                    "NoSQL production apply bloqueado",
                ),
                upgrade_triggers=("SLA", "multi-tenant", "auditoria centralizada", "conciliacao por IA"),
            ),
            BillingTier(
                name="Business",
                audience="Agencias e empresas com multiplos projetos ou ambientes — tier premium.",
                monthly_usd=799,
                included_auto_runs=1500,
                features=(
                    "tudo do Professional",
                    "`--ai-conciliation` (hybrid.py): a IA propoe decisao por entidade "
                    "(embed/reference, particionamento) pros 4 bancos, e qualquer conflito com "
                    "uma decisao deterministica ja tomada BLOQUEIA a aplicacao automatica em vez "
                    "de ser resolvido sozinho — zero atrito ate a linha em que revisao humana "
                    "realmente importa",
                    "relatorios de readiness por ambiente",
                    "politicas de aprovacao por owner",
                    "suporte de migracao assistida",
                    "roadmap priorizado para adaptadores",
                ),
                limits=("cutover de producao exige aprovacao explicita",),
                upgrade_triggers=("compliance customizado", "volume acima do pacote"),
            ),
            BillingTier(
                name="Enterprise",
                audience="Operacoes criticas, compliance e migracoes com requisitos dedicados — tier premium.",
                monthly_usd=None,
                included_auto_runs="custom",
                features=(
                    "tudo do Business",
                    "SLA e suporte dedicado",
                    "implantacao privada do backend de IA",
                    "contratos de seguranca e auditoria",
                    "adaptadores customizados sob escopo",
                ),
                limits=("preco sob contrato",),
                upgrade_triggers=("requisitos legais", "ambiente isolado", "adaptador exclusivo"),
            ),
        ),
        usage_metering=(
            "auto_run: execucao do comando auto por projeto/alvo",
            "ai_advice: chamada ao backend de IA para enriquecer plano",
            "ai_conciliation: chamada ao backend de IA pra conciliar decisoes por entidade (Business+)",
            "data_validation: validacao de contagem/checksum por tabela",
            "mongodb_simulation: simulacao temporaria via PyMongo, reachable direto por auto",
        ),
        billable_events=(
            "auto com --ai",
            "auto com --ai-conciliation",
            "auto com --source-dsn e --tables (SQLite/PostgreSQL/MySQL)",
            "auto ou simulate contra URI MongoDB real",
            "relatorio de readiness salvo/exportado",
        ),
        non_billable_events=(
            "plan local sem IA",
            "targets",
            "doctor",
            "dry-run local sem backend",
        ),
        sales_advantages=(
            "reduz risco porque aplica gates deterministicos antes da IA",
            "mantem a chave OpenAI no backend do fornecedor, nao na biblioteca do cliente",
            "vende primeiro o que esta testado e bloqueia o que ainda seria perigoso",
            "gera JSON auditavel para integrar com dashboard, CRM ou portal de cliente",
            "um unico comando (auto) cobre os 4 bancos comerciais, sem comando separado por banco",
        ),
        quality_evidence=evidence,
        safety_guards=(
            "NoSQL apply de producao bloqueado",
            "operacoes destrutivas nao fazem parte do fluxo automatico",
            "casos REVIEW_REQUIRED exigem autorizacao humana",
            "MongoDB usa database temporario e remove por padrao",
        ),
    )

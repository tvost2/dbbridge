"""Analise de prontidao com sugestoes opcionais por OpenAI.

A IR detecta conflitos de schema/codigo de forma deterministica. A IA entra como consultora:
explica impacto e sugere plano de correcao, mas nao autoriza nem aplica nada sozinha.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from ..reports.report import _to_jsonable
from ..scanner.scanner import scan_project
from .planner import StackTransitionPlan


@dataclass
class ReadinessFinding:
    category: str
    target: str
    risk: str
    reason: str
    suggestion: str | None = None


@dataclass
class MigrationReadinessReport:
    ready: bool
    source: str
    target: str
    findings: list[ReadinessFinding] = field(default_factory=list)
    ai_enabled: bool = False
    ai_summary: str | None = None
    ai_actions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ready": self.ready,
            "source": self.source,
            "target": self.target,
            "ai_enabled": self.ai_enabled,
            "ai_summary": self.ai_summary,
            "ai_actions": self.ai_actions,
            "findings": [_to_jsonable(f) for f in self.findings],
        }


def build_readiness_report(
    plan: StackTransitionPlan,
    *,
    code_path: str | Path | None = None,
) -> MigrationReadinessReport:
    findings: list[ReadinessFinding] = []
    for issue in plan.issues:
        findings.append(
            ReadinessFinding(
                "schema",
                issue.target,
                issue.risk.value,
                issue.reason,
                issue.suggestion,
            )
        )

    if code_path is not None:
        scan = scan_project(Path(code_path), plan.source_dialect, plan.target)
        for item in scan.findings:
            findings.append(
                ReadinessFinding(
                    "code",
                    f"{item.file}:{item.line}",
                    item.risk.lower(),
                    item.snippet,
                    item.suggestion,
                )
            )

    ready = not findings and plan.can_auto_apply
    return MigrationReadinessReport(ready, plan.source_dialect, plan.target, findings)


def _extract_json_object(text: str) -> dict:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


class OpenAIMigrationAdvisor:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        backend_url: str | None = None,
        client_token: str | None = None,
    ):
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self.model = model or os.environ.get("DBBRIDGE_OPENAI_MODEL", "gpt-4.1-mini")
        self.backend_url = backend_url or os.environ.get("DBBRIDGE_AI_ENDPOINT")
        self.client_token = client_token or os.environ.get("DBBRIDGE_CLIENT_TOKEN")

    @property
    def available(self) -> bool:
        return bool((self.backend_url and self.client_token) or self.api_key)

    def advise(self, report: MigrationReadinessReport) -> MigrationReadinessReport:
        if not self.available:
            report.ai_enabled = False
            report.ai_summary = (
                "IA nao configurada; defina DBBRIDGE_AI_ENDPOINT + DBBRIDGE_CLIENT_TOKEN "
                "ou OPENAI_API_KEY apenas em modo desenvolvimento."
            )
            report.ai_actions = [f.suggestion for f in report.findings if f.suggestion]
            return report

        if self.backend_url and self.client_token:
            return self._advise_via_backend(report)

        return self._advise_direct_openai(report)

    def _apply_ai_payload(self, report: MigrationReadinessReport, data: dict) -> MigrationReadinessReport:
        report.ai_enabled = True
        report.ai_summary = data.get("summary")
        report.ai_actions = list(data.get("actions") or [])
        report.ready = bool(data.get("ready")) and report.ready
        return report

    def _advise_via_backend(self, report: MigrationReadinessReport) -> MigrationReadinessReport:
        assert self.backend_url is not None
        payload = {
            "kind": "dbbridge.migration_readiness.v1",
            "report": report.to_dict(),
        }
        req = urllib.request.Request(
            self.backend_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.client_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if "summary" not in data and "report" in data:
            data = data["report"]
        return self._apply_ai_payload(report, data)

    def _advise_direct_openai(self, report: MigrationReadinessReport) -> MigrationReadinessReport:
        payload = {
            "model": self.model,
            "input": [
                {
                    "role": "system",
                    "content": (
                        "Voce e um arquiteto de migracao de bancos. Responda somente JSON valido "
                        "com summary:string, actions:array[string], ready:boolean. Nunca autorize "
                        "migracao se houver risco sem revisao humana."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(report.to_dict(), ensure_ascii=False),
                },
            ],
        }
        req = urllib.request.Request(
            "https://api.openai.com/v1/responses",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        text = raw.get("output_text")
        if text is None:
            parts = []
            for item in raw.get("output", []):
                for content in item.get("content", []):
                    if content.get("type") in ("output_text", "text"):
                        parts.append(content.get("text", ""))
            text = "\n".join(parts)

        data = _extract_json_object(text or "{}")
        return self._apply_ai_payload(report, data)

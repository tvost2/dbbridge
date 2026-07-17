"""`eject` — converte definitivamente um projeto que usa DBBridge (ou driver nativo/ORM/query
builder/repository ja existente) pra usar SOMENTE um banco-alvo, sem precisar manter o DBBridge
como dependencia de runtime depois.

API publica:

```python
from dbbridge.refactor import EjectConfig, eject_project

result = eject_project(EjectConfig(project_root=".", target="postgres", dry_run=True))
```

Ver `docs/guide.md` (secao "Conversao definitiva e remocao do DBBridge") pra fluxo completo,
niveis de suporte por banco (`capabilities.py`) e limitacoes reais desta versao.
"""

from .capabilities import DatabaseCapabilities, SupportLevel, get_database_capabilities, known_databases
from .confidence import ConfidenceLevel
from .ejector import EjectConfig, EjectResult, eject_project
from .planner import EjectDecision, EjectPlan, plan_eject
from .project_ir import build_project_ir
from .rollback import RollbackResult, rollback_eject

__all__ = [
    "EjectConfig",
    "EjectResult",
    "eject_project",
    "EjectPlan",
    "EjectDecision",
    "plan_eject",
    "build_project_ir",
    "RollbackResult",
    "rollback_eject",
    "DatabaseCapabilities",
    "SupportLevel",
    "get_database_capabilities",
    "known_databases",
    "ConfidenceLevel",
]

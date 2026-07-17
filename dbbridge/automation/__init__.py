"""Planejamento automatico de transicoes de stack."""

from .auto import AutoTransitionResult, auto_transition
from .advisor import MigrationReadinessReport, OpenAIMigrationAdvisor, ReadinessFinding, build_readiness_report
from .billing import AutoModeBillingPlan, BillingTier, build_auto_mode_billing_plan
from .blueprint import BlueprintDecision, UniversalBlueprint, blueprint_from_schema
from .capabilities import CapabilityMatrix, TargetCapability, build_capability_matrix, target_capability
from .code_analysis import CodeAnalysisReport, CodeImpact, PatchPreview, analyze_codebase
from .executor import ExecutionEvent, TransitionExecutionResult, execute_transition_plan
from .hybrid import (
    AIAdvice,
    AIValidationError,
    FinalMigrationPlan,
    build_ai_payload,
    merge_plan_with_ai,
    request_ai_advice,
    validate_ai_response,
)
from .mongodb import (
    MongoDataTransformer,
    MongoLoadPlan,
    MongoLoadPlanner,
    MongoMaterializedPlan,
    MongoMaterializer,
    MongoRenderer,
    MongoSimulationExecutor,
    MongoSimulationReport,
    MongoTargetPlugin,
    MongoValidationResult,
    MongoValidator,
    sanitize_mongo_uri,
)
from .planner import PlanIssue, PlanStep, StackTransitionPlan, plan_schema_transition
from .targets import TargetProfile, get_target_profile, infer_data_model, known_targets

__all__ = [
    "AIAdvice",
    "AIValidationError",
    "AutoTransitionResult",
    "AutoModeBillingPlan",
    "BillingTier",
    "BlueprintDecision",
    "CapabilityMatrix",
    "CodeAnalysisReport",
    "CodeImpact",
    "ExecutionEvent",
    "FinalMigrationPlan",
    "MigrationReadinessReport",
    "MongoDataTransformer",
    "MongoLoadPlan",
    "MongoLoadPlanner",
    "MongoMaterializedPlan",
    "MongoMaterializer",
    "MongoRenderer",
    "MongoSimulationExecutor",
    "MongoSimulationReport",
    "MongoTargetPlugin",
    "MongoValidationResult",
    "MongoValidator",
    "OpenAIMigrationAdvisor",
    "PatchPreview",
    "PlanIssue",
    "PlanStep",
    "ReadinessFinding",
    "StackTransitionPlan",
    "TargetProfile",
    "TargetCapability",
    "TransitionExecutionResult",
    "UniversalBlueprint",
    "analyze_codebase",
    "auto_transition",
    "blueprint_from_schema",
    "build_ai_payload",
    "build_auto_mode_billing_plan",
    "build_capability_matrix",
    "build_readiness_report",
    "execute_transition_plan",
    "get_target_profile",
    "infer_data_model",
    "known_targets",
    "merge_plan_with_ai",
    "plan_schema_transition",
    "request_ai_advice",
    "sanitize_mongo_uri",
    "target_capability",
    "validate_ai_response",
]

"""Shared contracts for the Phase D capability pipeline.

All values here are explicit: pipeline status is never inferred from a passing
command, and an unknown measurement is never represented as zero.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

CONTRACT_VERSION = "phase-d-pipeline-v1"
ARTIFACT_SCHEMA = "phase-d-pipeline/artifact-v1"
INVENTORY_SCHEMA = "phase-d-pipeline/inventory-v1"
CATALOG_SCHEMA = "phase-d-pipeline/catalog-v1"
ASSESSMENT_SCHEMA = "phase-d-pipeline/assessment-v1"
BENCHMARK_SCHEMA = "phase-d-pipeline/benchmark-v1"
HANDOFF_SCHEMA = "phase-d-pipeline/handoff-v1"
VERIFICATION_SCHEMA = "phase-d-pipeline/verification-v1"
USAGE_SCHEMA = "phase-d-pipeline/usage-v1"
REPORT_SCHEMA = "phase-d-pipeline/report-v1"
CAPABILITY_RULES_VERSION = "capability-rules-v1"
CHECKS_VERSION = "phase-d-checks-v1"
PARSER_VERSION = "pipeline-manifest-csv-v1"

HOLDOUT_CONTAMINATED_ID = "paper-042"
HOLDOUT_NOTE = (
    "paper-042 was labelled validation in the collection manifest but already "
    "drove native_microscopy@1 implementation; it is not an unseen holdout."
)


class PaperRole(StrEnum):
    DEVELOPMENT = "development"
    VALIDATION = "validation"
    CONTAMINATED = "development_contaminated"


class IdentityState(StrEnum):
    UNKNOWN = "unknown"
    VERIFIED = "verified"
    MISMATCH = "mismatch"
    UNAVAILABLE = "unavailable"
    BLOCKED = "blocked"


class ExtractionState(StrEnum):
    PENDING = "pending"
    CACHED = "cached"
    EXTRACTED = "extracted"
    BLOCKED = "blocked"


class AssessmentOutcome(StrEnum):
    PENDING = "pending"
    GAP_PROPOSED = "gap_proposed"
    COVERED_BY_EXISTING = "covered_by_existing"
    BLOCKED_MISSING_INPUT = "blocked_missing_input"
    UNSUPPORTED = "unsupported"
    STALE = "stale"


class TaskState(StrEnum):
    PROPOSED = "proposed"
    BENCHMARK_READY = "benchmark_ready"
    READY = "ready"
    RUNNING = "running"
    IMPLEMENTED = "implemented"
    VERIFYING = "verifying"
    TECHNICALLY_VERIFIED = "technically_verified"
    AWAITING_REVIEW = "awaiting_review"
    ACCEPTED = "accepted"
    FAILED = "failed"
    CANCELLED = "cancelled"
    STALE = "stale"


class AttemptState(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    INTERRUPTED = "interrupted"
    RECONCILED = "reconciled"


class ReviewState(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    CHANGES_REQUESTED = "changes_requested"


class UsageKind(StrEnum):
    MEASURED = "measured"
    ESTIMATE = "estimate"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class UsageValue:
    kind: UsageKind
    value: float | None = None
    unit: str = ""

    def as_dict(self) -> dict[str, object]:
        return {"kind": str(self.kind), "value": self.value, "unit": self.unit}


UNKNOWN_TOKENS = UsageValue(UsageKind.UNKNOWN, None, "tokens")
UNKNOWN_COST = UsageValue(UsageKind.UNKNOWN, None, "usd")


@dataclass(frozen=True)
class Usage:
    input_tokens: UsageValue = UNKNOWN_TOKENS
    output_tokens: UsageValue = UNKNOWN_TOKENS
    cached_tokens: UsageValue = UNKNOWN_TOKENS
    cost_usd: UsageValue = UNKNOWN_COST
    source: str = "not_reported"

    def as_dict(self) -> dict[str, object]:
        return {
            "input_tokens": self.input_tokens.as_dict(),
            "output_tokens": self.output_tokens.as_dict(),
            "cached_tokens": self.cached_tokens.as_dict(),
            "cost_usd": self.cost_usd.as_dict(),
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, object]) -> Usage:
        def value(key: str, default: UsageValue) -> UsageValue:
            item = raw.get(key)
            if not isinstance(item, dict):
                return default
            kind = str(item.get("kind", UsageKind.UNKNOWN))
            amount = item.get("value")
            number = float(amount) if isinstance(amount, (int, float)) else None
            return UsageValue(UsageKind(kind), number, str(item.get("unit", "")))

        return cls(
            input_tokens=value("input_tokens", UNKNOWN_TOKENS),
            output_tokens=value("output_tokens", UNKNOWN_TOKENS),
            cached_tokens=value("cached_tokens", UNKNOWN_TOKENS),
            cost_usd=value("cost_usd", UNKNOWN_COST),
            source=str(raw.get("source", "not_reported")),
        )


@dataclass(frozen=True)
class EvidenceRef:
    path: str
    sha256: str
    locator: str
    description: str

    def as_dict(self) -> dict[str, str]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "locator": self.locator,
            "description": self.description,
        }


@dataclass
class AssessmentProposal:
    paper_id: str
    batch: str
    outcome: AssessmentOutcome
    evidence_refs: list[EvidenceRef] = field(default_factory=list)
    supported_needs: list[dict[str, object]] = field(default_factory=list)
    gaps: list[dict[str, object]] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    review_state: ReviewState = ReviewState.PENDING
    provider: str = "deterministic-fake"
    cache_key: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "paper_id": self.paper_id,
            "batch": self.batch,
            "outcome": str(self.outcome),
            "evidence_refs": [item.as_dict() for item in self.evidence_refs],
            "supported_needs": self.supported_needs,
            "gaps": self.gaps,
            "missing_inputs": self.missing_inputs,
            "assumptions": self.assumptions,
            "review_state": str(self.review_state),
            "provider": self.provider,
            "cache_key": self.cache_key,
        }


@dataclass(frozen=True)
class TaskRequest:
    task_id: str
    fingerprint: str
    handoff_path: str
    benchmark_paths: tuple[str, ...]
    checkout_path: str
    output_path: str
    allowed_paths: tuple[str, ...]
    allowed_commands: tuple[str, ...]
    required_checks: tuple[str, ...]
    stopping_conditions: tuple[str, ...]
    expected_deliverables: tuple[str, ...]
    timeout_seconds: int
    max_output_bytes: int
    prompt_budget_bytes: int
    scenario: str = "success"
    model: str = ""
    metadata: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "fingerprint": self.fingerprint,
            "handoff_path": self.handoff_path,
            "benchmark_paths": list(self.benchmark_paths),
            "checkout_path": self.checkout_path,
            "output_path": self.output_path,
            "allowed_paths": list(self.allowed_paths),
            "allowed_commands": list(self.allowed_commands),
            "required_checks": list(self.required_checks),
            "stopping_conditions": list(self.stopping_conditions),
            "expected_deliverables": list(self.expected_deliverables),
            "timeout_seconds": self.timeout_seconds,
            "max_output_bytes": self.max_output_bytes,
            "prompt_budget_bytes": self.prompt_budget_bytes,
            "scenario": self.scenario,
            "model": self.model,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class RunResult:
    status: AttemptState
    usage: Usage
    patch_path: str = ""
    log_path: str = ""
    final_status: dict[str, object] = field(default_factory=dict)
    error: str = ""
    runner_version: str = ""
    output_truncated: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "status": str(self.status),
            "usage": self.usage.as_dict(),
            "patch_path": self.patch_path,
            "log_path": self.log_path,
            "final_status": self.final_status,
            "error": self.error,
            "runner_version": self.runner_version,
            "output_truncated": self.output_truncated,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, object]) -> RunResult:
        usage_raw = raw.get("usage")
        usage = Usage.from_dict(usage_raw) if isinstance(usage_raw, dict) else Usage()
        final = raw.get("final_status")
        return cls(
            status=AttemptState(str(raw.get("status", AttemptState.FAILED))),
            usage=usage,
            patch_path=str(raw.get("patch_path", "")),
            log_path=str(raw.get("log_path", "")),
            final_status=final if isinstance(final, dict) else {},
            error=str(raw.get("error", "")),
            runner_version=str(raw.get("runner_version", "")),
            output_truncated=bool(raw.get("output_truncated", False)),
        )


@dataclass(frozen=True)
class PipelineLimits:
    timeout_seconds: int = 120
    max_output_bytes: int = 65536
    prompt_budget_bytes: int = 16384
    max_attempts: int = 2
    max_handoff_bytes: int = 8192

    def as_dict(self) -> dict[str, int]:
        return {
            "timeout_seconds": self.timeout_seconds,
            "max_output_bytes": self.max_output_bytes,
            "prompt_budget_bytes": self.prompt_budget_bytes,
            "max_attempts": self.max_attempts,
            "max_handoff_bytes": self.max_handoff_bytes,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PipelineLimits:
        return cls(
            timeout_seconds=int(raw.get("timeout_seconds", 120)),
            max_output_bytes=int(raw.get("max_output_bytes", 65536)),
            prompt_budget_bytes=int(raw.get("prompt_budget_bytes", 16384)),
            max_attempts=int(raw.get("max_attempts", 2)),
            max_handoff_bytes=int(raw.get("max_handoff_bytes", 8192)),
        )

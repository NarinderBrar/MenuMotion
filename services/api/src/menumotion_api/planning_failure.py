"""Stable author-facing planning failures and bounded manual recovery."""

from typing import Any
from uuid import UUID

from menumotion_api.projects import ProjectConflict

MAX_RETRIES = 3
STAGES = {
    "figure_analysis": "Figure inspection",
    "key_topics": "Key topics",
    "scenes": "Storyboard scenes",
    "lab": "Interactive lab",
    "page": "Research page",
    "evidence": "Evidence review",
    "checks": "Storyboard checks",
}
GATEWAY_STAGES = {
    "figure_analysis": "figure_analysis",
    "combined_plan": "scenes",
    "key_claims": "key_topics",
    "lab_spec": "lab",
    "page_spec": "page",
    "evidence_pack": "evidence",
}
# usage_limit: an answer discarded for its size, like max_tokens; a retry after the
# limits change sends fresh requests (2026-11-16, agent CLI storyboard).
RETRYABLE = {
    "invalid_output",
    "unavailable",
    "deadline",
    "max_tokens",
    "usage_limit",
    "processing_error",
    "validation_failed",
}
REASONS = {
    "invalid_output": (
        "Generated fields did not meet the required format after bounded correction attempts."
    ),
    "unavailable": "The model service was unavailable.",
    "deadline": "The model did not finish within the allowed time.",
    "max_tokens": "The generated response exceeded its output limit.",
    "budget_cap": "The model budget limit was reached. Review the budget before retrying.",
    "refusal": "The model declined this stage. Review the request before retrying.",
    "tool_use": "The response used an unsupported tool. No output was accepted.",
    "revision_changed": "Inputs changed during generation. Reload the project before retrying.",
    "usage_limit": "The provider exceeded its declared limits. Review the gateway audit.",
    "unknown_usage": "The provider outcome is uncertain. Review the gateway audit before retrying.",
    "evidence_review": "The evidence needs review before a storyboard can be created.",
    "no_route": "A host planning dispatcher must be configured before planning can continue.",
    "processing_error": "Processing could not finish. Successful stages have been preserved.",
    "validation_failed": (
        "The storyboard still fails scientific or layout checks. Review the checks before retrying."
    ),
}


def failure(stage: str, code: str, issues: list[dict[str, str]] | None = None) -> dict[str, Any]:
    stage = stage if stage in STAGES else "checks"
    code = code if code in REASONS else "validation_failed"
    return {
        "stage": stage,
        "code": code,
        "message": f"{STAGES[stage]} stopped. {REASONS[code]}",
        "retryable": code in RETRYABLE,
        "issues": (issues or [])[:12],
    }


class PlanningStageError(ProjectConflict):
    def __init__(self, stage: str, response: dict[str, Any]):
        self.failure = failure(
            stage,
            response.get("error_code") or "processing_error",
            response.get("validation_issues"),
        )
        super().__init__(self.failure["message"])


def planning_failure(conn: Any, project_id: UUID, handoff: dict[str, Any]) -> dict[str, Any] | None:
    if handoff.get("failure") is not None:
        stored = dict(handoff["failure"])
        # Whether a code can be retried follows the current rules, not the ones in
        # force when the failure was saved.
        stored["retryable"] = stored.get("code") in RETRYABLE
        return stored
    if handoff["status"] != "not_started":
        return None
    # Older paused projects have only a normalized gateway audit. Read it without
    # mutating or automatically requeuing the project.
    row = conn.execute(
        "SELECT stage,error_code,validation_issues FROM llm_requests WHERE project_id=%s "
        "AND status='failed' AND idempotency_key LIKE %s ORDER BY created_at DESC LIMIT 1",
        (project_id, f"intake-plan-{handoff['id']}%"),
    ).fetchone()
    if row:
        return failure(
            GATEWAY_STAGES.get(row["stage"], "checks"), row["error_code"], row["validation_issues"]
        )
    return failure("evidence", "no_route")

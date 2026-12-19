"""Owned synthetic self-check and private gateway audit; no arbitrary prompt endpoint."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header
from pydantic import Field

from menumotion_api.llm.attribution import attribute
from menumotion_api.llm.fixture import CheckOutput, FixtureProvider, Scenario
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import ClosedModel, GatewayConfig, Prompt, Route, Stage, StageConfig
from menumotion_api.llm.versions import prompt_drift, runtime_report
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectStoreDep
from menumotion_api.uploads import request_key

router = APIRouter(tags=["Local gateway self-check"])
PROMPT = Prompt(
    version="gateway-check-v1", system="Return the fixed synthetic gateway check result."
)


class CheckRequest(ClosedModel):
    scenario: Scenario = "success"
    stage: Stage = Stage.EVIDENCE
    nonce: str = Field(default="default", min_length=1, max_length=100)


@router.post("/v1/projects/{project_id}/llm-checks")
def check_gateway(
    project_id: UUID,
    body: CheckRequest,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    idempotency_key: Annotated[list[str] | None, Header()] = None,
) -> dict[str, Any]:
    config = GatewayConfig()
    if body.scenario == "fallback":
        config.routes[body.stage] = StageConfig(
            primary=Route(),
            fallbacks=(Route(model="fixture/fallback-v1"),),
            fallback_on=("refusal",),
        )
    gateway = Gateway(store, {"fixture": FixtureProvider(body.scenario)}, config)
    return gateway.run(
        project_id,
        profile.user_id,
        request_key(idempotency_key),
        body.stage,
        PROMPT,
        body.model_dump(mode="json"),
        CheckOutput,
    )


@router.get("/v1/projects/{project_id}/llm")
def read_gateway(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    gateway = Gateway(store, {})
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        calls = conn.execute(
            "SELECT id,request_id,stage,model,provider,effort,prompt_version,status,"
            "tokens_in,tokens_out,cache_read_input_tokens,cache_creation_input_tokens,stop_reason,"
            "reserved_microusd,cost_microusd,usage_confirmed,is_simulated,error_code "
            "FROM llm_calls WHERE project_id=%s ORDER BY created_at DESC,id DESC LIMIT 100",
            (project_id,),
        ).fetchall()
        requests = conn.execute(
            "SELECT id,stage,status,error_code,message,deadline,"
            "(status='running' AND deadline<=clock_timestamp()) AS recovery_needed "
            "FROM llm_requests WHERE project_id=%s ORDER BY created_at DESC,id DESC LIMIT 100",
            (project_id,),
        ).fetchall()
        observed = conn.execute(
            "SELECT EXISTS(SELECT 1 FROM llm_calls WHERE project_id=%s "
            "AND provider='ollama_loopback') AS local_inference",
            (project_id,),
        ).fetchone()
        local_inference = bool(observed and observed["local_inference"])
        return {
            "mode": "local_fixture_and_loopback" if local_inference else "local_fixture_only",
            "provider_calls_enabled": local_inference,
            "external_provider_calls_enabled": False,
            "local_inference_observed": local_inference,
            "budget": gateway.budget(conn, project_id),
            "calls": calls,
            "requests": requests,
            "cap_is_provisional": True,
        }


@router.get("/v1/projects/{project_id}/llm/usage")
def read_usage(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    """Lifetime project usage, including every retry and failed provider attempt.

    tokens_in already includes both cache categories (see Gateway.settle).
    Unknown usage remains explicitly incomplete, rather than an estimated zero.
    """
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        rows = conn.execute(
            "SELECT stage,prompt_version,provider,model,is_simulated,count(*) AS calls,"
            "count(*) FILTER (WHERE status NOT IN ('succeeded','reserved')) AS failed,"
            "count(*) FILTER (WHERE status='reserved') AS running,"
            "count(*) FILTER (WHERE NOT usage_confirmed AND status<>'reserved') AS unknown_usage,"
            "count(*) FILTER (WHERE attempt>1) AS retries,"
            "coalesce(sum(tokens_in),0)::bigint AS input_tokens,"
            "coalesce(sum(tokens_out),0)::bigint AS output_tokens,"
            "coalesce(sum(cache_read_input_tokens),0)::bigint AS cache_read_tokens,"
            "coalesce(sum(cache_creation_input_tokens),0)::bigint AS cache_write_tokens "
            "FROM llm_calls WHERE project_id=%s "
            "GROUP BY stage,prompt_version,provider,model,is_simulated "
            "ORDER BY sum(tokens_in+tokens_out) DESC,stage,prompt_version,provider,model",
            (project_id,),
        ).fetchall()
        # Loopback inference is real token use even though its budget is simulated.
        prompts: list[dict[str, Any]] = [
            dict(row)
            for row in rows
            if not row["is_simulated"] or row["provider"] == "ollama_loopback"
        ]
        simulated: list[dict[str, Any]] = [
            dict(row)
            for row in rows
            if row["is_simulated"] and row["provider"] != "ollama_loopback"
        ]
        metrics = (
            "calls",
            "failed",
            "running",
            "unknown_usage",
            "retries",
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
        )

        def total(items: list[dict[str, Any]]) -> dict[str, int]:
            result = {name: sum(int(row[name]) for row in items) for name in metrics}
            result["total_tokens"] = result["input_tokens"] + result["output_tokens"]
            return result

        stages: list[dict[str, Any]] = [
            {"stage": stage, **total([row for row in prompts if row["stage"] == stage])}
            for stage in sorted({row["stage"] for row in prompts})
        ]
        stages.sort(key=lambda row: int(row["total_tokens"]), reverse=True)
        requests = conn.execute(
            "SELECT count(*) FILTER (WHERE status='cached') AS cache_hits "
            "FROM llm_requests WHERE project_id=%s",
            (project_id,),
        ).fetchone()
        calls = conn.execute(
            "SELECT request_id,stage,prompt_version,provider,status,is_simulated,"
            "usage_confirmed,tokens_in,tokens_out,cache_read_input_tokens,created_at "
            "FROM llm_calls WHERE project_id=%s ORDER BY created_at,id",
            (project_id,),
        ).fetchall()
        return {
            "prompts": prompts,
            "stages": stages,
            "total": total(prompts),
            "simulated": total(simulated),
            "cache_hits": int(requests["cache_hits"]),
            "attribution": attribute(
                [dict(row) for row in calls], *current_scenes(conn, project_id)
            ),
            "prompt_drift": prompt_drift([dict(row) for row in calls]),
        }


@router.get("/v1/runtime/versions")
def read_runtime_versions(profile: CurrentLocalProfile) -> dict[str, Any]:
    """Loaded prompt, adapter and composition versions, for comparing runs and images."""
    return runtime_report()


def current_scenes(
    conn: Any, project_id: UUID
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Scenes of the current draft with their outcomes; none before a storyboard exists."""
    from menumotion_api.projects import ProjectNotFound
    from menumotion_api.revisions import draft, revision
    from menumotion_api.scene_outcome import scene_outcome

    try:
        storyboard = draft(conn, project_id, revision(conn, project_id))["document"].get(
            "storyboard"
        )
    except (ProjectNotFound, ProjectConflict):
        return [], {}, []
    if not storyboard:
        return [], {}, []
    detailed = storyboard.get("production_style") == "detailed"
    scenes = list(storyboard.get("scenes") or [])
    return (
        scenes,
        {str(scene.get("id")): scene_outcome(scene, detailed=detailed) for scene in scenes},
        list(storyboard.get("assets") or []),
    )


@router.post("/v1/projects/{project_id}/llm-recovery")
def recover_gateway(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    return {
        "recovered": Gateway(store, {}).recover_expired(project_id, profile.user_id),
        "is_simulated": True,
    }

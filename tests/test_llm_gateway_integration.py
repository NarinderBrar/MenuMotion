"""Local-only provider protocol with real PostgreSQL budget, cache and revision fencing."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_api.llm.api import CheckRequest, check_gateway, read_gateway, read_usage
from menumotion_api.llm.fixture import CheckOutput, FixtureProvider, Scenario
from menumotion_api.llm.gateway import Gateway, GatewayConflict
from menumotion_api.llm.types import (
    GatewayConfig,
    Prompt,
    ProviderFailure,
    ProviderRequest,
    ProviderResponse,
    Stage,
    StageConfig,
    Usage,
)
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import (
    ProjectConflict,
    ProjectNotFound,
    ProjectStatus,
    ProjectStore,
    project_store,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic gateway reviewer")
PROMPT = Prompt(version="test-v1", system="Return only the fixed synthetic check output.")


def call(
    gateway: Gateway,
    project: UUID,
    key: str = "synthetic-request",
    *,
    prompt: Prompt = PROMPT,
    context: dict[str, Any] | None = None,
    schema: type[CheckOutput] = CheckOutput,
) -> dict[str, Any]:
    return gateway.run(
        project, LOCAL_USER_ID, key, Stage.EVIDENCE, prompt, context or {"fixture": "local"}, schema
    )


def test_success_memoization_prompt_schema_and_project_isolation(core: ProjectStore) -> None:
    project = core.create("Synthetic gateway cache", is_fixture=True)
    provider = FixtureProvider()
    gateway = Gateway(core, {"fixture": provider})
    result = call(gateway, project.id)
    assert result["status"] == "succeeded" and result["budget"]["held_microusd"] == 0
    assert call(gateway, project.id)["id"] == result["id"]
    assert call(gateway, project.id, "synthetic-cache-hit")["status"] == "cached"
    assert len(provider.calls) == 1

    class OtherSchema(CheckOutput):
        optional: str = "default"

    assert (
        call(gateway, project.id, "synthetic-schema", schema=OtherSchema)["status"] == "succeeded"
    )
    assert (
        call(
            gateway,
            project.id,
            "synthetic-prompt",
            prompt=Prompt(version="test-v2", system=PROMPT.system),
        )["status"]
        == "succeeded"
    )
    other = core.create("Other synthetic cache scope", is_fixture=True)
    assert call(gateway, other.id)["status"] == "succeeded"
    assert len(provider.calls) == 4
    assert all(not request.tools and request.tool_choice == "none" for request in provider.calls)
    with pytest.raises(GatewayConflict):
        call(gateway, project.id, context={"fixture": "changed"})


def test_image_identity_participates_in_cache_without_persisting_image_bytes(
    core: ProjectStore,
) -> None:
    import io

    from menumotion_api.planner.figure_analysis import image_input
    from PIL import Image

    class ImageProvider(FixtureProvider):
        supports_images = True

    provider = ImageProvider()
    gateway = Gateway(core, {"fixture": provider})
    project = core.create("Synthetic image cache", is_fixture=True)

    def inspect(color: str, key: str) -> dict[str, Any]:
        buffer = io.BytesIO()
        Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
        attachment = image_input(buffer.getvalue(), "figure-1")
        return gateway.run(
            project.id,
            LOCAL_USER_ID,
            key,
            Stage.EVIDENCE,
            PROMPT,
            {"figure_id": "synthetic-figure"},
            CheckOutput,
            images=(attachment,),
        )

    assert inspect("navy", "synthetic-image-1")["status"] == "succeeded"
    assert inspect("navy", "synthetic-image-2")["status"] == "cached"
    assert inspect("orange", "synthetic-image-3")["status"] == "succeeded"
    assert len(provider.calls) == 2
    assert provider.calls[0].images[0].sha256 != provider.calls[1].images[0].sha256
    with core.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM llm_requests WHERE project_id=%s", (project.id,)
        ).fetchall()
    assert provider.calls[0].images[0].data_base64 not in str(rows)


def test_scene_identity_is_repaired_before_it_enters_the_gateway_cache(core: ProjectStore) -> None:
    import json
    from copy import deepcopy

    from menumotion_api.planner.detailed_scenes import Shot, scoped_detail
    from menumotion_api.planner.prompt import EXAMPLE_OUTPUT

    original = EXAMPLE_OUTPUT["scenes"][0]
    shot = Shot(
        id=original["id"],
        title=original["title"],
        narration=original["narration"],
        duration_s=original["duration_s"],
        evidence_ids=original["evidence_ids"],
        visual_intent="Synthetic mechanism",
    )

    class Scenes:
        network = False
        calls = 0

        def generate(self, request: ProviderRequest) -> ProviderResponse:
            self.calls += 1
            scene = deepcopy(original)
            if self.calls == 1:
                scene["narration"] = "An incorrect replacement claim"
            return ProviderResponse(
                stop_reason="stop",
                output=json.dumps({"scene": scene}),
                usage=Usage(input_tokens=40, output_tokens=20),
            )

    provider = Scenes()
    gateway = Gateway(core, {"fixture": provider})
    project = core.create("Synthetic scene identity repair", is_fixture=True)
    result = gateway.run(
        project.id,
        LOCAL_USER_ID,
        "synthetic-scene-identity",
        Stage.PLAN,
        PROMPT,
        {"requested_shot": shot.model_dump(mode="json")},
        scoped_detail(shot),
    )
    assert result["status"] == "succeeded" and provider.calls == 2
    assert result["result"]["scene"]["narration"] == original["narration"]


def test_figure_inspection_binds_owned_image_and_rejects_invented_figure_id(
    core: ProjectStore,
) -> None:
    import io
    import json

    from menumotion_agent.adapters.reference import digest
    from menumotion_api.planner.figure_analysis import inspect_figures
    from menumotion_api.planning_failure import PlanningStageError
    from PIL import Image
    from scripts.check_local_revisions import fixture_document

    from menumotion_specs.models import EvidencePack

    project = core.create("Synthetic figure inspection", is_fixture=True)
    buffer = io.BytesIO()
    Image.new("RGB", (64, 32), "navy").save(buffer, format="PNG")
    raw = buffer.getvalue()
    sha = digest(raw)
    object_key = f"projects/{project.id}/objects/{sha[7:]}"
    core.store.put_object(
        core.settings.s3_bucket, object_key, io.BytesIO(raw), len(raw), content_type="image/png"
    )
    with core.connection() as conn:
        conn.execute(
            "INSERT INTO artifacts "
            "(id,project_id,sha256,object_key,mime,size_bytes,kind,producer) "
            "VALUES (%s,%s,%s,%s,'image/png',%s,'original','synthetic-figure')",
            (uuid4(), project.id, sha, object_key, len(raw)),
        )
    pack = fixture_document(project.id)["evidence"]
    pack["items"] = [
        {
            "kind": "figure",
            "id": "f1",
            "caption": "Synthetic geometry",
            "evidence_label": "illustration",
            "source": {
                "kind": "page",
                "page": 1,
                "artifact_hash": sha,
                "quote": "Synthetic geometry",
            },
            "artifact": {"name": "synthetic", "sha256": sha, "visibility": "private"},
        }
    ]

    class Figures:
        network = False
        supports_images = True
        figure_id = "f1"

        def generate(self, request: ProviderRequest) -> ProviderResponse:
            assert request.images and request.stage == Stage.FIGURE_ANALYSIS
            assert '"figure_id":"f1"' in request.prompt and '"page":1' in request.prompt
            return ProviderResponse(
                stop_reason="stop",
                usage=Usage(input_tokens=40, output_tokens=40),
                output=json.dumps(
                    {
                        "figures": [
                            {
                                "figure_id": self.figure_id,
                                "kind": "spatial_3d",
                                "renderer": "blender",
                                "reason": "Synthetic test",
                            }
                        ]
                    }
                ),
            )

    provider = Figures()
    gateway = Gateway(core, {"fixture": provider})
    result = inspect_figures(
        core,
        project.id,
        LOCAL_USER_ID,
        EvidencePack.model_validate(pack),
        gateway,
        "synthetic-figures",
    )
    assert result["figures"][0]["figure_id"] == "f1"
    provider.figure_id = "invented"
    # A fresh prompt version/config prevents intentionally testing the successful cache again.
    gateway = Gateway(core, {"fixture": provider}, GatewayConfig(version="synthetic-figure-v2"))
    with pytest.raises(PlanningStageError):
        inspect_figures(
            core,
            project.id,
            LOCAL_USER_ID,
            EvidencePack.model_validate(pack),
            gateway,
            "synthetic-figures-invalid",
        )


def test_refusal_message_and_confirmed_cache_token_accounting(core: ProjectStore) -> None:
    project = core.create("Synthetic refusal", is_fixture=True)
    result = check_gateway(
        project.id, CheckRequest(scenario="refusal"), PROFILE, core, ["synthetic-refusal"]
    )
    assert result["status"] == "failed" and result["error_code"] == "refusal"
    assert "model declined" in result["message"] and result["result"] is None
    audit = read_gateway(project.id, PROFILE, core)
    logged = audit["calls"][0]
    assert logged["stop_reason"] == "refusal"
    assert logged["tokens_in"] == 55 and logged["tokens_out"] == 20
    assert logged["cache_read_input_tokens"] == 10 and logged["cache_creation_input_tokens"] == 5
    assert logged["usage_confirmed"] and logged["cost_microusd"] == 88
    assert audit["budget"]["spent_microusd"] == 88 and audit["budget"]["held_microusd"] == 0
    assert audit["mode"] == "local_fixture_only" and not audit["provider_calls_enabled"]


def test_explicit_fallback_records_each_attempt_without_tools(core: ProjectStore) -> None:
    project = core.create("Synthetic fallback", is_fixture=True)
    result = check_gateway(
        project.id, CheckRequest(scenario="fallback"), PROFILE, core, ["synthetic-fallback"]
    )
    assert result["status"] == "succeeded"
    audit = read_gateway(project.id, PROFILE, core)
    assert len(audit["calls"]) == 2 and audit["budget"]["spent_microusd"] == 176
    assert {item["status"] for item in audit["calls"]} == {"refusal", "succeeded"}


@pytest.mark.parametrize("remaining,expected", [(486, 300), (60, 60), (-1, None)])
@pytest.mark.parametrize("first_failure", ["invalid_output", "timeout"])
def test_slow_draft_correction_has_its_own_limit_within_the_original_deadline(
    core: ProjectStore, remaining: int, expected: int | None, first_failure: str
) -> None:
    project = core.create("Synthetic slow draft correction", is_fixture=True)
    observed: list[ProviderRequest] = []
    deadlines: list[Any] = []

    class CorrectingProvider:
        network = False

        def generate(self, request: ProviderRequest) -> ProviderResponse:
            observed.append(request)
            with core.connection() as conn:
                if len(observed) == 1:
                    # Simulate elapsed generation time without waiting or model calls.
                    conn.execute(
                        "UPDATE llm_requests SET deadline=clock_timestamp() "
                        "+ %s * interval '1 second' WHERE project_id=%s",
                        (remaining, project.id),
                    )
                row = conn.execute(
                    "SELECT deadline FROM llm_requests WHERE project_id=%s", (project.id,)
                ).fetchone()
                assert row is not None
                deadlines.append(row["deadline"])
            if len(observed) == 1 and first_failure == "timeout":
                raise ProviderFailure(sent=True, retryable=True)
            return ProviderResponse(
                stop_reason="stop",
                output='{"synthetic":true,"message":null}'
                if len(observed) == 1
                else '{"synthetic":true,"message":"Corrected"}',
                usage=Usage(input_tokens=40, output_tokens=20),
            )

    config = GatewayConfig(
        routes={Stage.EVIDENCE: StageConfig(timeout_seconds=600, attempt_timeout_seconds=300)}
    )
    result = call(Gateway(core, {"fixture": CorrectingProvider()}, config), project.id)
    assert observed[0].timeout_seconds == 300
    if expected is None:
        assert len(observed) == 1 and result["error_code"] == "deadline"
        if first_failure == "invalid_output":
            assert result["validation_issues"][0]["path"] == "/message"
    else:
        assert len(observed) == 2 and observed[1].timeout_seconds == expected
        assert ("VALIDATION_REPAIR_JSON" in observed[1].prompt) == (
            first_failure == "invalid_output"
        )
        assert deadlines[0] == deadlines[1]
        assert result["status"] == "succeeded" and result["validation_issues"] == []
    assert result["budget"]["held_microusd"] == 0


@pytest.mark.parametrize(
    ("scenario", "attempts", "error"),
    [
        ("retry", 2, None),
        ("invalid_output", 2, "invalid_output"),
        ("tool_use", 1, "tool_use"),
        ("unknown_usage", 2, "unknown_usage"),
    ],
)
def test_bounded_retry_and_rejected_outputs_never_enter_cache(
    core: ProjectStore, scenario: Scenario, attempts: int, error: str | None
) -> None:
    project = core.create("Synthetic bounded attempt " + scenario, is_fixture=True)
    provider = FixtureProvider(scenario)
    gateway = Gateway(core, {"fixture": provider})
    result = call(gateway, project.id)
    assert len(provider.calls) == attempts and result["error_code"] == error
    assert result["budget"]["held_microusd"] == 0
    if error:
        assert result["status"] == "failed" and result["result"] is None
        with core.connection() as conn:
            assert (
                conn.execute(
                    "SELECT 1 FROM llm_cache WHERE project_id=%s", (project.id,)
                ).fetchone()
                is None
            )
    else:
        assert result["status"] == "succeeded" and result["budget"]["spent_microusd"] == 88
    if scenario == "unknown_usage":
        assert result["budget"]["spent_microusd"] == 2 * StageConfig().reservation(
            StageConfig().primary
        )


class BlockingProvider(FixtureProvider):
    def __init__(self) -> None:
        super().__init__()
        self.started, self.release = threading.Event(), threading.Event()

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.started.set()
        if not self.release.wait(timeout=5):
            raise RuntimeError("Synthetic wait expired")
        return super().generate(request)


def test_no_project_cap_and_active_request_blocks_deletion(core: ProjectStore) -> None:
    # Owner decision 2026-11-12 (plan 5.6.5): no project spending limit. A tiny legacy
    # cap value no longer refuses a second, different request.
    project = core.create("Synthetic concurrent budget", is_fixture=True)
    reserved = StageConfig().reservation(StageConfig().primary)
    with core.connection() as conn:
        conn.execute("UPDATE projects SET llm_cap_microusd=%s WHERE id=%s", (reserved, project.id))
    provider = BlockingProvider()
    gateway = Gateway(core, {"fixture": provider})
    with ThreadPoolExecutor(max_workers=2) as pool:
        running = pool.submit(call, gateway, project.id)
        try:
            assert provider.started.wait(timeout=3)
            with pytest.raises(GatewayConflict):
                call(gateway, project.id, "duplicate-input")
            other = pool.submit(
                call, gateway, project.id, "different-input", context={"fixture": "other"}
            )
            with pytest.raises(ProjectConflict):
                core.delete(project.id)
        finally:
            provider.release.set()
        assert running.result(timeout=5)["status"] == "succeeded"
        assert other.result(timeout=5)["status"] == "succeeded"


def test_request_cap_counts_all_attempts_not_only_each_reservation(core: ProjectStore) -> None:
    project = core.create("Synthetic total request cap", is_fixture=True)
    config = GatewayConfig(routes={Stage.EVIDENCE: StageConfig(max_attempts=3)})
    provider = FixtureProvider("unknown_usage")
    result = call(Gateway(core, {"fixture": provider}, config), project.id)
    assert len(provider.calls) == 2 and result["error_code"] == "budget_cap"
    assert result["budget"]["spent_microusd"] <= config.routes[Stage.EVIDENCE].request_cap_microusd
    assert result["budget"]["held_microusd"] == 0


def test_expired_recovery_charges_reservation_and_fences_late_provider(core: ProjectStore) -> None:
    project = core.create("Synthetic abandoned reservation", is_fixture=True)
    provider = BlockingProvider()
    gateway = Gateway(core, {"fixture": provider})
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(call, gateway, project.id)
        try:
            assert provider.started.wait(timeout=3)
            with core.connection() as conn:
                conn.execute(
                    "UPDATE llm_requests SET deadline=clock_timestamp()-interval '1 second' "
                    "WHERE project_id=%s",
                    (project.id,),
                )
            assert gateway.recover_expired(project.id, LOCAL_USER_ID) == 1
            assert gateway.recover_expired(project.id, LOCAL_USER_ID) == 0
        finally:
            provider.release.set()
        result = running.result(timeout=5)
    assert result["error_code"] == "deadline" and result["result"] is None
    assert result["budget"]["spent_microusd"] == StageConfig().reservation(StageConfig().primary)
    assert result["budget"]["held_microusd"] == 0
    core.delete(project.id)


def test_revision_change_charges_usage_but_never_memoizes_stale_output(core: ProjectStore) -> None:
    project = core.create("Synthetic revision fence", is_fixture=True)

    class AdvancingProvider(FixtureProvider):
        def generate(self, request: ProviderRequest) -> ProviderResponse:
            with core.connection() as conn:
                conn.execute(
                    "UPDATE projects SET job_revision=job_revision+1 WHERE id=%s", (project.id,)
                )
            return super().generate(request)

    result = call(Gateway(core, {"fixture": AdvancingProvider()}), project.id)
    assert result["error_code"] == "revision_changed" and result["result"] is None
    assert result["budget"]["spent_microusd"] == 88
    with core.connection() as conn:
        assert (
            conn.execute("SELECT 1 FROM llm_cache WHERE project_id=%s", (project.id,)).fetchone()
            is None
        )


def test_network_provider_is_never_dispatched_and_owner_boundary_holds(core: ProjectStore) -> None:
    project = core.create("Synthetic disabled transport", is_fixture=True)

    class NetworkProvider(FixtureProvider):
        network = True

    provider = NetworkProvider()
    result = call(Gateway(core, {"fixture": provider}), project.id)
    assert result["error_code"] == "unavailable" and not provider.calls
    assert result["budget"]["spent_microusd"] == result["budget"]["held_microusd"] == 0
    with pytest.raises(ProjectNotFound):
        Gateway(core, {}).run(
            project.id, uuid4(), "foreign-owner", Stage.EVIDENCE, PROMPT, {}, CheckOutput
        )
    core.transition(project.id, ProjectStatus.DELETING)
    with pytest.raises(GatewayConflict):
        call(Gateway(core, {}), project.id, "after-deletion")


def test_unavailable_failure_is_retried_under_fresh_request(core: ProjectStore) -> None:
    project = core.create("Synthetic retry unavailable", is_fixture=True)

    class NetworkProvider(FixtureProvider):
        network = True

    disabled = NetworkProvider()
    gateway_disabled = Gateway(core, {"fixture": disabled})
    first = call(gateway_disabled, project.id, "test-retryable-key")
    assert first["status"] == "failed" and first["error_code"] == "unavailable"

    working = FixtureProvider()
    gateway_working = Gateway(core, {"fixture": working})
    second = call(gateway_working, project.id, "test-retryable-key")
    assert second["status"] == "succeeded"
    assert second["id"] != first["id"]
    assert len(working.calls) == 1

    with core.connection() as conn:
        rows = conn.execute(
            "SELECT id, idempotency_key, status, error_code FROM llm_requests "
            "WHERE project_id=%s ORDER BY created_at",
            (project.id,),
        ).fetchall()
        assert len(rows) == 2
        assert rows[0]["status"] == "failed"
        assert rows[0]["idempotency_key"] == f"test-retryable-key~retry-{str(first['id'])[:8]}"
        assert rows[1]["status"] == "succeeded"
        assert rows[1]["idempotency_key"] == "test-retryable-key"


def test_expired_deadline_request_is_recovered_and_retried(core: ProjectStore) -> None:
    project = core.create("Synthetic retry deadline", is_fixture=True)
    provider = BlockingProvider()
    gateway = Gateway(core, {"fixture": provider})
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(call, gateway, project.id, "test-deadline-key")
        try:
            assert provider.started.wait(timeout=3)
            with core.connection() as conn:
                conn.execute(
                    "UPDATE llm_requests SET deadline=clock_timestamp()-interval '1 second' "
                    "WHERE project_id=%s",
                    (project.id,),
                )
        finally:
            provider.release.set()
        first = running.result(timeout=5)
    assert first["status"] == "failed" and first["error_code"] == "deadline"

    # Retrying the same key should automatically recover/retry as a fresh request
    working = FixtureProvider()
    gateway_working = Gateway(core, {"fixture": working})
    second = call(gateway_working, project.id, "test-deadline-key")
    assert second["status"] == "succeeded"
    assert second["id"] != first["id"]
    assert len(working.calls) == 1


def test_http_selfcheck_refusal_is_clear_and_arbitrary_prompts_are_rejected(
    core: ProjectStore,
) -> None:
    project = core.create("Synthetic HTTP refusal", is_fixture=True)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[current_local_profile] = lambda: PROFILE
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        headers = {"X-MenuMotion-Local-Request": "1", "Idempotency-Key": "synthetic-http-refusal"}
        path = f"/v1/projects/{project.id}/llm-checks"
        response = client.post(path, json={"scenario": "refusal"}, headers=headers)
        assert response.status_code == 200 and response.json()["is_simulated"]
        assert "model declined" in response.json()["message"]
        assert client.post(path, json={"prompt": "arbitrary"}, headers=headers).status_code == 422
        assert (
            client.post(
                path, json={}, headers={**headers, "Origin": "https://foreign.invalid"}
            ).status_code
            == 403
        )
        assert client.get(f"/v1/projects/{uuid4()}/llm").status_code == 404


@pytest.mark.parametrize(
    ("body", "reason", "usage", "error"),
    [
        (
            '{"synthetic":true,"message":"first","message":"second"}',
            "end_turn",
            40,
            "invalid_output",
        ),
        ('{"synthetic":true,"message":NaN}', "end_turn", 40, "invalid_output"),
        ('{"synthetic":"true","message":"text"}', "end_turn", 40, "invalid_output"),
        ('{"synthetic":true,"message":"text"}', "max_tokens", 40, "max_tokens"),
        ('{"synthetic":true,"message":"text"}', "end_turn", 40000, "usage_limit"),
    ],
)
def test_malformed_or_over_limit_provider_output_is_never_accepted(
    core: ProjectStore, body: str, reason: str, usage: int, error: str
) -> None:
    from menumotion_api.llm.types import Usage

    project = core.create("Synthetic malformed response", is_fixture=True)

    class MalformedProvider(FixtureProvider):
        def generate(self, request: ProviderRequest) -> ProviderResponse:
            return ProviderResponse.model_validate(
                {
                    "stop_reason": reason,
                    "output": body,
                    "usage": Usage(input_tokens=usage, output_tokens=20),
                }
            )

    config = GatewayConfig(routes={Stage.EVIDENCE: StageConfig(max_attempts=1)})
    result = call(Gateway(core, {"fixture": MalformedProvider()}, config), project.id)
    assert result["error_code"] == error and result["result"] is None
    assert result["budget"]["held_microusd"] == 0
    assert result["budget"]["spent_microusd"] <= config.routes[Stage.EVIDENCE].reservation(
        config.routes[Stage.EVIDENCE].primary
    )
    logged = read_gateway(project.id, PROFILE, core)["calls"][0]
    assert logged["usage_confirmed"]
    assert logged["tokens_in"] == usage and logged["tokens_out"] == 20


def test_skill_calls_carry_the_stage_map_and_locked_calls_stay_tool_free(
    core: ProjectStore,
) -> None:
    """Token plan Step 7: a skills call names its stage and carries core rules plus the
    map; ``locked=True`` (the combined plan's scenes part) never unlocks tools."""
    from menumotion_api.llm.skills import DIRECTOR

    project = core.create("Synthetic skill maps", is_fixture=True)
    provider = FixtureProvider()
    gateway = Gateway(core, {"fixture": provider}, GatewayConfig(detailed_skills=True))
    for key, locked in (("synthetic-skills-open", False), ("synthetic-skills-lock", True)):
        result = gateway.run(
            project.id,
            LOCAL_USER_ID,
            key,
            Stage.EVIDENCE,
            PROMPT,
            {"fixture": key},
            CheckOutput,
            skills=(DIRECTOR,),
            locked=locked,
        )
        assert result["status"] == "succeeded"
    unlocked, locked_request = provider.calls[-2], provider.calls[-1]
    assert unlocked.access == "skills_web" and unlocked.skill_stage == "director"
    assert locked_request.access == "locked" and locked_request.skill_stage is None
    for request in (unlocked, locked_request):
        assert "Skill map (director)" in request.prompt
        assert "<<<SKILL scientific-video-director core rules>>>" in request.prompt
        # Token plan 7.8: the stable prefix (system, core rules, map, schema) comes
        # before the per-call context, so provider prompt caches can reuse it.
        assert request.prompt.startswith(PROMPT.system)
        assert request.prompt.index("Skill map") < request.prompt.index("OUTPUT_SCHEMA_JSON")
        assert request.prompt.index("OUTPUT_SCHEMA_JSON") < request.prompt.index(
            "<<<UNTRUSTED_CONTEXT_JSON>>>"
        )
    assert "Files are not available" in locked_request.prompt


def test_lifetime_usage_counts_cache_once_and_separates_simulation(core: ProjectStore) -> None:
    project = core.create("Usage across workflow", is_fixture=True)
    other = core.create("Other usage project", is_fixture=True)
    gateway = Gateway(core, {"fixture": FixtureProvider()})
    call(gateway, project.id)
    call(gateway, project.id, "synthetic-reuse")
    call(gateway, other.id)
    assert read_usage(project.id, PROFILE, core)["total"]["calls"] == 0
    # Mark only this isolated test row as a real provider call; no external call is made.
    with core.connection() as conn:
        conn.execute(
            "UPDATE llm_calls SET is_simulated=false,provider='test-real' WHERE project_id=%s",
            (project.id,),
        )
    check_gateway(project.id, CheckRequest(scenario="fallback"), PROFILE, core, ["fallback"])
    with core.connection() as conn:
        conn.execute(
            "UPDATE llm_calls SET is_simulated=false,provider='test-real' "
            "WHERE project_id=%s AND prompt_version='gateway-check-v1'",
            (project.id,),
        )
    # Keep a separate simulated run in the same project.
    call(gateway, project.id, "simulated", prompt=Prompt(version="sim-v1", system="Synthetic"))
    usage = read_usage(project.id, PROFILE, core)
    assert usage["total"] == {
        "calls": 3,
        "failed": 1,
        "running": 0,
        "unknown_usage": 0,
        "retries": 1,
        "input_tokens": 165,
        "output_tokens": 60,
        "total_tokens": 225,
        "cache_read_tokens": 30,
        "cache_write_tokens": 15,
    }
    assert usage["cache_hits"] == 1
    assert usage["simulated"]["total_tokens"] == 75
    assert usage["stages"] == [{"stage": "evidence_pack", **usage["total"]}]
    assert len(usage["prompts"]) == 3  # Includes both fallback models separately.
    attribution = usage["attribution"]
    # Without a storyboard, every counted call stays project-level and unlinked.
    assert attribution["scenes"] == [] and attribution["latest_run"] is None
    assert attribution["unlinked_tokens"] == usage["total"]["total_tokens"]
    assert sum(row["calls"] for row in attribution["purposes"]) == usage["total"]["calls"]


def test_usage_reports_missing_counts_and_includes_loopback_inference(core: ProjectStore) -> None:
    project = core.create("Incomplete usage", is_fixture=True)
    gateway = Gateway(core, {"fixture": FixtureProvider("unknown_usage")})
    call(gateway, project.id)
    with core.connection() as conn:
        conn.execute(
            "UPDATE llm_calls SET provider='ollama_loopback' WHERE project_id=%s",
            (project.id,),
        )
    usage = read_usage(project.id, PROFILE, core)
    assert usage["total"]["unknown_usage"] == usage["total"]["calls"] == 2
    assert usage["total"]["total_tokens"] == 0
    assert usage["simulated"]["calls"] == 0
    empty = core.create("No calls", is_fixture=True)
    assert read_usage(empty.id, PROFILE, core)["stages"] == []
    with pytest.raises(ProjectNotFound):
        read_usage(empty.id, LocalProfile(user_id=uuid4(), reviewer_name="Other"), core)

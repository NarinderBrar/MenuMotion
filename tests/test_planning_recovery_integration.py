"""Recovery uses isolated synthetic projects and never calls an external provider."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from menumotion_api.intake import (
    IntakeStart,
    PlanningRetry,
    read_intake,
    retry_planning,
    start_intake,
)
from menumotion_api.intake_dispatch import dispatch_project
from menumotion_api.llm.fixture import CheckOutput
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import GatewayConfig, ProviderResponse, Usage
from menumotion_api.planning_failure import PlanningStageError
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore
from menumotion_pipeline.queue import Queue
from test_intake_integration import PROFILE, ready_preview, seed, start_round
from test_llm_gateway_integration import call

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)


class CorrectingProvider:
    network = False

    def __init__(self, fixed: bool = True):
        self.prompts: list[str] = []
        self.fixed = fixed

    def generate(self, request: Any) -> ProviderResponse:
        self.prompts.append(request.prompt)
        value = {
            "synthetic": True,
            "message": "Corrected" if self.fixed and len(self.prompts) > 1 else None,
        }
        return ProviderResponse(
            stop_reason="stop",
            output=json.dumps(value),
            usage=Usage(input_tokens=40, output_tokens=20),
        )


def test_gateway_repairs_only_within_attempt_limits_and_keeps_invalid_output_out_of_cache(
    core: ProjectStore,
) -> None:
    for fixed in (True, False):
        project = core.create("Synthetic bounded schema repair", is_fixture=True)
        provider = CorrectingProvider(fixed)
        gateway = Gateway(core, {"fixture": provider})
        result = call(gateway, project.id)
        assert len(provider.prompts) == 2
        assert "VALIDATION_REPAIR_JSON" not in provider.prompts[0]
        assert "/message" in provider.prompts[1] and "VALIDATION_REPAIR_JSON" in provider.prompts[1]
        assert result["status"] == ("succeeded" if fixed else "failed")
        assert result["budget"]["held_microusd"] == 0
        if fixed:
            assert CheckOutput.model_validate(result["result"]).message == "Corrected"
            assert call(gateway, project.id)["id"] == result["id"]
        else:
            assert result["validation_issues"][0]["path"] == "/message"
            assert result["result"] is None
            with core.connection() as conn:
                assert not conn.execute(
                    "SELECT 1 FROM llm_cache WHERE project_id=%s", (project.id,)
                ).fetchone()
        assert len(provider.prompts) == 2


def prepared(core: ProjectStore) -> UUID:
    project, upload, _, _ = seed(core)
    start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    start_round(project, core)
    return project


@pytest.mark.parametrize("failed_stage", ["scenes", "checks"])
def test_retry_is_explicit_atomic_bounded_and_reuses_evidence(
    core: ProjectStore, failed_stage: str
) -> None:
    project = prepared(core)
    evidence_calls = []
    keys = []

    def evidence(*args: Any) -> dict[str, Any]:
        evidence_calls.append(True)
        return ready_preview(*args)

    def planner(*args: Any) -> dict[str, Any]:
        keys.append(args[-1])
        if failed_stage == "checks":
            raise ProjectConflict("Synthetic storyboard validation failure")
        raise PlanningStageError(
            "scenes",
            {
                "error_code": "invalid_output",
                "validation_issues": [
                    {
                        "path": "/scenes/0/sketch/objects/0/figure/figure_id",
                        "code": "missing",
                        "hint": "Provide a source figure ID.",
                    }
                ],
            },
        )

    dispatch_project(core, project, LOCAL_USER_ID, evidence=evidence, planner=planner)
    current = read_intake(project, PROFILE, core)
    planning = current["planning_request"]
    assert planning["failure"]["stage"] == failed_stage and planning["can_retry"]
    if failed_stage == "checks":
        assert planning["failure"]["code"] == "validation_failed"
    assert len(evidence_calls) == 1
    request = PlanningRetry(planning_request_id=planning["id"], retry_count=0)
    foreign = LocalProfile(user_id=uuid4(), reviewer_name="Other user")
    with pytest.raises(ProjectNotFound):
        retry_planning(project, request, foreign, core)

    def retry_once() -> str:
        try:
            retry_planning(project, request, PROFILE, core)
            return "queued"
        except ProjectConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(lambda _: retry_once(), range(2))) == ["conflict", "queued"]
    with pytest.raises(ProjectConflict):
        retry_planning(
            project, PlanningRetry(planning_request_id=planning["id"], retry_count=1), PROFILE, core
        )
    for count in range(1, 4):
        dispatch_project(core, project, LOCAL_USER_ID, evidence=evidence, planner=planner)
        updated = read_intake(project, PROFILE, core)
        assert (
            updated["revision"] == current["revision"]
            and updated["snapshot_id"] == current["snapshot_id"]
        )
        assert len(evidence_calls) == 1
        assert keys[-1].endswith(f"-retry-{count}")
        if count < 3:
            retry_planning(
                project,
                PlanningRetry(planning_request_id=planning["id"], retry_count=count),
                PROFILE,
                core,
            )
    assert not updated["planning_request"]["can_retry"]
    with pytest.raises(ProjectConflict):
        retry_planning(
            project, PlanningRetry(planning_request_id=planning["id"], retry_count=3), PROFILE, core
        )


def test_completed_key_topics_are_cached_when_only_scenes_fail(core: ProjectStore) -> None:
    from copy import deepcopy

    from menumotion_api.llm.types import Stage
    from menumotion_api.planner.catalog import stub_catalog
    from menumotion_api.planner.prompt import EXAMPLE_OUTPUT
    from menumotion_api.planner.service import combined_proposal

    class StagedProvider:
        network = False
        fixed = False

        def __init__(self) -> None:
            self.stages: list[Stage] = []

        def generate(self, request: Any) -> ProviderResponse:
            self.stages.append(request.stage)
            if request.stage == Stage.KEY_CLAIMS:
                value: dict[str, Any] = {
                    "topics": [
                        {
                            "id": "t1",
                            "title": "Synthetic",
                            "kind": "result",
                            "claim_ids": ["ex-c1"],
                            "dataset_ids": [],
                        }
                    ]
                }
            else:
                value = {"scenes": deepcopy(EXAMPLE_OUTPUT["scenes"])}
                if not self.fixed:
                    value["scenes"][0]["sketch"]["objects"][0].update(
                        shape="figure", figure_id=None
                    )
            return ProviderResponse(
                stop_reason="stop",
                output=json.dumps(value),
                usage=Usage(input_tokens=40, output_tokens=20),
            )

    project = core.create("Synthetic cached partial plan", is_fixture=True)
    provider = StagedProvider()
    config = GatewayConfig()
    # The expanded scene contract needs the same bounded prompt capacity as the host.
    config = config.model_copy(
        update={
            "routes": {
                stage: route.model_copy(update={"max_input_tokens": 65536})
                for stage, route in config.routes.items()
            }
        }
    )
    gateway = Gateway(core, {"fixture": provider}, config)
    context = {
        "outputs": {"video": True, "lab": False, "page": False},
        "evidence": {"claims": [{"id": "ex-c1"}]},
    }

    def plan(key: str) -> tuple[Any, ...]:
        return combined_proposal(
            gateway, project.id, LOCAL_USER_ID, key, stub_catalog(), context, 4096
        )

    with pytest.raises(PlanningStageError):
        plan("synthetic-initial-plan")
    provider.fixed = True
    proposal, _, _ = plan("synthetic-retried-plan")
    assert len(proposal.scenes) == 3
    assert provider.stages.count(Stage.KEY_CLAIMS) == 1
    assert provider.stages.count(Stage.PLAN) == 3


def test_legacy_paused_failure_is_explained_without_automatically_requeuing(
    core: ProjectStore,
) -> None:
    from menumotion_api.llm.types import Prompt, Stage

    project = prepared(core)
    original = read_intake(project, PROFILE, core)["planning_request"]
    gateway = Gateway(core, {"fixture": CorrectingProvider(False)})
    gateway.run(
        project,
        LOCAL_USER_ID,
        f"intake-plan-{original['id']}-scenes",
        Stage.PLAN,
        Prompt(version="synthetic-legacy-v1", system="Return synthetic JSON"),
        {},
        CheckOutput,
    )
    with core.connection() as conn:
        conn.execute(
            "UPDATE planning_requests SET status='not_started',message='Legacy failure' "
            "WHERE project_id=%s",
            (project,),
        )
    read = read_intake(project, PROFILE, core)["planning_request"]
    assert read["status"] == "not_started" and read["retry_count"] == 0
    assert read["failure"]["stage"] == "scenes" and read["can_retry"]
    assert read["failure"]["issues"][0]["path"] == "/message"
    with core.connection() as conn:
        conn.execute("UPDATE projects SET job_revision=job_revision+1 WHERE id=%s", (project,))
    with pytest.raises(ProjectConflict):
        retry_planning(
            project, PlanningRetry(planning_request_id=read["id"], retry_count=0), PROFILE, core
        )

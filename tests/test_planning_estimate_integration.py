"""Progress timing queries use isolated test data and a fake network provider."""

import os
from datetime import UTC, datetime

import pytest
from menumotion_api.llm.fixture import FixtureProvider
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import GatewayConfig
from menumotion_api.planning_estimate import planning_estimate
from menumotion_api.projects import ProjectStore
from test_llm_gateway_integration import call

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)


def test_successful_same_model_timings_are_used_and_fixture_timings_are_ignored(
    core: ProjectStore,
) -> None:
    class FakeExternalProvider(FixtureProvider):
        network = True

    project = core.create("Synthetic progress history", is_fixture=True)
    now = datetime.now(UTC)
    handoff = {
        "status": "running",
        "message": "Reviewed evidence batch 1 of 4",
        "updated_at": now,
    }
    outputs = {"video": True, "lab": False, "page": False}
    call(Gateway(core, {"fixture": FixtureProvider()}), project.id)
    with core.connection() as conn:
        result = planning_estimate(conn, project.id, handoff, outputs)
    assert result["basis"] == "initial_estimate"
    external = call(
        Gateway(core, {"fixture": FakeExternalProvider()}, GatewayConfig(allow_network=True)),
        project.id,
        "fake-external-timing",
    )
    with core.connection() as conn:
        conn.execute(
            "UPDATE llm_requests SET created_at=finished_at-interval '40 seconds' WHERE id=%s",
            (external["id"],),
        )
        result = planning_estimate(conn, project.id, handoff, outputs)
    assert result["basis"] == "recent_runs"
    assert result["percentage"] == 10
    assert 350 <= result["remaining_seconds"] <= 355

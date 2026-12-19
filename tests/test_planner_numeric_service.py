"""Frozen artifact checks and numeric preflight never require a gateway."""

import hashlib
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api import frozen_data
from menumotion_api.planner import service
from menumotion_api.planner.numeric_check import numeric_issues
from menumotion_api.projects import ProjectConflict
from test_planner_numeric import pack

from menumotion_specs.models import EvidencePack, ResearchBrief


def inputs(evidence: EvidencePack, digest: str) -> dict[str, Any]:
    dataset = evidence.items[1]
    assert dataset.kind == "dataset"
    dataset.source.dataset_hash = digest
    return {
        "pack": evidence,
        "sources": [{"sha256": digest, "source_id": str(uuid4())}],
        "intake": {"snapshot_id": uuid4()},
    }


@pytest.mark.parametrize("failure", [None, "hash", "bytes", "rows", "utf8", "columns", "missing"])
def test_frozen_csv(failure: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = b"x,y\n1,2\n2,3\n"
    if failure == "utf8":
        raw = b"x,y\n\xff,2\n"
    if failure == "columns":
        raw = b"x,y\n1,2,3\n"
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    conn, store = MagicMock(), MagicMock()
    conn.execute.return_value.fetchone.return_value = (
        None
        if failure == "missing"
        else {
            "sha256": digest if failure != "hash" else "bad",
            "size_bytes": len(raw),
            "object_key": "frozen.csv",
        }
    )
    response = store.store.get_object.return_value
    response.read.return_value = raw
    if failure == "bytes":
        monkeypatch.setattr(frozen_data, "MAX_CSV_BYTES", 1)
    if failure == "rows":
        monkeypatch.setattr(frozen_data, "MAX_CSV_ROWS", 1)
    reader = frozen_data.frozen_rows(conn, store, uuid4(), inputs(pack(), digest))
    if failure:
        with pytest.raises(ProjectConflict):
            reader("data0")
    else:
        assert reader("data0") == [{"x": "1", "y": "2"}, {"x": "2", "y": "3"}]
    if store.store.get_object.called:
        response.close.assert_called_once()
        response.release_conn.assert_called_once()


def test_preflight_is_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = b"x,y\n1,4.7\n2,7.05\n4,9.4\n8,11.28\n"
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = {
        "sha256": digest,
        "size_bytes": len(raw),
        "object_key": "frozen.csv",
    }
    store.store.get_object.return_value.read.return_value = raw
    monkeypatch.setattr(service, "planning_inputs", lambda *args: inputs(pack(), digest))
    project_id, owner_id, pack_id = uuid4(), uuid4(), uuid4()
    issues = service.check_numeric(project_id, owner_id, pack_id, store)
    assert issues and issues[0].severity == "critical"
    store.lock_project.assert_called_once_with(conn, project_id, owner_id)
    assert all(call.args[0].startswith("SELECT") for call in conn.execute.call_args_list)


def test_plan_preflight_precedes_gateway_and_blocks_summary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    evidence = pack()
    data = {
        "pack": evidence,
        "brief": ResearchBrief(problem="Problem", method="Method", findings=[], limitations=[]),
        "instructions": "Video: Explain the data.",
        "sources": [],
        "bundle": {"content_hash": "bundle"},
        "synthetic": True,
    }
    monkeypatch.setattr(service, "planning_inputs", lambda *args: data)
    monkeypatch.setattr(
        service,
        "frozen_rows",
        lambda *args: lambda _: [{"x": str(x), "y": str(14.1 * x / (2 + x))} for x in (1, 2, 4, 8)],
    )
    checked = False

    def preflight(*args: Any) -> Any:
        nonlocal checked
        checked = True
        return numeric_issues(*args)

    monkeypatch.setattr(service, "numeric_issues", preflight)

    monkeypatch.setattr(service, "assemble_document", lambda *args, **kwargs: {})
    # Avoid revision sealing: capture the completed summary at persistence instead.
    monkeypatch.setattr(service, "append_revision", lambda *args: {"revision": 1})
    monkeypatch.setattr(service, "resolve_in_connection", lambda *args, **kwargs: {})
    store = MagicMock()
    store.lock_project.return_value.status = "planning"
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = None
    data["intake"] = {"content_hash": "frozen"}
    # Supply the scene request identity used only as a persisted foreign key.
    from menumotion_api.planner.contracts import PlanProposal, SimulationGate, ValidatedPlan
    from menumotion_api.planner.prompt import EXAMPLE_OUTPUT

    def with_id(*args: Any, **kwargs: Any) -> Any:
        assert checked
        return PlanProposal.model_validate(EXAMPLE_OUTPUT), {"scenes": str(uuid4())}, []

    monkeypatch.setattr(service, "combined_proposal", with_id)
    monkeypatch.setattr(
        service,
        "validate_plan",
        lambda proposal, **kwargs: ValidatedPlan(
            plan=proposal,
            issues=(),
            blocking=False,
            simulation=SimulationGate(supported=False),
        ),
    )
    result = service.plan_project(uuid4(), uuid4(), uuid4(), store, MagicMock(), "key")
    assert result["summary"]["blocking"] is True
    assert any(i["code"] == "numeric_conflict" for i in result["summary"]["issues"])


def test_saved_plan_binds_canonical_results_to_chart_scenes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api.planner.contracts import PlanProposal, SimulationGate, ValidatedPlan
    from menumotion_api.planner.prompt import EXAMPLE_OUTPUT

    from menumotion_specs.models import ArtifactRef

    data = {
        "pack": pack(),
        "brief": ResearchBrief(problem="Problem", method="Method", findings=[], limitations=[]),
        "instructions": "Video: Explain the data.",
        "sources": [],
        "bundle": {"content_hash": "bundle"},
        "synthetic": True,
        "intake": {"content_hash": "frozen"},
    }
    monkeypatch.setattr(service, "planning_inputs", lambda *args: data)
    monkeypatch.setattr(service, "numeric_issues", lambda *args: [])
    monkeypatch.setattr(service, "frozen_rows", lambda *args: lambda _: [])
    chart = {"visual": {"adapter": "matplotlib", "params": {"dataset_id": "ex-d1"}}}
    title = {"visual": {"adapter": "manim", "params": {"title": "Intro"}}}
    monkeypatch.setattr(
        service,
        "assemble_document",
        lambda *args, **kwargs: {"storyboard": {"scenes": [title, chart]}},
    )
    ref = ArtifactRef(name="result", sha256="sha256:" + "d" * 64)
    monkeypatch.setattr(service, "resolve_in_connection", lambda *a, **k: {"ex-d1": ref})
    saved: dict[str, Any] = {}

    def append(conn: Any, project_id: Any, document: dict[str, Any], previous: Any) -> Any:
        saved.update(document)
        return {"revision": 1}

    monkeypatch.setattr(service, "append_revision", append)
    monkeypatch.setattr(
        service,
        "combined_proposal",
        lambda *args, **kwargs: (
            PlanProposal.model_validate(EXAMPLE_OUTPUT),
            {"scenes": str(uuid4())},
            [],
        ),
    )
    monkeypatch.setattr(
        service,
        "validate_plan",
        lambda proposal, **kwargs: ValidatedPlan(
            plan=proposal, issues=(), blocking=False, simulation=SimulationGate(supported=True)
        ),
    )
    store = MagicMock()
    store.lock_project.return_value.status = "planning"
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = None
    result = service.plan_project(uuid4(), uuid4(), uuid4(), store, MagicMock(), "key")
    scenes = saved["storyboard"]["scenes"]
    assert scenes[1]["visual"]["results_ref"] == ref.model_dump(mode="json")
    assert "results_ref" not in scenes[0]["visual"]
    assert chart["visual"].get("results_ref") is None  # assembled input not mutated
    assert result["summary"]["results"] == {"ex-d1": ref.model_dump(mode="json")}

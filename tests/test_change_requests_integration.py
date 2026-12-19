"""Live migrations, HTTP ownership and fake-provider review transactions; opt-in only."""

import json
import os
from copy import deepcopy
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_api.change_requests import (
    Decisions,
    RequestDraft,
    Submit,
    batch,
    batch_progress,
    prepare_batch,
    resolve_batch,
    save_requests,
    submit_changes,
)
from menumotion_api.change_rules import ChangeRequest, Target
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import (
    GatewayConfig,
    ProviderRequest,
    ProviderResponse,
    Stage,
    StageConfig,
    Usage,
)
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import ProjectConflict, ProjectStore, project_store
from menumotion_api.revisions import DraftPatch, mutate, read_draft, read_revision
from psycopg.types.json import Jsonb
from scripts.check_local_revisions import seed_review_fixture

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic changes reviewer")


class TitleProvider:
    network = False

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        assert request.stage == Stage.REVISION and not request.tools
        context = json.loads(
            request.prompt.split("<<<UNTRUSTED_CONTEXT_JSON>>>\n")[1].split(
                "\n<<<END_UNTRUSTED_CONTEXT_JSON>>>"
            )[0]
        )
        item = context["item"]
        return ProviderResponse(
            stop_reason="stop",
            usage=Usage(input_tokens=100, output_tokens=60),
            output=json.dumps(
                {
                    "target": context["target"],
                    "edit": {
                        "kind": "page",
                        "title": "Accepted AI title",
                        "text": item["text"],
                        "evidence_ids": item["evidence_ids"],
                    },
                }
            ),
        )


def test_submit_freezes_edits_and_reject_preserves_hash(core: ProjectStore) -> None:
    project = core.create("Synthetic submit integration", is_fixture=True)
    seed_review_fixture(core, project.id)
    initial = read_draft(project.id, PROFILE, core)
    # Two independently reviewable page sections; no shared contract changes.
    sections = deepcopy(initial["document"]["page"]["sections"])
    sections.append({**sections[0], "title": "Reject this title change"})
    changed = mutate(
        project.id,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=1,
            expected_version=0,
            patch={"page": {"sections": sections, "title": "Direct edit in same batch"}},
        ),
        "patch",
    )
    requests = save_requests(
        project.id,
        RequestDraft(
            base_revision=1,
            expected_version=changed["version"],
            requests_version=0,
            requests=[
                ChangeRequest(target=Target(surface="page", item=str(i)), text="Clarify title")
                for i in (0, 1)
            ],
        ),
        PROFILE,
        core,
    )
    body = Submit(
        base_revision=1,
        expected_version=changed["version"],
        requests_version=requests["requests_version"],
    )
    key = uuid4().hex
    submitted = submit_changes(project.id, LOCAL_USER_ID, core, body, key)
    assert submit_changes(project.id, LOCAL_USER_ID, core, body, key)["id"] == submitted["id"]
    assert submitted["frozen_revision"] == 2
    frozen = read_revision(project.id, 2, PROFILE, core)["document"]
    assert frozen["page"]["title"] == "Direct edit in same batch"
    gateway = Gateway(
        core,
        {"fixture": TitleProvider()},
        GatewayConfig(routes={Stage.REVISION: StageConfig(max_input_tokens=64000)}),
    )
    prepared = prepare_batch(project.id, LOCAL_USER_ID, submitted["id"], core, gateway)
    assert prepared["state"] == "ready" and all(p["after"] for p in prepared["proposals"])
    # The live step Studio shows under the timeline; frozen once the batch is ready.
    assert prepared["progress"] == {"item": None, "message": "Preparing the requested changes"}
    batch_progress(core, project.id, submitted["id"], "s01", "Custom animation 1 of 1, T: late")
    with core.connection() as conn:
        assert batch(conn, project.id, submitted["id"])["progress"] == prepared["progress"]
    current = read_draft(project.id, PROFILE, core)
    decision = Decisions(base_revision=2, expected_version=current["version"], accepted=[0])
    result = resolve_batch(project.id, LOCAL_USER_ID, submitted["id"], core, decision)
    assert resolve_batch(project.id, LOCAL_USER_ID, submitted["id"], core, decision) == result
    revised = read_revision(project.id, result["revision"], PROFILE, core)["document"]
    assert revised["page"]["sections"][0]["title"] == "Accepted AI title"
    assert revised["page"]["sections"][1] == frozen["page"]["sections"][1]
    assert revised["storyboard"] == frozen["storyboard"] and revised["lab"] == frozen["lab"]
    assert revised["evidence"] == frozen["evidence"]
    assert core.get(project.id).job_revision == 3


def test_api_ownership_stale_requests_and_server_limits(core: ProjectStore) -> None:
    project = core.create("Synthetic limits", is_fixture=True)
    seed_review_fixture(core, project.id)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[current_local_profile] = lambda: PROFILE
    path = f"/v1/projects/{project.id}"
    headers = {"X-MenuMotion-Local-Request": "1", "Idempotency-Key": uuid4().hex}
    with TestClient(app, base_url="http://localhost") as client:
        value = {
            "base_revision": 1,
            "expected_version": 0,
            "requests_version": 0,
            "requests": [{"target": {"surface": "page", "item": "0"}, "text": "Clarify"}],
        }
        assert client.put(path + "/change-requests", json=value, headers=headers).status_code == 200
        assert client.put(path + "/change-requests", json=value, headers=headers).status_code == 409
        assert client.get(f"/v1/projects/{uuid4()}/change-batches").status_code == 404
        with core.connection() as conn:
            conn.execute("UPDATE projects SET revision_count_limit=0 WHERE id=%s", (project.id,))
        assert (
            client.post(
                path + "/change-batches",
                json={"base_revision": 1, "expected_version": 0, "requests_version": 1},
                headers=headers,
            ).status_code
            == 409
        )
        assert read_draft(project.id, PROFILE, core)["base_revision"] == 1


def test_reservation_cap_blocks_before_provider(core: ProjectStore) -> None:
    project = core.create("Synthetic spend cap", is_fixture=True)
    seed_review_fixture(core, project.id)
    with core.connection() as conn:
        conn.execute(
            "INSERT INTO change_request_drafts(project_id,generation,requests) VALUES (%s,1,%s)",
            (project.id, Jsonb([{"target": {"surface": "page", "item": "0"}, "text": "Clarify"}])),
        )
        conn.execute(
            "UPDATE projects SET revision_spend_limit_microusd=1 WHERE id=%s", (project.id,)
        )
    submitted = submit_changes(
        project.id,
        LOCAL_USER_ID,
        core,
        Submit(base_revision=1, expected_version=0, requests_version=1),
        uuid4().hex,
    )
    with pytest.raises(ProjectConflict, match="spend limit"):
        prepare_batch(
            project.id,
            LOCAL_USER_ID,
            submitted["id"],
            core,
            Gateway(core, {"fixture": TitleProvider()}),
        )
    with core.connection() as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM llm_calls WHERE project_id=%s", (project.id,)
        ).fetchone() == {"n": 0}
        # The page shows why, instead of "Preparing the requested changes" forever.
        row: Any = conn.execute(
            "SELECT progress FROM change_batches WHERE id=%s", (submitted["id"],)
        ).fetchone()
    message = str(row["progress"]["message"])
    assert message.startswith("Could not prepare these changes:") and "spend limit" in message

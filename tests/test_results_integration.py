"""Opt-in live PostgreSQL/private-object results flow; no provider or gateway calls."""

import json
import os
import subprocess
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import Artifact, ProjectNotFound, ProjectStore, project_store
from menumotion_api.results.npz import read_result
from menumotion_api.results.service import bind_scene_results, read_artifact, resolve_results
from psycopg.types.json import Jsonb
from test_evidence_integration import frozen_fixture

from menumotion_specs.canonical import content_hash
from menumotion_specs.models import DatasetAnchor, DatasetEvidence, EvidencePack

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1",
    reason="Set MENUMOTION_INTEGRATION=1 with the local stack",
)


def seed_results(core: ProjectStore, monkeypatch: pytest.MonkeyPatch) -> tuple[UUID, UUID, str]:
    original_put = core.put_artifact

    def put(project_id: UUID, data: bytes, **kwargs: Any) -> Artifact:
        if kwargs.get("mime") == "text/csv":
            data = b"speed_um_per_s\n1.25\n2.5\n"
        return original_put(project_id, data, **kwargs)

    monkeypatch.setattr(core, "put_artifact", put)
    project_id, intake_id = frozen_fixture(core)
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        intake = conn.execute("SELECT * FROM frozen_intakes WHERE id=%s", (intake_id,)).fetchone()
        file = next(f for f in intake["document"]["report"]["files"] if f["path"] == "data.csv")
        dataset = DatasetEvidence(
            id="recorded",
            description="Synthetic integration fixture",
            evidence_label="model_output",
            source=DatasetAnchor(dataset_hash=file["sha256"], columns=["speed_um_per_s"]),
            units={"speed_um_per_s": "µm/s"},
        )
        # Evidence packs require an existing request FK. Seed only its trusted synthetic
        # receipt, without invoking a gateway, provider, transport or model.
        request_id, pack_id = uuid4(), uuid4()
        digest = "sha256:" + "1" * 64
        conn.execute(
            "INSERT INTO llm_requests (id,project_id,idempotency_key,cache_key,target_revision,"
            "stage,prompt_version,schema_hash,status,deadline,finished_at) "
            "VALUES (%s,%s,'results-test',%s,0,'synthetic-seed','test',%s,'succeeded',now(),now())",
            (request_id, project_id, digest, digest),
        )
        document = {
            "planning_ready": True,
            "approved": False,
            "intake_hash": intake["content_hash"],
            "pack": EvidencePack(items=[dataset]).model_dump(mode="json"),
        }
        conn.execute(
            "INSERT INTO evidence_packs (id,project_id,intake_id,gateway_request_id,"
            "target_revision,content_hash,document) VALUES (%s,%s,%s,%s,0,%s,%s)",
            (pack_id, project_id, intake_id, request_id, content_hash(document), Jsonb(document)),
        )
    return project_id, pack_id, dataset.id


def test_scene_lab_hash_and_python_typescript_arrays(
    core: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id, pack_id, dataset_id = seed_results(core, monkeypatch)
    results = resolve_results(project_id, LOCAL_USER_ID, pack_id, core)
    assert results == resolve_results(project_id, LOCAL_USER_ID, pack_id, core)
    document = {
        "storyboard": {"scenes": [{"visual": {"params": {"dataset_id": dataset_id}}}]},
        "lab": {"charts": [{"dataset_id": dataset_id}]},
    }
    bound = bind_scene_results(document, results)
    sha = bound["storyboard"]["scenes"][0]["visual"]["results_ref"]["sha256"]
    assert sha == results[bound["lab"]["charts"][0]["dataset_id"]].sha256
    raw = read_artifact(project_id, LOCAL_USER_ID, sha, core)
    metadata, columns = read_result(raw)
    assert columns == {"speed_um_per_s": [1.25, 2.5]}
    js = subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            'import {readResult} from "./packages/lab-runtime/src/index.ts"; '
            'import {readFileSync} from "node:fs"; '
            "const r=readResult(readFileSync(0)); "
            "console.log(JSON.stringify({metadata:r.metadata,columns:Object.fromEntries("
            "Object.entries(r.columns).map(([k,v])=>[k,Array.from(v)]))}));",
        ],
        input=raw,
        capture_output=True,
        check=True,
    )
    assert json.loads(js.stdout) == {"metadata": metadata, "columns": columns}
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM canonical_results WHERE project_id=%s", (project_id,)
            ).fetchone()["n"]
            == 1
        )
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "UPDATE canonical_results SET metadata='{}' WHERE project_id=%s", (project_id,)
            )
        conn.execute("UPDATE projects SET status='storyboard_review' WHERE id=%s", (project_id,))
    with pytest.raises(ProjectNotFound):
        resolve_results(project_id, uuid4(), pack_id, core)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Results reviewer"
    )
    with TestClient(app, base_url="http://localhost") as client:
        url = f"/v1/projects/{project_id}/results"
        response = client.get(url)
        assert response.status_code == 200
        assert response.json()["results"][dataset_id]["sha256"] == sha
        assert response.headers["cache-control"] == "no-store"
        headers = {"X-MenuMotion-Local-Request": "1", "Idempotency-Key": "integration-results"}
        first = client.post(url, headers=headers)
        assert first.status_code == 200 and first.json() == response.json()
        assert client.post(url, headers=headers).json() == first.json()
        downloaded = client.get(url + "/" + sha)
        assert downloaded.content == raw and downloaded.headers["cache-control"] == "no-store"
        assert client.get(f"/v1/projects/{uuid4()}/results/{sha}").status_code == 404

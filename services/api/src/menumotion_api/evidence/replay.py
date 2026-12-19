"""Re-ground recorded, project-scoped classifications without claiming new inference."""

import hashlib
import json
from typing import Any
from uuid import UUID

from menumotion_api.evidence.api import frozen_inputs, persist_bundle
from menumotion_api.evidence.local import SYSTEM, extract_local
from menumotion_api.evidence.rules import build, media_plan
from menumotion_api.parsing_figures import profile_ids
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore


class RecordedModel:
    def __init__(self, trace: dict[str, Any], calls: dict[str, dict[str, Any]]):
        self.name = str(trace["model"])
        self.digest = str(trace["model_digest"])
        self.context_tokens = int(trace["diagnostics"][0]["context_tokens"])
        self.trace, self.calls, self.position = trace, calls, 0

    def chat(
        self, system: str, context: str, schema: dict[str, Any], *, seed: int = 42
    ) -> dict[str, Any]:
        if system != SYSTEM or self.position >= len(self.trace["request_ids"]):
            raise ProjectConflict("Recorded classification does not cover this source request")
        body = context.split("<<<UNTRUSTED_PAGE_JSON>>>\n", 1)[1].rsplit(
            "\n<<<END_UNTRUSTED_PAGE_JSON>>>", 1
        )[0]
        fingerprint = (
            "sha256:"
            + hashlib.sha256(
                (
                    SYSTEM
                    + body
                    + json.dumps(schema, sort_keys=True)
                    + self.digest
                    + str(self.context_tokens)
                    + str(seed)
                ).encode()
            ).hexdigest()
        )
        diagnostic = self.trace["diagnostics"][self.position]
        if fingerprint != diagnostic["wire_input_hash"]:
            raise ProjectConflict(
                "Source input or classifier schema changed; new inference is required"
            )
        request_id = self.trace["request_ids"][self.position]
        self.position += 1
        call = self.calls[request_id]
        return {
            "message": {"content": json.dumps(call["result"])},
            "prompt_eval_count": call["tokens_in"],
            "eval_count": call["tokens_out"],
            "total_duration": round(diagnostic["seconds"] * 1e9),
        }


def reground(
    project_id: UUID, pack_id: UUID, owner_id: UUID, store: ProjectStore
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, owner_id)
        pack = conn.execute(
            "SELECT * FROM evidence_packs WHERE project_id=%s AND id=%s", (project_id, pack_id)
        ).fetchone()
        if pack is None:
            raise ProjectNotFound("Evidence pack not found")
        intake, sources = frozen_inputs(conn, store, project_id, owner_id, pack["intake_id"])
        original = pack["document"]
        trace = original.get("inference", {})
        if (
            trace.get("provider") != "ollama_loopback"
            or original["intake_hash"] != intake["content_hash"]
            or original["profile_ids"] != profile_ids(sources)
        ):
            raise ProjectConflict("Recorded classifications do not bind this frozen intake")
        ids = [UUID(value) for value in trace["request_ids"]]
        rows = conn.execute(
            "SELECT c.*,r.result,r.status AS request_status FROM llm_calls c "
            "JOIN llm_requests r ON r.project_id=c.project_id AND r.id=c.request_id "
            "WHERE c.project_id=%s AND c.request_id=ANY(%s)",
            (project_id, ids),
        ).fetchall()
        if len(rows) != len(ids) or any(
            row["provider"] != "ollama_loopback"
            or row["model"] != trace["model"]
            or row["request_status"] != "succeeded"
            or row["status"] != "succeeded"
            or not row["usage_confirmed"]
            for row in rows
        ):
            raise ProjectConflict(
                "Every classification must have a confirmed successful local call"
            )
        calls = {str(row["request_id"]): row for row in rows}
    model = RecordedModel(trace, calls)
    proposal, _ = extract_local(sources, model)
    if model.position != len(ids):
        raise ProjectConflict("Recorded classification contains different source inputs")
    result = build(
        sources,
        proposal,
        synthetic=bool(intake["document"]["report"].get("synthetic", True)),
        mode="local_semantic_preview",
        intake_ready=True,
    )
    result.update(
        intake_hash=intake["content_hash"],
        profile_ids=original["profile_ids"],
        media_plan=media_plan(sources, proposal),
        inference=trace,
        grounding={
            "from_pack_id": str(pack_id),
            "reused_audited_classifications": True,
            "new_model_calls": 0,
            "source_quotes_reverified": True,
        },
    )
    return persist_bundle(project_id, pack["intake_id"], owner_id, store, intake, ids[0], result)

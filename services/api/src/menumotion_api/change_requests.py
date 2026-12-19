"""Submit freezes direct edits; host-only inference prepares reviewable item proposals."""

import re
from collections.abc import Callable
from typing import Annotated, Any, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, ValidationError

from menumotion_api.change_rules import (
    PROMPT,
    ChangeRequest,
    ItemOutput,
    Target,
    apply_output,
    choose,
    item_context,
    locate,
    proposal_diff,
    validate_item,
)
from menumotion_api.frozen_data import frozen_rows
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import Prompt, Stage, StageConfig, canonical, content_hash
from menumotion_api.operation_control import OperationCancelled, check_operation, operation_scope
from menumotion_api.planner.numeric_check import numeric_issues
from menumotion_api.planner.service import planning_inputs
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore, ProjectStoreDep
from menumotion_api.revision_rules import diff
from menumotion_api.revisions import (
    Preconditions,
    append_revision,
    draft,
    owned,
    precondition,
    projected,
    revision,
    save_draft,
)
from menumotion_api.uploads import request_key
from menumotion_specs.models import EvidencePack, Issue

router = APIRouter(tags=["Submit changes"])
GENERATED_CALL_BOUND = 15


class RequestDraft(Preconditions):
    requests_version: int = Field(ge=0, strict=True)
    requests: list[ChangeRequest] = Field(max_length=24)


class Submit(Preconditions):
    requests_version: int = Field(ge=0, strict=True)


class Decisions(Preconditions):
    accepted: list[Annotated[int, Field(ge=0, strict=True)]] = Field(max_length=24)


def reviewable(conn: Any, store: ProjectStore, project_id: UUID, owner_id: UUID) -> None:
    owned(conn, store, project_id, owner_id)
    project = store.lock_project(conn, project_id, owner_id)
    if project.status != "storyboard_review":
        raise ProjectConflict("Submit changes only while the project is in storyboard review")


def pending(conn: Any, project_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM change_request_drafts WHERE project_id=%s", (project_id,)
    ).fetchone()
    return {
        "requests_version": row["generation"] if row else 0,
        "requests": row["requests"] if row else [],
    }


def batch(conn: Any, project_id: UUID, batch_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM change_batches WHERE project_id=%s AND id=%s", (project_id, batch_id)
    ).fetchone()
    if row is None:
        raise ProjectNotFound("Change batch not found")
    return dict(row)


def quota(count: int, limit: int, spent: int, cap: int, reservation: int = 0) -> None:
    if count >= limit:
        raise ProjectConflict(
            "Project revision count limit reached; raise revision_count_limit to continue"
        )
    if spent + reservation > cap:
        raise ProjectConflict(
            "Project revision spend limit reached; raise revision_spend_limit_microusd to continue"
        )


def revision_reservation(
    config: StageConfig, generated_config: StageConfig | None, requests: list[Any]
) -> int:
    regenerations = int(sum(1 for request in requests if request.get("action") == "regenerate"))
    reserve = (
        max(config.reservation(route) for route in (config.primary, *config.fallbacks))
        * config.max_attempts
        * (len(requests) - regenerations)
    )
    if generated_config:
        reserve += (
            max(
                generated_config.reservation(route)
                for route in (generated_config.primary, *generated_config.fallbacks)
            )
            * generated_config.max_attempts
            * GENERATED_CALL_BOUND
            * regenerations
        )
    return reserve


def submit_changes(
    project_id: UUID, owner_id: UUID, store: ProjectStore, body: Submit, key: str
) -> dict[str, Any]:
    identity = content_hash(body.model_dump(mode="json"))
    with store.connection() as raw:
        conn: Any = raw
        reviewable(conn, store, project_id, owner_id)
        check_operation(conn, project_id)
        receipt = conn.execute(
            "SELECT * FROM change_batches WHERE project_id=%s AND idempotency_key=%s",
            (project_id, key),
        ).fetchone()
        if receipt:
            if receipt["request_hash"] != identity:
                raise ProjectConflict("Idempotency key was used for different change work")
            return dict(receipt)
        current = draft(conn, project_id, revision(conn, project_id))
        precondition(conn, project_id, body, current)
        requests = pending(conn, project_id)
        if requests["requests_version"] != body.requests_version:
            raise ProjectConflict("Written requests changed; reload before submitting")
        if conn.execute(
            "SELECT 1 FROM change_batches WHERE project_id=%s AND state!='resolved'", (project_id,)
        ).fetchone():
            raise ProjectConflict("Resolve the current change batch before submitting another")
        limits = conn.execute(
            "SELECT revision_count_limit,revision_spend_limit_microusd FROM projects WHERE id=%s",
            (project_id,),
        ).fetchone()
        usage = conn.execute(
            "SELECT count(*) AS count,coalesce(sum(reserved_microusd),0) AS spent FROM "
            "change_batches WHERE project_id=%s",
            (project_id,),
        ).fetchone()
        quota(
            usage["count"],
            limits["revision_count_limit"],
            usage["spent"],
            limits["revision_spend_limit_microusd"],
        )
        if not current["dirty"] and not requests["requests"]:
            raise ProjectConflict("No direct edits or written requests to submit")
        for value in requests["requests"]:
            try:
                locate(current["document"], ChangeRequest.model_validate(value).target)
            except ValueError as error:
                raise HTTPException(
                    422, "A pending request targets a removed item; update requests"
                ) from error
        # Even a request-only submission freezes a new baseline. Inference never runs in
        # this transaction.
        head = revision(conn, project_id)
        saved = append_revision(conn, project_id, current["document"], head)
        new_head = revision(conn, project_id, saved["revision"])
        save_draft(conn, project_id, current["version"] + 1, saved["revision"], projected(new_head))
        identity_id = uuid4()
        state = "pending" if requests["requests"] else "resolved"
        conn.execute(
            "INSERT INTO change_batches "
            "(project_id,id,idempotency_key,request_hash,frozen_revision,state,requests,"
            "direct_diff) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                project_id,
                identity_id,
                key,
                identity,
                saved["revision"],
                state,
                Jsonb(requests["requests"]),
                Jsonb(diff(head["document"], saved["document"])),
            ),
        )
        conn.execute(
            "INSERT INTO change_request_drafts (project_id,generation,requests) VALUES (%s,1,%s) "
            "ON CONFLICT(project_id) DO UPDATE SET "
            "generation=change_request_drafts.generation+1,requests=excluded.requests",
            (project_id, Jsonb([])),
        )
        return batch(conn, project_id, identity_id)


class RevisionGateway(Protocol):
    def run(
        self,
        project_id: UUID,
        owner_id: UUID,
        key: str,
        stage: Stage,
        prompt: Prompt,
        context: dict[str, Any],
        output: type[BaseModel],
    ) -> dict[str, Any]: ...


def prepare_items(
    document: dict[str, Any],
    requests: list[Any],
    pack: EvidencePack,
    numeric: list[Issue],
    gateway: RevisionGateway,
    project_id: UUID,
    owner_id: UUID,
    key: str,
    regenerate: Callable[..., dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    proposals = []
    for index, value in enumerate(requests):
        request = ChangeRequest.model_validate(value)
        before = locate(document, request.target)[1]
        result: dict[str, Any] = {
            "target": request.target.model_dump(),
            "request": request.text,
            "before": before,
            "after": None,
            "error": None,
            "diff": None,
        }
        try:
            from menumotion_api.production_mode import detailed_storyboard

            if request.action == "regenerate" or (
                request.target.surface == "video" and detailed_storyboard(document)
            ):
                if request.target.surface != "video" or regenerate is None:
                    raise ValueError(
                        "Generated animation regeneration requires the owner dispatcher"
                    )
                source_ids = {s["evidence_id"] for s in before["sources"]}
                if any(
                    not issue.evidence_ids or source_ids.intersection(issue.evidence_ids)
                    for issue in numeric
                ):
                    raise ValueError("Target has an unresolved numeric conflict")
                after = regenerate(
                    request.target.item,
                    request.text,
                    f"{key}-{index}-regenerate",
                    **({"presentation": request.presentation} if request.presentation else {}),
                )
                for field in ("id", "title", "sources", "narration", "overlays"):
                    if after[field] != before[field]:
                        raise ValueError("Regeneration cannot change narration, timing or evidence")
                if not after.get("visual"):
                    raise ValueError(
                        "Custom animation was not generated: "
                        + str(
                            (after.get("generation") or {}).get("reason", "no renderable candidate")
                        )[:300]
                    )
                result.update(after=after, diff=proposal_diff(before, after))
                proposals.append(result)
                continue
            response = gateway.run(
                project_id,
                owner_id,
                f"{key}-{index}",
                Stage.REVISION,
                PROMPT,
                item_context(document, request, pack),
                ItemOutput,
            )
            if response["status"] not in {"succeeded", "cached"}:
                raise ValueError(response["message"])
            output = ItemOutput.model_validate_json(canonical(response["result"]), strict=True)
            after = apply_output(document, request, output, numeric=numeric)
            result.update(after=after, diff=proposal_diff(before, after))
        except ValueError as error:
            # Never persist provider output or raw schema errors (which can echo source data).
            result["error"] = "Change rejected by scope, schema or deterministic validation."
            if not isinstance(error, ValidationError):
                result["error"] = str(error)[:400]
        proposals.append(result)
    return proposals


def batch_progress(
    store: ProjectStore, project_id: UUID, batch_id: UUID, item: str | None, message: str
) -> None:
    """Publish the live step in its own transaction, visible during model calls."""
    # Within one regeneration the scene is already named by `item`.
    message = re.sub(r"^Custom animation \d+ of \d+, ", "", message)[:300]
    payload = Jsonb({"item": item, "message": message})
    with store.connection() as conn:
        conn.execute(
            "UPDATE change_batches SET progress=%s WHERE project_id=%s AND id=%s "
            "AND state='pending' AND progress IS DISTINCT FROM %s",
            (payload, project_id, batch_id, payload),
        )


def prepare_batch(
    project_id: UUID,
    owner_id: UUID,
    batch_id: UUID,
    store: ProjectStore,
    gateway: Gateway,
    report: Callable[[str | None, str], None] | None = None,
) -> dict[str, Any]:
    def progress(item: str | None, message: str) -> None:
        batch_progress(store, project_id, batch_id, item, message)
        if report:
            report(item, message)

    try:
        with operation_scope(store, project_id):
            return _prepare_batch(project_id, owner_id, batch_id, store, gateway, progress)
    except OperationCancelled:
        with store.connection() as conn:
            store.lock_project(conn, project_id, owner_id)
            return batch(conn, project_id, batch_id)
    except Exception as error:
        # The dispatcher does not retry a failed batch, so say why on the page instead of
        # leaving "Preparing the requested changes" forever (2026-11-26). Conflicts are
        # written for authors; anything else stays generic and is logged by the host.
        reason = (
            str(error).splitlines()[0]
            if isinstance(error, ProjectConflict) and str(error)
            else "An unexpected error stopped preparation"
        )
        batch_progress(
            store,
            project_id,
            batch_id,
            None,
            f"Could not prepare these changes: {reason}. Fix the issue, then discard this "
            "request and submit it again.",
        )
        raise


def _prepare_batch(
    project_id: UUID,
    owner_id: UUID,
    batch_id: UUID,
    store: ProjectStore,
    gateway: Gateway,
    progress: Callable[[str | None, str], None] = lambda item, message: None,
) -> dict[str, Any]:
    with store.connection() as raw:
        conn: Any = raw
        reviewable(conn, store, project_id, owner_id)
        check_operation(conn, project_id)
        saved = batch(conn, project_id, batch_id)
        if saved["state"] != "pending":
            return saved
        head = revision(conn, project_id)
        if head["revision"] != saved["frozen_revision"]:
            raise ProjectConflict("Frozen revision changed; discard this batch")
        document = head["document"]
        from menumotion_api.production_mode import detailed_storyboard

        effective_requests = [
            {**r, "action": "regenerate"}
            if detailed_storyboard(document) and r["target"]["surface"] == "video"
            else r
            for r in saved["requests"]
        ]
        regenerations = sum(r.get("action") == "regenerate" for r in effective_requests)
        config = gateway.config.routes[Stage.REVISION]
        generated_config = gateway.config.routes.get(Stage.PLAN) if regenerations else None
        if regenerations and generated_config is None:
            raise ProjectConflict(
                "Regeneration needs a configured plan route on the owner dispatcher"
            )
        generated_identity = {}
        if regenerations:
            from menumotion_api.planner.generated_video import generation_version

            generated_identity = {"generated_version": generation_version()}
        preparation_hash = content_hash(
            {
                "config": config.model_dump(mode="json"),
                "gateway": gateway.config.version,
                "prompt": PROMPT.model_dump(mode="json"),
                **generated_identity,
                **(
                    {"generated_config": generated_config.model_dump(mode="json")}
                    if generated_config
                    else {}
                ),
            }
        )
        if saved["preparation_hash"] not in {None, preparation_hash} and saved["proposals"]:
            raise ProjectConflict("Batch preparation configuration changed; discard and resubmit")
        # A pending batch has no proposals yet, so nothing was prepared under the old
        # configuration: adopt the current one instead of stranding the batch after a
        # dispatcher restart or code update (2026-11-26).
        reserve = revision_reservation(config, generated_config, effective_requests)
        limits = conn.execute(
            "SELECT revision_spend_limit_microusd FROM projects WHERE id=%s", (project_id,)
        ).fetchone()
        usage = conn.execute(
            "SELECT coalesce(sum(reserved_microusd),0) AS spent FROM change_batches WHERE "
            "project_id=%s AND id!=%s",
            (project_id, batch_id),
        ).fetchone()
        # Reserve once under the project lock, including every bounded retry. Retries
        # reuse gateway receipts.
        quota(0, 1, usage["spent"], limits["revision_spend_limit_microusd"], reserve)
        conn.execute(
            "UPDATE change_batches SET reserved_microusd=%s,preparation_hash=%s "
            "WHERE project_id=%s AND id=%s",
            (reserve, preparation_hash, project_id, batch_id),
        )
        plan = conn.execute(
            "SELECT evidence_pack_id FROM plan_runs WHERE project_id=%s ORDER BY revision DESC "
            "LIMIT 1",
            (project_id,),
        ).fetchone()
        if plan:
            # Revisions read the same frozen inputs after planning moved the project on.
            inputs = planning_inputs(
                conn,
                store,
                project_id,
                owner_id,
                plan["evidence_pack_id"],
                frozenset({"storyboard_review"}),
            )
            pack = inputs["pack"]
            numeric = numeric_issues(pack, frozen_rows(conn, store, project_id, inputs))
        else:
            # Trusted synthetic unit/integration scaffolding without an intake bundle.
            pack = EvidencePack.model_validate(document["evidence"])
            numeric = []

    def regenerate(scene_id: str, text: str, request_key: str, **options: Any) -> dict[str, Any]:
        from menumotion_api.planner.generated_video import regenerate_scene

        return regenerate_scene(
            document,
            scene_id,
            text,
            store=store,
            project=project_id,
            owner=owner_id,
            gateway=gateway,
            key=request_key,
            progress=lambda message: progress(scene_id, message),
            **options,
        )

    progress(None, "Preparing the requested changes")
    proposals = prepare_items(
        document,
        effective_requests,
        pack,
        numeric,
        gateway,
        project_id,
        owner_id,
        f"change-{batch_id.hex}",
        regenerate=regenerate,
    )
    with store.connection() as raw:
        conn = raw
        reviewable(conn, store, project_id, owner_id)
        check_operation(conn, project_id)
        saved = batch(conn, project_id, batch_id)
        if saved["state"] != "pending":
            return saved
        if revision(conn, project_id)["revision"] != saved["frozen_revision"]:
            raise ProjectConflict("Revision changed during preparation; no stale proposals saved")
        conn.execute(
            "UPDATE change_batches SET proposals=%s,state='ready' WHERE project_id=%s AND id=%s",
            (Jsonb(proposals), project_id, batch_id),
        )
        return batch(conn, project_id, batch_id)


def resolve_batch(
    project_id: UUID, owner_id: UUID, batch_id: UUID, store: ProjectStore, body: Decisions
) -> dict[str, Any]:
    with store.connection() as raw:
        conn: Any = raw
        reviewable(conn, store, project_id, owner_id)
        saved = batch(conn, project_id, batch_id)
        decision = sorted(set(body.accepted))
        if saved["resolution"]:
            if saved["resolution"]["accepted"] != decision:
                raise ProjectConflict("This batch already has different review decisions")
            return dict(saved["resolution"])
        if saved["state"] == "pending" and decision:
            raise ProjectConflict("Wait for proposals before accepting changes")
        if any(i < 0 or i >= len(saved["proposals"]) for i in decision):
            raise HTTPException(422, "Unknown change index")
        head = revision(conn, project_id)
        current = draft(conn, project_id, head)
        precondition(conn, project_id, body, current)
        if decision and (current["dirty"] or head["revision"] != saved["frozen_revision"]):
            raise ProjectConflict(
                "Draft or revision changed; preserve your edits and discard this batch"
            )
        if decision:
            try:
                document = choose(head["document"], saved["proposals"], set(decision))
                for index in decision:
                    validate_item(
                        document, Target.model_validate(saved["proposals"][index]["target"])
                    )
            except ValueError as error:
                raise HTTPException(422, str(error).splitlines()[0]) from error
            created = append_revision(conn, project_id, document, head)
            accepted = projected(revision(conn, project_id, created["revision"]))
            save_draft(conn, project_id, current["version"] + 1, created["revision"], accepted)
            from menumotion_api.ai_voice import auto_voice

            # Accepted changes that rewrite narration remake the AI voice (owner, 2026-11-20).
            auto_voice(conn, project_id, created["revision"], current["document"], accepted)
            number = created["revision"]
        else:
            number = head["revision"]
        resolution = {"accepted": decision, "revision": number}
        conn.execute(
            "UPDATE change_batches SET state='resolved',resolution=%s WHERE project_id=%s AND "
            "id=%s",
            (Jsonb(resolution), project_id, batch_id),
        )
        return resolution


@router.get("/v1/projects/{project_id}/change-requests")
def read_requests(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        owned(conn, store, project_id, profile.user_id)
        return pending(conn, project_id)


@router.put("/v1/projects/{project_id}/change-requests")
def save_requests(
    project_id: UUID, body: RequestDraft, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as raw:
        conn: Any = raw
        reviewable(conn, store, project_id, profile.user_id)
        current = draft(conn, project_id, revision(conn, project_id))
        precondition(conn, project_id, body, current)
        previous = pending(conn, project_id)
        if body.requests_version != previous["requests_version"]:
            raise ProjectConflict("Written requests changed; reload before saving")
        targets = set()
        for request in body.requests:
            try:
                locate(current["document"], request.target)
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            identity = canonical(request.target.model_dump())
            if identity in targets:
                raise HTTPException(422, "Use one request per target")
            targets.add(identity)
        conn.execute(
            "INSERT INTO change_request_drafts (project_id,generation,requests) VALUES (%s,1,%s) "
            "ON CONFLICT(project_id) DO UPDATE SET "
            "generation=change_request_drafts.generation+1,requests=excluded.requests",
            (project_id, Jsonb([r.model_dump(mode="json") for r in body.requests])),
        )
        return pending(conn, project_id)


@router.post("/v1/projects/{project_id}/change-batches", status_code=201)
def submit(
    project_id: UUID,
    body: Submit,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    idempotency_key: Annotated[list[str] | None, Header()] = None,
) -> dict[str, Any]:
    return submit_changes(project_id, profile.user_id, store, body, request_key(idempotency_key))


@router.get("/v1/projects/{project_id}/change-batches")
def read_batches(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> list[dict[str, Any]]:
    with store.connection() as conn:
        owned(conn, store, project_id, profile.user_id)
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM change_batches WHERE project_id=%s "
                "ORDER BY created_at DESC LIMIT 20",
                (project_id,),
            ).fetchall()
        ]


@router.post("/v1/projects/{project_id}/change-batches/{batch_id}/decisions")
def decide(
    project_id: UUID,
    batch_id: UUID,
    body: Decisions,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    return resolve_batch(project_id, profile.user_id, batch_id, store, body)


def _agent_revision_gateway(
    store: ProjectStore, name: str, model: str, provider: Any, version: str
) -> Gateway:
    from menumotion_api.llm.claude_code_provider import FREE
    from menumotion_api.llm.types import GatewayConfig, Route, StageConfig

    return Gateway(
        store,
        {name: provider},
        GatewayConfig(
            version=version,
            allow_network=True,
            routes={
                Stage.REVISION: StageConfig(
                    primary=Route(provider=name, model=model, effort="medium", rates=FREE),
                    max_attempts=1,
                    timeout_seconds=120,
                    max_input_tokens=64000,
                    max_output_tokens=8000,
                    request_cap_microusd=0,
                ),
                Stage.PLAN: StageConfig(
                    primary=Route(provider=name, model=model, effort="medium", rates=FREE),
                    max_attempts=1,
                    timeout_seconds=300,
                    max_input_tokens=64000,
                    max_output_tokens=8000,
                    request_cap_microusd=0,
                ),
            },
        ),
    )


def claude_code_revision_gateway(store: ProjectStore) -> Gateway:
    """Local agent CLI route for Submit changes (temporary until a deployed provider)."""
    from menumotion_api.llm.claude_code_provider import MODEL as CLAUDE_CODE_MODEL
    from menumotion_api.llm.claude_code_provider import ClaudeCodeProvider

    return _agent_revision_gateway(
        store, "claude-code", CLAUDE_CODE_MODEL, ClaudeCodeProvider(), "claude-code-revision-v2"
    )


def opencode_revision_gateway(store: ProjectStore) -> Gateway:
    """Submit changes through the local OpenCode CLI with the same bounded contract."""
    from menumotion_api.llm.opencode_provider import MODEL as OPENCODE_MODEL
    from menumotion_api.llm.opencode_provider import OpencodeProvider

    return _agent_revision_gateway(
        store, "opencode", OPENCODE_MODEL, OpencodeProvider(), "opencode-revision-v2"
    )


def pending_batches(store: ProjectStore, owner_id: UUID) -> list[tuple[UUID, UUID]]:
    """Submitted change batches still waiting for their AI proposals."""
    with store.connection() as raw:
        conn: Any = raw
        rows = conn.execute(
            "SELECT b.project_id,b.id FROM change_batches b JOIN projects p ON p.id=b.project_id "
            "WHERE p.owner_id=%s AND (p.is_fixture OR p.is_published) AND p.status<>'deleting' "
            "AND b.state='pending' AND NOT coalesce((SELECT (e.payload->>'cancelled')::boolean "
            "FROM project_events e WHERE e.project_id=b.project_id "
            "AND e.event_type='operation.control' ORDER BY e.sequence DESC LIMIT 1),false) "
            "ORDER BY b.created_at LIMIT 5",
            (owner_id,),
        ).fetchall()
    return [(UUID(str(row["project_id"])), UUID(str(row["id"]))) for row in rows]

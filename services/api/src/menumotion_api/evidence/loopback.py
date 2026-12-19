"""Explicit host-only semantic previews, audited through the zero-cost local gateway."""

import base64
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from menumotion_agent.local_model import LocalModel

from menumotion_api.evidence.api import frozen_inputs, persist_bundle
from menumotion_api.evidence.local import (
    SYSTEM,
    SYSTEM_PUBLISHED,
    extract_local,
    page_extraction_model,
    selection_schema,
    validate_selection,
)
from menumotion_api.evidence.media import MAX_IMAGE, png_dimensions
from menumotion_api.evidence.rules import build, media_plan
from menumotion_api.llm.claude_code_provider import FREE, ClaudeCodeProvider
from menumotion_api.llm.claude_code_provider import MODEL as AGENT_MODEL
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.opencode_provider import MODEL as OPENCODE_AGENT_MODEL
from menumotion_api.llm.opencode_provider import OpencodeProvider
from menumotion_api.llm.types import (
    GatewayConfig,
    Prompt,
    ProviderRequest,
    ProviderResponse,
    Rates,
    Route,
    Stage,
    StageConfig,
    Usage,
    canonical,
    content_hash,
)
from menumotion_api.parsing_figures import profile_ids
from menumotion_api.planning_failure import PlanningStageError
from menumotion_api.projects import ProjectConflict, ProjectStore

__all__ = ["AGENT_MODEL", "OPENCODE_AGENT_MODEL", "create_local_preview", "reading_model"]


class LoopbackProvider:
    # The gateway's network flag denotes external provider access. This adapter
    # can only reach the fixed loopback endpoint validated by LocalModel.
    network = False

    def __init__(self, model: LocalModel, images: dict[str, str]):
        self.model = model
        self.images = images

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.model != self.model.name or request.stage != Stage.EVIDENCE:
            raise ValueError("Unexpected local model route")
        payload = json.loads(
            request.prompt.split("<<<UNTRUSTED_CONTEXT_JSON>>>\n", 1)[1].rsplit(
                "\n<<<END_UNTRUSTED_CONTEXT_JSON>>>", 1
            )[0]
        )
        images = [self.images[item["sha256"]] for item in payload["selected_images"]]
        page = json.loads(
            payload["page_request"]
            .split("<<<UNTRUSTED_PAGE_JSON>>>\n", 1)[1]
            .rsplit("\n<<<END_UNTRUSTED_PAGE_JSON>>>", 1)[0]
        )
        # The gateway renders the versioned system prompt first.
        system = SYSTEM_PUBLISHED if request.prompt.startswith(SYSTEM_PUBLISHED) else SYSTEM
        reply = self.model.chat(
            system,
            payload["page_request"],
            # Rebuilt from the page's own span IDs; the gateway already renders this
            # exact schema once as OUTPUT_SCHEMA_JSON, so the context no longer repeats it.
            selection_schema(page["candidate_spans"]),
            max_output_tokens=request.max_output_tokens,
            timeout=request.timeout_seconds,
            images=images or None,
        )
        total, cached = reply["prompt_eval_count"], reply.get("prompt_eval_cached_count", 0)
        if type(cached) is not int or not 0 <= cached <= total:
            raise ValueError("Invalid local cached usage")
        output = reply["message"]["content"]
        try:
            validate_selection(output, page["candidate_spans"])
        except ValueError:
            # Missing, duplicate or foreign IDs must not enter the successful cache.
            output = "{}"
        return ProviderResponse(
            stop_reason="stop",
            output=output,
            usage=Usage(
                input_tokens=total - cached,
                cache_read_input_tokens=cached,
                output_tokens=reply["eval_count"],
            ),
        )


@dataclass(frozen=True)
class AgentModel:
    """The local agent CLI route (owner, 2026-11-12): every AI step runs through the
    host's agent CLI until production providers replace it. One call reads a page."""

    name: str = AGENT_MODEL
    digest: str = "agent-cli:" + AGENT_MODEL
    context_tokens: int = 16384
    batch_bytes: int = 30000
    provider: str = "claude-code"


def is_agent(model_name: str) -> bool:
    return model_name in (AGENT_MODEL, OPENCODE_AGENT_MODEL)


class AuditedModel:
    def __init__(
        self,
        model: LocalModel | AgentModel,
        store: ProjectStore,
        project_id: UUID,
        owner_id: UUID,
        intake_hash: str,
        media: list[dict[str, Any]],
        images: dict[str, str],
        evaluation_run_id: str | None = None,
        gateway: Gateway | None = None,
        retry_count: int = 0,
    ):
        if type(retry_count) is not int or not 0 <= retry_count <= 3:
            raise ValueError("Evidence retry count must be between zero and three")
        self.retry_count = retry_count
        self.name, self.digest = model.name, model.digest
        self.context_tokens = model.context_tokens
        self.store, self.project_id, self.owner_id = store, project_id, owner_id
        self.intake_hash = intake_hash
        self.media = media
        self.evaluation_run_id = evaluation_run_id
        self.requests: list[str] = []
        self.batch_bytes = getattr(model, "batch_bytes", 4600)
        if gateway is not None:
            if images:
                raise ProjectConflict("Configured evidence routes currently accept text only")
            if Stage.EVIDENCE not in gateway.config.routes:
                raise ValueError("No evidence route configured")
            self.gateway = gateway
            return
        agent = isinstance(model, AgentModel)
        is_opencode = agent and getattr(model, "provider", "") == "opencode"
        if is_opencode:
            provider_name = "opencode"
            provider: Any = OpencodeProvider()
            version = "opencode-evidence-v1"
        elif agent:
            provider_name = "claude-code"
            provider = ClaudeCodeProvider()
            version = "claude-code-evidence-v1"
        else:
            provider_name = "ollama_loopback"
            assert isinstance(model, LocalModel)
            provider = LoopbackProvider(model, images)
            version = "installed-loopback-v2"
        self.gateway = Gateway(
            store,
            {provider_name: provider},
            GatewayConfig(
                version=version,
                # The agent CLI sends the page to its provider (owner-approved local route).
                allow_network=agent,
                routes={
                    Stage.EVIDENCE: StageConfig(
                        primary=Route(
                            provider=provider_name,
                            model=model.name,
                            effort="medium",
                            rates=FREE
                            if agent
                            else Rates(input=0, output=0, cache_read=0, cache_creation=0),
                        ),
                        max_attempts=2 if agent else 1,
                        timeout_seconds=120,
                        max_input_tokens=120000 if agent else 40000,
                        max_output_tokens=16000 if agent else 2048,
                        request_cap_microusd=0,
                    )
                },
            ),
        )

    def chat(
        self, system: str, context: str, schema: dict[str, Any], *, seed: int = 42
    ) -> dict[str, Any]:
        if seed != 42 or system not in {SYSTEM, SYSTEM_PUBLISHED}:
            raise ValueError("Only the versioned deterministic evidence prompt is supported")
        page = json.loads(
            context.split("<<<UNTRUSTED_PAGE_JSON>>>\n", 1)[1].rsplit(
                "\n<<<END_UNTRUSTED_PAGE_JSON>>>", 1
            )[0]
        )
        selected = [
            item
            for item in self.media
            if item["kind"] == "figure"
            or (item["source_sha256"] == page["source_sha256"] and item["page"] == page["page"])
        ]
        payload = {
            "page_request": context,
            "seed": seed,
            "model_digest": self.digest,
            "context_tokens": self.context_tokens,
            # No intake hash here: a page asks the same question before and after the
            # author's answers are saved, so the reading done right after ingestion is
            # answered from the gateway cache when Storyboard is pressed (2026-11-16).
            # The pack itself still records the intake hash it was built for.
            "selected_images": selected,
            "selection_contract_version": "exact-span-ids-v1",
        }
        if self.evaluation_run_id is not None:
            # Explicit local calibration requests must exercise inference anew;
            # this nonce is outside the source prompt actually sent to the model.
            payload["evaluation_run_id"] = self.evaluation_run_id
        response = self.gateway.run(
            self.project_id,
            self.owner_id,
            "local-evidence-"
            + content_hash({"payload": payload, "system": system})[7:]
            + (f"-retry-{self.retry_count}" if self.retry_count else ""),
            Stage.EVIDENCE,
            Prompt(
                # v4/v3 (2026-11-26): the span schema is sent once (OUTPUT_SCHEMA_JSON),
                # not repeated inside the context.
                version="evidence-local-semantic-v4-single-schema"
                if system == SYSTEM
                else "evidence-published-v3-single-schema",
                system=system,
            ),
            payload,
            page_extraction_model(page["candidate_spans"]),
        )
        if response["status"] not in {"succeeded", "cached"}:
            raise PlanningStageError("evidence", response)
        self.requests.append(str(response["id"]))
        with self.store.connection() as raw_conn:
            conn: Any = raw_conn
            usage = conn.execute(
                "SELECT coalesce(sum(tokens_in),0) AS inputs, "
                "coalesce(sum(tokens_out),0) AS outputs, "
                "coalesce(sum(extract(epoch FROM (finished_at-created_at))*1000000000),0) "
                "AS duration FROM llm_calls "
                "WHERE project_id=%s AND request_id=%s",
                (self.project_id, response["id"]),
            ).fetchone()
        return {
            "message": {"content": json.dumps(response["result"])},
            "prompt_eval_count": int(usage["inputs"]),
            "eval_count": int(usage["outputs"]),
            "total_duration": int(usage["duration"]),
        }


def reading_model(
    model_name: str, gateway: Gateway | None, *, images: bool = False
) -> LocalModel | AgentModel:
    """The model that reads the manuscript pages: a configured route, the agent CLI or a
    local Ollama model."""
    if gateway is not None:
        if images:
            raise ProjectConflict("Configured evidence routes currently accept text only")
        route = gateway.config.routes[Stage.EVIDENCE].primary
        return AgentModel(
            name=route.model,
            digest="configured:" + gateway.config.version,
            provider=route.provider,
        )
    if is_agent(model_name):
        if images:
            raise ProjectConflict("Figure images are not sent through the agent route yet")
        return AgentModel(
            name=model_name,
            digest=f"agent-cli:{model_name}",
            provider="opencode" if model_name == OPENCODE_AGENT_MODEL else "claude-code",
        )
    return replace(LocalModel.installed(model_name), context_tokens=8192)


def create_local_preview(
    project_id: UUID,
    intake_id: UUID,
    owner_id: UUID,
    store: ProjectStore,
    model_name: str,
    media_jobs: list[UUID] | None = None,
    evaluation_run_id: str | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
    *,
    gateway: Gateway | None = None,
    retry_count: int = 0,
) -> dict[str, Any]:
    with store.connection() as conn:
        intake, sources = frozen_inputs(conn, store, project_id, owner_id, intake_id)
    media, images = load_media(store, project_id, intake_id, owner_id, media_jobs or [])
    installed = reading_model(model_name, gateway, images=bool(images))
    if images:
        from menumotion_agent.local_model import local_request

        if "vision" not in local_request("/api/show", {"model": model_name}).get(
            "capabilities", []
        ):
            raise ProjectConflict("Selected media requires an already-installed vision model")
        installed = replace(installed, context_tokens=16384)
    model = AuditedModel(
        installed,
        store,
        project_id,
        owner_id,
        intake["content_hash"],
        media,
        images,
        evaluation_run_id,
        gateway,
        retry_count,
    )
    if isinstance(installed, AgentModel):
        agent_route = (
            any(provider.network for provider in gateway.providers.values())
            if gateway is not None
            else True
        )
        provider_label = installed.provider
    else:
        agent_route = False
        provider_label = "ollama_loopback"
    synthetic = bool(intake["document"]["report"].get("synthetic", True))
    proposal, diagnostics = extract_local(
        sources, model, progress=progress, published=not synthetic
    )
    if not model.requests:
        raise ProjectConflict("Frozen intake contains no extractable manuscript pages")
    result = build(
        sources,
        proposal,
        synthetic=synthetic,
        mode="local_semantic_preview",
        intake_ready=True,
    )
    result.update(
        mode="local_semantic_preview",
        intake_hash=intake["content_hash"],
        profile_ids=profile_ids(sources),
        media_plan=media_plan(sources, proposal),
        inference={
            "provider": provider_label,
            "model": model.name,
            "model_digest": model.digest,
            "request_ids": model.requests,
            "diagnostics": diagnostics,
            "external_provider_calls": agent_route,
            **({"financial_cost_microusd": 0} if gateway is None else {}),
            "selected_media": media,
        },
    )
    # Source-selected claims remain scientifically unreviewed. The shared builder
    # preserves unresolved fields and planning_ready=false for both preview modes.
    canonical(result)
    return persist_bundle(
        project_id, intake_id, owner_id, store, intake, UUID(model.requests[0]), result
    )


def load_media(
    store: ProjectStore, project_id: UUID, intake_id: UUID, owner_id: UUID, jobs: list[UUID]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    if len(jobs) > 4 or len(set(jobs)) != len(jobs):
        raise ValueError("Select at most four distinct media jobs")
    media: list[dict[str, Any]] = []
    images: dict[str, str] = {}
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        frozen_inputs(conn, store, project_id, owner_id, intake_id)
        for job in jobs:
            rows = conn.execute(
                "SELECT m.source_item_id,m.document,a.object_key,a.sha256 "
                "FROM evidence_media_items m JOIN evidence_media_runs r "
                "ON r.id=m.run_id AND r.project_id=m.project_id JOIN artifacts a "
                "ON a.project_id=m.project_id AND a.id=m.artifact_id "
                "WHERE r.project_id=%s AND r.intake_id=%s AND r.job_id=%s ORDER BY m.ordinal",
                (project_id, intake_id, job),
            ).fetchall()
            if not rows:
                raise ProjectConflict("Selected media does not belong to this frozen intake")
            for row in rows:
                if len(media) == 4:
                    raise ValueError("Select at most four prepared images")
                response = store.store.get_object(store.settings.s3_bucket, row["object_key"])
                try:
                    raw = response.read(MAX_IMAGE + 1)
                finally:
                    response.close()
                    response.release_conn()
                if "sha256:" + hashlib.sha256(raw).hexdigest() != row["sha256"]:
                    raise ProjectConflict("Prepared media checksum differs")
                png_dimensions(raw)
                images[row["sha256"]] = base64.b64encode(raw).decode("ascii")
                media.append(
                    {
                        "job_id": str(job),
                        "source_id": str(row["source_item_id"]),
                        "source_sha256": row["document"]["source_sha256"],
                        "sha256": row["sha256"],
                        "kind": row["document"]["kind"],
                        "page": row["document"]["page"],
                        "box": row["document"]["box"],
                    }
                )
    if sum(len(value) for value in images.values()) > 8 * 1024 * 1024:
        raise ValueError("Selected encoded images exceed the local model input limit")
    return media, images

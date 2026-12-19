"""Durable local gateway: reserve before dispatch; validate and reconcile before reuse."""

import json
import logging
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from menumotion_api.llm.skills import locked_note, prompt_note, stage_for
from menumotion_api.llm.types import (
    MAX_BYTES,
    MESSAGES,
    Access,
    GatewayConfig,
    ImageInput,
    Prompt,
    Provider,
    ProviderFailure,
    ProviderRequest,
    ProviderResponse,
    Route,
    Stage,
    StageConfig,
    Usage,
    canonical,
    content_hash,
)
from menumotion_api.llm.validation import repair_prompt, validation_issues
from menumotion_api.operation_control import OperationCancelled, check_operation
from menumotion_api.projects import (
    ProjectConflict,
    ProjectNotFound,
    ProjectStore,
    local_input_allowed,
)

# Failures worth retrying under the same request key (nothing was answered).
logger = logging.getLogger(__name__)
RETRYABLE = {"unavailable", "deadline", "cancelled"}


class GatewayConflict(ProjectConflict):
    pass


class Gateway:
    def __init__(
        self,
        store: ProjectStore,
        providers: dict[str, Provider],
        config: GatewayConfig | None = None,
    ):
        self.store, self.providers = store, dict(providers)
        self.config = config or GatewayConfig()

    def budget(self, conn: Any, project_id: UUID) -> dict[str, Any]:
        row = conn.execute(
            "SELECT bool_and(c.is_simulated) AS simulated,"
            "coalesce(sum(CASE WHEN l.kind='charge' "
            "THEN l.amount_microusd ELSE 0 END),0) AS spent,"
            "coalesce(sum(CASE WHEN l.kind='reserve' THEN l.amount_microusd "
            "WHEN l.kind='release' THEN -l.amount_microusd ELSE 0 END),0) AS held "
            "FROM budget_ledger l JOIN llm_calls c "
            "ON c.id=l.llm_call_id AND c.project_id=l.project_id "
            "WHERE l.project_id=%s AND c.request_id IS NOT NULL",
            (project_id,),
        ).fetchone()
        cap = conn.execute(
            "SELECT llm_cap_microusd FROM projects WHERE id=%s", (project_id,)
        ).fetchone()
        return {
            "spent_microusd": int(row["spent"]),
            "held_microusd": int(row["held"]),
            "cap_microusd": cap["llm_cap_microusd"],
            "is_simulated": row["simulated"] is not False,
        }

    def outcome(self, project_id: UUID, request_id: UUID, owner_id: UUID) -> dict[str, Any]:
        with self.store.connection() as raw_conn:
            conn: Any = raw_conn
            self.store.lock_project(conn, project_id, owner_id)
            row = conn.execute(
                "SELECT id,status,result,error_code,message,validation_issues FROM llm_requests "
                "WHERE id=%s AND project_id=%s",
                (request_id, project_id),
            ).fetchone()
            if row is None:
                raise ProjectNotFound("Gateway request not found")
            simulated = conn.execute(
                "SELECT bool_and(is_simulated) AS simulated FROM llm_calls "
                "WHERE project_id=%s AND request_id=%s",
                (project_id, request_id),
            ).fetchone()["simulated"]
            return {
                **dict(row),
                "is_simulated": simulated is not False,
                "budget": self.budget(conn, project_id),
            }

    @staticmethod
    def event(
        conn: Any, project_id: UUID, kind: str, request_id: UUID, code: str | None = None
    ) -> None:
        conn.execute(
            "INSERT INTO project_events(project_id,event_type,payload) VALUES (%s,%s,%s)",
            (
                project_id,
                "llm." + kind,
                Jsonb(
                    {
                        "request_id": str(request_id),
                        "status": kind,
                        "code": code,
                        "is_simulated": conn.execute(
                            "SELECT bool_and(is_simulated) IS NOT FALSE AS simulated "
                            "FROM llm_calls WHERE project_id=%s AND request_id=%s",
                            (project_id, request_id),
                        ).fetchone()["simulated"],
                    }
                ),
            ),
        )

    def run(
        self,
        project_id: UUID,
        owner_id: UUID,
        key: str,
        stage: Stage,
        prompt: Prompt,
        context: dict[str, Any],
        output: type[BaseModel],
        *,
        images: tuple[ImageInput, ...] = (),
        skills: tuple[str, ...] = (),
        locked: bool = False,
    ) -> dict[str, Any]:
        if len(images) > 8:
            raise ValueError("At most eight image attachments are supported per request")
        if output.model_config.get("extra") != "forbid":
            raise ValueError("Gateway output schemas must forbid extra fields")
        config = self.config.routes.get(stage)
        if config is None:
            raise ValueError("No route configured for this stage")
        schema = output.model_json_schema()
        # Callers name the root skill a stage follows; only the host routing file can
        # unlock tools, and ``locked`` keeps a call tool-free regardless (the combined
        # plan's scenes part, token plan 7.7). Locked calls that name a skill carry its
        # core rules and map as guidance; locked calls without one are as before.
        access: Access = (
            "skills_web" if skills and self.config.detailed_skills and not locked else "locked"
        )
        skill_stage = stage_for(skills) if skills else None
        note = prompt_note(skills) if access == "skills_web" else locked_note(skills)
        rendered = (
            prompt.system
            + note
            + "OUTPUT_SCHEMA_JSON\n"
            + canonical(schema).decode()
            + "\n<<<UNTRUSTED_CONTEXT_JSON>>>\n"
            + canonical(context).decode()
            + "\n<<<END_UNTRUSTED_CONTEXT_JSON>>>"
        )
        # Bytes are a deliberately conservative local input-token bound. A real
        # adapter must enforce the normalized token limits and transport timeout.
        if len(rendered.encode()) > min(MAX_BYTES, config.max_input_tokens):
            raise ValueError("Prompt exceeds the conservative input limit")
        if not 8 <= len(key) <= 128 or not key.replace("-", "").replace("_", "").isalnum():
            raise ValueError(
                "Use an idempotency key of 8–128 letters, digits, underscores or hyphens"
            )
        self.recover_expired(project_id, owner_id)
        with self.store.connection() as raw_conn:
            conn: Any = raw_conn
            project = self.store.lock_project(conn, project_id, owner_id)
            check_operation(conn, project_id)
            if not local_input_allowed(project) or project.status == "deleting":
                raise GatewayConflict(
                    "Only active synthetic or published-paper gateway requests are enabled"
                )
            identity = content_hash(
                {
                    "stage": stage,
                    "prompt": prompt.model_dump(),
                    "context": context,
                    "images": [{"name": image.name, "sha256": image.sha256} for image in images],
                    "schema": schema,
                    "routing": self.config.identity(),
                    # Only unlocked calls add a field, so locked cache keys stay unchanged.
                    **(
                        {"access": access, "skills": list(skills), "note": content_hash(note)}
                        if skills
                        else {}
                    ),
                    "revision": project.job_revision,
                }
            )
            cached = None
            previous = conn.execute(
                "SELECT *, clock_timestamp()>=deadline AS expired "
                "FROM llm_requests WHERE project_id=%s AND idempotency_key=%s",
                (project_id, key),
            ).fetchone()
            if previous and previous["status"] == "running" and previous.get("expired"):
                self.recover_expired(project_id, owner_id)
                previous = conn.execute(
                    "SELECT * FROM llm_requests WHERE id=%s",
                    (previous["id"],),
                ).fetchone()
            if previous and previous["status"] == "failed" and previous["error_code"] in RETRYABLE:
                # A temporary failure (model service unavailable, e.g. a usage limit) is not
                # an answer: keep it for the audit trail under a marked key and start a fresh
                # request, so retrying later really calls the model again.
                conn.execute(
                    "UPDATE llm_requests SET idempotency_key=idempotency_key||%s WHERE id=%s",
                    (f"~retry-{str(previous['id'])[:8]}", previous["id"]),
                )
                previous = None
            if previous:
                if previous["cache_key"] != identity:
                    raise GatewayConflict(
                        "Request key was used for different input or configuration"
                    )
                if previous["status"] == "running":
                    raise GatewayConflict("This gateway request is already running")
                request_id = previous["id"]
            else:
                running_dup = conn.execute(
                    "SELECT *, clock_timestamp()>=deadline AS expired FROM llm_requests "
                    "WHERE project_id=%s AND cache_key=%s AND status='running'",
                    (project_id, identity),
                ).fetchone()
                if running_dup:
                    if running_dup.get("expired"):
                        self.recover_expired(project_id, owner_id)
                    else:
                        raise GatewayConflict("Identical gateway input is already running")
                cached = conn.execute(
                    "SELECT result FROM llm_cache WHERE project_id=%s AND cache_key=%s",
                    (project_id, identity),
                ).fetchone()
                if cached:
                    output.model_validate_json(canonical(cached["result"]), strict=True)
                request_id = uuid4()
                conn.execute(
                    "INSERT INTO llm_requests (id,project_id,idempotency_key,cache_key,"
                    "target_revision,stage,prompt_version,schema_hash,"
                    "status,result,deadline,finished_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp()+%s,%s)",
                    (
                        request_id,
                        project_id,
                        key,
                        identity,
                        project.job_revision,
                        stage,
                        prompt.version,
                        content_hash(schema),
                        "cached" if cached else "running",
                        Jsonb(cached["result"]) if cached else None,
                        timedelta(seconds=config.timeout_seconds),
                        conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
                        if cached
                        else None,
                    ),
                )
                self.event(conn, project_id, "cached" if cached else "started", request_id)
            should_call = not previous and not cached
        if not should_call:
            return self.outcome(project_id, request_id, owner_id)
        attempt_prompt = rendered
        issues: list[dict[str, str]] = []
        routes = (config.primary, *config.fallbacks)
        route_index = 0
        for attempt in range(1, config.max_attempts + 1):
            route = routes[route_index]
            try:
                call_id, timeout_seconds = self.reserve(
                    project_id, owner_id, request_id, attempt, route, config
                )
            except OperationCancelled:
                break
            except GatewayConflict as error:
                failure_code = str(error)
                self.fail(
                    project_id,
                    owner_id,
                    request_id,
                    failure_code if failure_code in MESSAGES else "budget_cap",
                )
                break
            reply: ProviderResponse | None = None
            sent, retryable = True, False
            usage: Usage | None = None
            code: str | None = None
            try:
                provider = self.providers.get(route.provider)
                if provider is None or (provider.network and not self.config.allow_network):
                    raise ProviderFailure(sent=False, retryable=True)
                if images and not getattr(provider, "supports_images", False):
                    raise ProviderFailure(sent=False)
                request = ProviderRequest(
                    stage=stage,
                    model=route.model,
                    effort=route.effort,
                    prompt=attempt_prompt,
                    output_schema=schema,
                    max_input_tokens=config.max_input_tokens,
                    max_output_tokens=config.max_output_tokens,
                    timeout_seconds=timeout_seconds,
                    images=images,
                    access=access,
                    skill_stage=skill_stage if access == "skills_web" else None,
                )
                returned = provider.generate(request)
                reply = ProviderResponse.model_validate(returned.model_dump(), strict=True)
                usage = reply.usage
            except ProviderFailure as error:
                sent, retryable, usage = error.sent, error.retryable, error.usage
                code = (
                    "unavailable" if not error.sent or error.usage is not None else "unknown_usage"
                )
            except Exception:
                # Provider diagnostics may contain private source text or credentials.
                # Persist only a normalized status, never a raw exception/response.
                code = "unknown_usage"
            result = None
            if reply:
                if reply.stop_reason == "tool_use" or reply.tool_calls:
                    code = "tool_use"
                elif reply.stop_reason not in {"end_turn", "stop"}:
                    code = reply.stop_reason
                else:
                    try:
                        if reply.output is None:
                            raise ValueError("Missing output")
                        value = json.loads(
                            reply.output,
                            parse_constant=lambda _: invalid_number(),
                            object_pairs_hook=unique_pairs,
                        )
                        if len(canonical(value)) > MAX_BYTES:
                            raise ValueError("Output exceeds limit")
                        result = output.model_validate_json(reply.output, strict=True).model_dump(
                            mode="json"
                        )
                    except (ValueError, ValidationError) as error:
                        code = "invalid_output"
                        issues = validation_issues(error, schema)
                        corrected = repair_prompt(
                            rendered, issues, min(MAX_BYTES, config.max_input_tokens)
                        )
                        retryable = corrected is not None
                        if corrected is not None:
                            attempt_prompt = corrected
            with self.store.connection() as conn:
                self.store.lock_project(conn, project_id, owner_id)
                conn.execute(
                    "UPDATE llm_requests SET validation_issues=%s "
                    "WHERE id=%s AND project_id=%s AND status='running'",
                    (Jsonb(issues if result is None else []), request_id, project_id),
                )
            code = self.settle(
                project_id,
                owner_id,
                request_id,
                call_id,
                route,
                config,
                usage,
                sent,
                code,
                result,
                reply.stop_reason if reply else None,
            )
            if code is None:
                break
            if attempt < config.max_attempts:
                if code in config.fallback_on and route_index + 1 < len(routes):
                    route_index += 1
                    continue
                if retryable and code in {"unavailable", "invalid_output", "unknown_usage"}:
                    continue
            self.fail(project_id, owner_id, request_id, code)
            break
        return self.outcome(project_id, request_id, owner_id)

    def reserve(
        self,
        project_id: UUID,
        owner_id: UUID,
        request_id: UUID,
        attempt: int,
        route: Route,
        config: StageConfig,
    ) -> tuple[UUID, int]:
        amount = config.reservation(route)
        with self.store.connection() as raw_conn:
            conn: Any = raw_conn
            project = self.store.lock_project(conn, project_id, owner_id)
            check_operation(conn, project_id)
            request = conn.execute(
                "SELECT *,clock_timestamp()>=deadline AS expired, "
                "greatest(1,ceil(extract(epoch FROM (deadline-clock_timestamp())))) AS remaining "
                "FROM llm_requests "
                "WHERE id=%s AND project_id=%s FOR UPDATE",
                (request_id, project_id),
            ).fetchone()
            if request["status"] != "running" or request["expired"]:
                raise GatewayConflict("deadline")
            if project.job_revision != request["target_revision"]:
                raise GatewayConflict("revision_changed")
            request_used = conn.execute(
                "SELECT coalesce(sum(cost_microusd + CASE WHEN status='reserved' "
                "THEN reserved_microusd ELSE 0 END),0) AS used FROM llm_calls "
                "WHERE project_id=%s AND request_id=%s",
                (project_id, request_id),
            ).fetchone()["used"]
            # Only the per-request bound remains: it stops one runaway call (a bug), not
            # the author's spending. No project cap (owner, 2026-11-12, plan 5.6.5).
            if request_used + amount > config.request_cap_microusd:
                raise GatewayConflict("budget_cap")
            call_id = uuid4()
            conn.execute(
                "INSERT INTO llm_calls (id,project_id,stage,model,prompt_version,request_id,"
                "attempt,provider,effort,status,reserved_microusd,is_simulated) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'reserved',%s,%s)",
                (
                    call_id,
                    project_id,
                    request["stage"],
                    route.model,
                    request["prompt_version"],
                    request_id,
                    attempt,
                    route.provider,
                    route.effort,
                    amount,
                    not getattr(self.providers.get(route.provider), "network", False),
                ),
            )
            conn.execute(
                "INSERT INTO budget_ledger "
                "(id,project_id,llm_call_id,kind,amount_microusd,idempotency_key) "
                "VALUES (%s,%s,%s,'reserve',%s,%s)",
                (uuid4(), project_id, call_id, amount, f"llm-{call_id}-reserve"),
            )
            return call_id, min(
                config.attempt_timeout_seconds or config.timeout_seconds,
                int(request["remaining"]),
            )

    def settle(
        self,
        project_id: UUID,
        owner_id: UUID,
        request_id: UUID,
        call_id: UUID,
        route: Route,
        config: StageConfig,
        usage: Usage | None,
        sent: bool,
        code: str | None,
        result: dict[str, Any] | None,
        stop_reason: str | None,
    ) -> str | None:
        with self.store.connection() as raw_conn:
            conn: Any = raw_conn
            project = self.store.lock_project(conn, project_id, owner_id)
            request = conn.execute(
                "SELECT *,clock_timestamp()>=deadline AS expired FROM llm_requests "
                "WHERE id=%s AND project_id=%s FOR UPDATE",
                (request_id, project_id),
            ).fetchone()
            call = conn.execute(
                "SELECT * FROM llm_calls WHERE id=%s AND project_id=%s FOR UPDATE",
                (call_id, project_id),
            ).fetchone()
            if request["status"] != "running" or call["status"] != "reserved":
                return "deadline"
            confirmed = usage is not None
            if usage and (
                usage.total_input > config.max_input_tokens
                or usage.output_tokens > config.max_output_tokens
            ):
                # Counts only (no content), so a discarded answer can be diagnosed.
                logger.warning(
                    "Usage over the declared limits: stage=%s input=%s/%s output=%s/%s",
                    request["stage"],
                    usage.total_input,
                    config.max_input_tokens,
                    usage.output_tokens,
                    config.max_output_tokens,
                )
                # Retain measured tokens even when the response exceeds its limits.
                code = "usage_limit"
            cost = (
                route.rates.cost(usage)
                if usage is not None
                else call["reserved_microusd"]
                if sent
                else 0
            )
            if cost > call["reserved_microusd"]:
                cost, code = call["reserved_microusd"], "usage_limit"
            if project.job_revision != request["target_revision"]:
                code = "revision_changed"
            elif request["expired"]:
                code = "deadline"
            self.account(conn, project_id, call_id, cost, call["reserved_microusd"])
            tokens = usage or Usage()
            conn.execute(
                "UPDATE llm_calls SET status=%s,error_code=%s,tokens_in=%s,tokens_out=%s,"
                "cache_read_input_tokens=%s,cache_creation_input_tokens=%s,cost_microusd=%s,"
                "usage_confirmed=%s,stop_reason=%s,finished_at=clock_timestamp() WHERE id=%s",
                (
                    code or "succeeded",
                    code,
                    tokens.total_input,
                    tokens.output_tokens,
                    tokens.cache_read_input_tokens,
                    tokens.cache_creation_input_tokens,
                    cost,
                    confirmed,
                    stop_reason,
                    call_id,
                ),
            )
            if code is None and result is not None:
                conn.execute(
                    "UPDATE llm_requests SET status='succeeded',result=%s,"
                    "finished_at=clock_timestamp() WHERE id=%s",
                    (Jsonb(result), request_id),
                )
                conn.execute(
                    "INSERT INTO llm_cache (project_id,cache_key,call_id,result) "
                    "VALUES (%s,%s,%s,%s)",
                    (project_id, request["cache_key"], call_id, Jsonb(result)),
                )
                self.event(conn, project_id, "succeeded", request_id)
            return code

    @staticmethod
    def account(conn: Any, project_id: UUID, call_id: UUID, cost: int, reserved: int) -> None:
        for kind, amount in (("charge", cost), ("release", reserved)):
            conn.execute(
                "INSERT INTO budget_ledger "
                "(id,project_id,llm_call_id,kind,amount_microusd,idempotency_key) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (uuid4(), project_id, call_id, kind, amount, f"llm-{call_id}-{kind}"),
            )

    def fail(self, project_id: UUID, owner_id: UUID, request_id: UUID, code: str) -> None:
        with self.store.connection() as raw_conn:
            conn: Any = raw_conn
            self.store.lock_project(conn, project_id, owner_id)
            row = conn.execute(
                "UPDATE llm_requests SET status='failed',error_code=%s,message=%s,"
                "finished_at=clock_timestamp() WHERE id=%s AND project_id=%s "
                "AND status='running' RETURNING id",
                (code, MESSAGES[code], request_id, project_id),
            ).fetchone()
            if row:
                self.event(conn, project_id, "failed", request_id, code)

    def recover_expired(self, project_id: UUID, owner_id: UUID) -> int:
        """Explicit recovery charges worst-case usage; it never refunds unknown spend."""
        recovered = 0
        with self.store.connection() as raw_conn:
            conn: Any = raw_conn
            self.store.lock_project(conn, project_id, owner_id)
            requests = conn.execute(
                "SELECT id FROM llm_requests WHERE project_id=%s AND status='running' "
                "AND deadline<=clock_timestamp() FOR UPDATE",
                (project_id,),
            ).fetchall()
            for request in requests:
                for call in conn.execute(
                    "SELECT * FROM llm_calls WHERE project_id=%s AND request_id=%s "
                    "AND status='reserved' FOR UPDATE",
                    (project_id, request["id"]),
                ).fetchall():
                    self.account(
                        conn,
                        project_id,
                        call["id"],
                        call["reserved_microusd"],
                        call["reserved_microusd"],
                    )
                    conn.execute(
                        "UPDATE llm_calls SET status='deadline',error_code='deadline',"
                        "cost_microusd=reserved_microusd,finished_at=clock_timestamp() WHERE id=%s",
                        (call["id"],),
                    )
                conn.execute(
                    "UPDATE llm_requests SET status='failed',error_code='deadline',message=%s,"
                    "finished_at=clock_timestamp() WHERE id=%s",
                    (MESSAGES["deadline"], request["id"]),
                )
                self.event(conn, project_id, "failed", request["id"], "deadline")
                recovered += 1
        return recovered


def invalid_number() -> None:
    raise ValueError("Non-finite output")


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate output key")
        result[key] = value
    return result

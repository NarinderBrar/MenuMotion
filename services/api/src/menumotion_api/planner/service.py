"""Task 3.3 orchestration: one combined gateway call, deterministic rules, revision 1.

Planning reads only an owned, ``planning_ready`` evidence bundle and its frozen
intake. The model output is never trusted: it is validated against the catalog and
evidence rules, then assembled into shared contracts by code. The result is an
unapproved draft revision; approval gates are untouched.
"""

import json
import logging
import re
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from menumotion_api.evidence.api import frozen_inputs
from menumotion_api.figure_workflow import initial_workflow, normalize_treatment
from menumotion_api.frozen_data import frozen_rows
from menumotion_api.intake_rules import Outputs, text_of
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.skills import DIRECTOR
from menumotion_api.llm.types import Stage, canonical, content_hash
from menumotion_api.operation_control import check_operation
from menumotion_api.planner.assemble import assemble_document, scoped_issues
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.contracts import (
    Catalog,
    KeyTopic,
    KeyTopicsProposal,
    LabProposal,
    PageProposal,
    PlanProposal,
    ProposedPage,
    ProposedScene,
    ProposedSection,
    ScenesProposal,
    ValidatedPlan,
)
from menumotion_api.planner.custom_plan import PROMPT as CUSTOM_PROMPT
from menumotion_api.planner.custom_plan import TOPICS_PROMPT, CustomStoryboard, scoped_storyboard
from menumotion_api.planner.figure_analysis import inspect_figures
from menumotion_api.planner.guards import scan_untrusted
from menumotion_api.planner.instructions import parse_instructions
from menumotion_api.planner.layout_repair import failed_fields, repair_layout
from menumotion_api.planner.numeric_check import numeric_issues
from menumotion_api.planner.prompt import (
    PROMPT_VERSION,
    offered_catalog,
    planning_context,
    prefix_digest,
    system_prompt,
)
from menumotion_api.planner.rules import validate_plan
from menumotion_api.planner.scene_repair import (
    cite_shown_figures,
    repair_scenes,
    require_renderable_scenes,
    scene_errors,
)
from menumotion_api.planner.scientific_skills import skill_provenance as scientific_skill_provenance
from menumotion_api.planner.source_review import source_review
from menumotion_api.planner.video_skills import skill_provenance
from menumotion_api.planning_failure import PlanningStageError
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore
from menumotion_api.results.service import bind_scene_results, resolve_in_connection
from menumotion_api.revisions import append_revision
from menumotion_specs.models import (
    Author,
    ClaimEvidence,
    EvidencePack,
    FigureEvidence,
    Issue,
    ResearchBrief,
    SceneSpec,
)

logger = logging.getLogger(__name__)

PLANNER_VERSION = "planner-local-v1"
PLACEHOLDER_AUTHOR = Author(name="Synthetic fixture author (unconfirmed)")
PARAMETER_TABLE = re.compile(
    r"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(?:parameter tables?|table\s+\d+[.:]\s.*\bparameters?\b)\s*:?\s*$"
)


def has_parameter_table(sources: list[dict[str, Any]]) -> bool:
    """A manuscript heading line naming a parameter table (not a passing mention)."""
    return any(
        PARAMETER_TABLE.search(chunk["text"])
        for source in sources
        if source["role"] == "manuscript"
        for chunk in source["report"].get("chunks", [])
    )


def assembled_scenes(document: dict[str, Any]) -> list[SceneSpec]:
    """Scenes of an assembled storyboard. Sealed documents are always valid; a scene that
    is not (only test stubs) is left out of the source review instead of failing planning."""
    scenes = []
    for scene in document["storyboard"]["scenes"]:
        try:
            scenes.append(SceneSpec.model_validate(scene))
        except ValidationError:
            continue
    return scenes


def planning_inputs(
    conn: Any,
    store: ProjectStore,
    project_id: UUID,
    owner_id: UUID,
    pack_id: UUID,
    statuses: frozenset[str] = frozenset({"planning"}),
) -> dict[str, Any]:
    check_operation(conn, project_id)
    row = conn.execute(
        "SELECT * FROM evidence_packs WHERE project_id=%s AND id=%s", (project_id, pack_id)
    ).fetchone()
    if row is None:
        raise ProjectNotFound("Evidence bundle not found")
    document = row["document"]
    if document.get("planning_ready") is not True or document.get("approved") is not False:
        raise ProjectConflict("Planning requires a planning-ready, unapproved evidence bundle")
    intake, sources = frozen_inputs(conn, store, project_id, owner_id, row["intake_id"], statuses)
    if intake["content_hash"] != document.get("intake_hash", intake["content_hash"]):
        raise ProjectConflict("The frozen intake changed after evidence construction")
    instructions = [text_of(item["report"]) for item in sources if item["role"] == "instructions"]
    if len(instructions) > 1:
        raise ProjectConflict("Planning requires at most one frozen instructions file")
    frozen_report = intake["document"]["report"]
    # 3.10.2b: typed instructions stand in for a file; the frozen intake holds them.
    typed = "\n\n".join(
        str(text) for text in (frozen_report.get("instructions") or {}).values() if text
    )
    if not instructions and not typed:
        raise ProjectConflict("Planning requires instructions in the frozen intake")
    return {
        "bundle": dict(row),
        "intake": intake,
        "sources": sources,
        "pack": EvidencePack.model_validate(document["pack"], strict=True),
        "brief": ResearchBrief.model_validate(document["brief"], strict=True),
        "instructions": instructions[0] if instructions else typed,
        "intake_report": frozen_report,
        "synthetic": bool(intake["document"]["report"].get("synthetic", True)),
    }


def check_numeric(
    project_id: UUID, owner_id: UUID, pack_id: UUID, store: ProjectStore
) -> list[Issue]:
    """Read-only pre-plan check: no gateway and no persistence."""
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, owner_id)
        inputs = planning_inputs(conn, store, project_id, owner_id, pack_id)
        return numeric_issues(inputs["pack"], frozen_rows(conn, store, project_id, inputs))


def untrusted_texts(pack: EvidencePack, sources: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Manuscript page text and accepted statements, scanned as data for injected commands."""
    texts: list[tuple[str, str]] = []
    for source in sources:
        if source["role"] != "manuscript":
            continue
        pages: dict[int, list[str]] = {}
        for chunk in source["report"].get("chunks", []):
            page = int(chunk.get("anchor", {}).get("page", 0))
            pages.setdefault(page, []).append(chunk["text"])
        texts += [
            (f"sources/{source['path']}/page/{page}", " ".join(parts))
            for page, parts in sorted(pages.items())
        ]
    texts += [
        (f"evidence/{item.id}", item.statement)
        for item in pack.items
        if isinstance(item, ClaimEvidence)
    ]
    return texts


PARTS: tuple[tuple[str, type[BaseModel]], ...] = (
    ("key_topics", KeyTopicsProposal),
    ("scenes", ScenesProposal),
    ("lab", LabProposal),
    ("page", PageProposal),
)


def selected_parts(outputs: Outputs) -> tuple[tuple[str, type[BaseModel]], ...]:
    return tuple(
        (part, model)
        for part, model in PARTS
        if (part != "lab" or outputs.lab) and (part != "page" or outputs.page)
    )


def schema_size(model: type[BaseModel]) -> int:
    schema = model.model_json_schema()
    return max(len(canonical(schema)), len(json.dumps(schema).encode()))


def outline(scenes: ScenesProposal) -> list[dict[str, Any]]:
    return [
        {
            "id": scene.id,
            "title": scene.title,
            "evidence_label": scene.evidence_label,
            "template": scene.template,
            "evidence_ids": scene.evidence_ids,
        }
        for scene in scenes.scenes
    ]


def known_topics(topics: KeyTopicsProposal, context: dict[str, Any]) -> list[KeyTopic]:
    """Keep only IDs that the model was actually shown; drop empty topics."""
    evidence = context.get("evidence", {})
    claims = {item["id"] for item in evidence.get("claims", [])}
    datasets = {item["id"] for item in evidence.get("datasets", [])}
    kept = []
    for topic in topics.topics:
        claim_ids = [identity for identity in topic.claim_ids if identity in claims]
        if claim_ids:
            kept.append(
                topic.model_copy(
                    update={
                        "claim_ids": claim_ids,
                        "dataset_ids": [i for i in topic.dataset_ids if i in datasets],
                    }
                )
            )
    return kept


def combined_proposal(
    gateway: Gateway,
    project_id: UUID,
    owner_id: UUID,
    key: str,
    catalog: Catalog,
    context: dict[str, Any],
    outline_reserve: int,
    progress: Callable[[str], None] | None = None,
    *,
    detailed: bool = False,
) -> tuple[PlanProposal, dict[str, str], list[KeyTopic]]:
    """Plan key topics and scenes, then only the requested lab/page outputs.

    Detailed projects plan their scenes locked, guided by the director skill's core rules
    and map (llm/skills.py).
    """
    wanted = Outputs.model_validate(context.get("outputs", {}))
    # The figure schema changed; explicit retries must not reuse the old failed request.
    request_key = (
        f"{key}-custom-v1"
        if detailed
        else (f"{key}-outputs-v2-animatic-v3" if "outputs" in context else key)
    )
    stages = {
        "key_topics": Stage.KEY_CLAIMS,
        "scenes": Stage.PLAN,
        "lab": Stage.LAB,
        "page": Stage.PAGE,
    }
    results: dict[str, Any] = {}
    request_ids: dict[str, str] = {}
    topics: list[KeyTopic] = []
    for part, model in selected_parts(wanted):
        if progress:
            progress(
                {
                    "key_topics": "Selecting key topics",
                    "scenes": "Writing video scenes",
                    "lab": "Planning interactive lab",
                    "page": "Writing research page",
                }[part]
            )
        part_context = dict(context)
        if part != "key_topics":
            part_context["key_topics"] = [topic.model_dump(mode="json") for topic in topics]
        if part in {"lab", "page"}:
            sketch = (
                [
                    {"id": s.id, "title": s.title, "evidence_ids": s.evidence_ids}
                    for s in results["scenes"].scenes
                ]
                if detailed
                else outline(ScenesProposal.model_validate(results["scenes"]))
            )
            while sketch and len(canonical(sketch)) > outline_reserve:
                sketch = sketch[:-1]
            part_context["scene_outline"] = sketch
        custom = detailed and part == "scenes"
        if custom:
            model = scoped_storyboard(part_context)
        # Token plan 7.7 (owner, 2026-11-21): the scenes part runs locked, like the lab
        # and page parts, with the director's core rules and skill map as guidance.
        extra: dict[str, Any] = (
            {"skills": (DIRECTOR,), "locked": True} if detailed and part == "scenes" else {}
        )
        response = gateway.run(
            project_id,
            owner_id,
            f"{request_key}-{part}",
            stages[part],
            CUSTOM_PROMPT
            if custom
            else TOPICS_PROMPT
            if detailed and part == "key_topics"
            else system_prompt(catalog, part),
            part_context,
            model,
            **extra,
        )
        if response["status"] not in {"succeeded", "cached"}:
            raise PlanningStageError(part, response)
        results[part] = model.model_validate_json(canonical(response["result"]), strict=True)
        request_ids[part] = str(response["id"])
        if part == "key_topics":
            topics = known_topics(results[part], context)
    scenes_part = results["scenes"]
    # ProjectSpec requires page metadata even when no research page is requested.
    # Keep only a deterministic video link, without a research-page model call.
    page = (
        results["page"].page
        if wanted.page
        else ProposedPage(
            title=scenes_part.scenes[0].title,
            sections=[ProposedSection(kind="video", title="Video")],
        )
    )
    proposal = PlanProposal(
        scenes=[
            scene.proposed() if detailed else ProposedScene.model_validate(scene.model_dump())
            for scene in scenes_part.scenes
        ],
        lab=results["lab"].lab if wanted.lab else None,
        page=page,
        notes=scenes_part.notes,
        coverage=scenes_part.coverage,
    )
    return proposal, request_ids, topics


def figures_to_inspect(
    pack: EvidencePack,
    treatments: Mapping[str, str],
    gateway: Any,
    *,
    detailed: bool = False,
) -> set[str]:
    """Figure IDs whose images the planner analyses before writing scenes.

    Detailed visuals inspect every kept figure (and require the route). Otherwise only
    figures the author chose to recreate are inspected, because a recreation must follow
    the image, not just its caption, and only when the figure-analysis route's provider
    accepts images. Without one nothing is inspected; the figure workflow then reports each
    recreation as missing input instead of passing a caption diagram.
    """
    config = getattr(gateway, "config", None)
    if config is None:
        return set()
    detailed = detailed or bool(config.detailed_visuals)
    route = config.routes.get(Stage.FIGURE_ANALYSIS)
    provider = (
        (getattr(gateway, "providers", {}) or {}).get(route.primary.provider) if route else None
    )
    if not detailed and not getattr(provider, "supports_images", False):
        return set()
    return {
        item.id
        for item in pack.items
        if isinstance(item, FigureEvidence)
        and (
            treatments.get(item.id) == "animate"
            or (detailed and treatments.get(item.id) != "exclude")
        )
    }


def plan_project(
    project_id: UUID,
    owner_id: UUID,
    pack_id: UUID,
    store: ProjectStore,
    gateway: Gateway,
    key: str,
    *,
    catalog: Catalog | None = None,
    reviewed_model_available: bool = False,
    context_bytes: int = 120_000,
    dry_run: bool = False,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """``context_bytes`` bounds system prompt + schema + context together. ``dry_run``
    returns the sealed document without storing a revision (evaluation only)."""
    full_catalog = catalog or stub_catalog()
    request_key = key
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, owner_id)
        inputs = planning_inputs(conn, store, project_id, owner_id, pack_id)
        numeric = numeric_issues(inputs["pack"], frozen_rows(conn, store, project_id, inputs))
    pack, brief = inputs["pack"], inputs["brief"]
    frozen_report = inputs.get("intake_report")
    report = (
        parse_instructions(
            inputs["instructions"],
            frozen=frozen_report.get("instructions"),
            target_seconds=(frozen_report.get("video") or {}).get("target_duration_s"),
            outputs=frozen_report.get("outputs"),
        )
        if frozen_report
        else parse_instructions(inputs["instructions"])
    )
    chosen = frozen_report.get("outputs") if frozen_report else None
    for finding in report.issues:
        if finding.code == "duration_conflict":
            # Frozen historical intakes also need this guard, before figure or planner calls.
            raise ProjectConflict(finding.message)
    selected = {
        (figure["source_sha256"], figure["sha256"]): figure["treatment"]
        for figure in (frozen_report or {}).get("figures", [])
    }
    if selected:
        report = report.model_copy(
            update={
                "figure_treatments": {
                    item.id: normalize_treatment(
                        selected[(item.source.artifact_hash, item.artifact.sha256)]
                    )
                    for item in pack.items
                    if isinstance(item, FigureEvidence)
                    and (item.source.artifact_hash, item.artifact.sha256) in selected
                }
            }
        )
    # Sections the author left unticked on Preferences are topics to leave out, just
    # like "skip the limitations" in the prompt (owner, 2026-11-20).
    frozen_omitted = tuple((frozen_report or {}).get("omitted_elements") or ())
    if frozen_omitted:
        report = report.model_copy(
            update={
                "omitted_elements": tuple(
                    dict.fromkeys([*report.omitted_elements, *frozen_omitted])
                )
            }
        )
    wanted = Outputs.model_validate(chosen or {"lab": report.lab_requested})
    # Offer only templates this manuscript's evidence can support; the same subset is
    # used for every planning part, validation, repair and the recorded catalog digest.
    catalog = offered_catalog(
        full_catalog,
        pack,
        lab=wanted.lab,
        excluded_figures=frozenset(
            name for name, value in report.figure_treatments.items() if value == "exclude"
        ),
    )
    # A guidance or catalog update starts fresh gateway requests; it must not collide
    # with a historical idempotency key whose prompt or scientific sources differ.
    key = "plan-" + content_hash({"key": request_key, "prefix": prefix_digest(catalog)})[7:55]
    untrusted = scan_untrusted(untrusted_texts(pack, inputs["sources"]))
    # Count schemas as the larger of their compact and default JSON forms: transports
    # differ (the local client measures json.dumps), and the bound must hold for both.
    outline_reserve = 8192  # later calls also receive key topics and the scene outline
    detailed = (frozen_report or {}).get("production_style") == "detailed"
    overhead = max(
        len(
            (
                CUSTOM_PROMPT
                if detailed and part == "scenes"
                else TOPICS_PROMPT
                if detailed and part == "key_topics"
                else system_prompt(catalog, part)
            ).system.encode()
        )
        + schema_size(CustomStoryboard if detailed and part == "scenes" else model)
        for part, model in selected_parts(wanted)
    )
    inspected = figures_to_inspect(pack, report.figure_treatments, gateway, detailed=detailed)
    visual_analysis = (
        inspect_figures(
            store,
            project_id,
            owner_id,
            pack.model_copy(
                update={
                    "items": [
                        item
                        for item in pack.items
                        if not isinstance(item, FigureEvidence) or item.id in inspected
                    ]
                }
            ),
            gateway,
            key,
            progress,
        )
        if wanted.video and inspected
        else {"figures": []}
    )
    visual_bytes = len(canonical(visual_analysis["figures"]))
    available = context_bytes - overhead - outline_reserve - visual_bytes - 1024
    if available < 4096:
        raise ProjectConflict("Figure analysis exceeds the bounded planning context")
    # Excluded figures never reach the planner: not as evidence, captions or images
    # (owner, 2026-11-20). Validation still uses the full pack, so a citation of an
    # excluded figure is caught.
    excluded = {name for name, value in report.figure_treatments.items() if value == "exclude"}
    planner_pack = pack.model_copy(
        update={
            "items": [
                item
                for item in pack.items
                if not (isinstance(item, FigureEvidence) and item.id in excluded)
            ]
        }
    )
    context = planning_context(
        brief,
        planner_pack,
        report,
        [*report.issues, *untrusted],
        max_bytes=available,
    )
    context["bundle_hash"] = inputs["bundle"]["content_hash"]
    context["outputs"] = wanted.model_dump()
    context["visual_analysis"] = visual_analysis["figures"]
    proposal, request_ids, topics = combined_proposal(
        gateway,
        project_id,
        owner_id,
        key,
        catalog,
        context,
        outline_reserve,
        progress,
        detailed=detailed,
    )
    if (frozen_report or {}).get("production_style") == "detailed":
        # Explicit author treatment precedes the automatic renderer mix.
        from menumotion_api.planner.renderers import renderer_mix

        def is_chart(name: str | None) -> bool:
            template = catalog.get(name) if name else None
            return template is not None and template.adapter == "matplotlib"

        def is_source_image(scene: ProposedScene) -> bool:
            return any(
                isinstance(item, FigureEvidence)
                and item.id in scene.evidence_ids
                and report.figure_treatments.get(item.id, "original")
                in {"original", "enhance", "animate_original"}
                for item in pack.items
            )

        proposal = proposal.model_copy(
            update={
                "scenes": renderer_mix(
                    list(proposal.scenes),
                    is_chart,
                    is_source_image,
                    requested=report.requested_renderer,
                )
            }
        )
    if progress:
        progress("Checking storyboard evidence")

    def check(candidate: PlanProposal) -> ValidatedPlan:
        return validate_plan(
            candidate,
            pack=pack,
            catalog=catalog,
            instructions=report,
            untrusted_issues=untrusted,
            reviewed_model_available=reviewed_model_available,
            parameter_table=has_parameter_table(inputs["sources"]),
            report_readiness=wanted.lab,
            key_topics=topics,
        )

    proposal = cite_shown_figures(proposal, pack)
    if wanted.video and detailed:
        from menumotion_api.planner.timing import rebalance

        # A plan whose narration runs slightly fast in one scene used to be discarded,
        # and its cached response then failed the same way on every retry (2026-11-26).
        # Move spare time between scenes instead; words and the total are unchanged.
        scenes, notes = rebalance(list(proposal.scenes), report.target_seconds)
        if notes:
            proposal = proposal.model_copy(update={"scenes": scenes})
            logger.info("Project %s: %s", project_id, notes[0])
            if progress:
                progress(notes[0][:300])
    validated = check(proposal)
    if wanted.video and detailed:
        from menumotion_api.planner.timing import timing_problems

        problems = timing_problems(validated.plan.scenes, report.target_seconds)
        if problems:
            # The scene-repair prompt cannot change timing or narration. Do not spend
            # repair, style, or code tokens on a plan already known to miss its target.
            raise ProjectConflict(
                " ".join(problems[:6])
                + " The narration is longer than the selected total allows: choose a longer "
                "video duration in Preferences, or ask for less narration in the Video "
                "prompt, then create the storyboard again."
            )
    if failed_fields(validated.issues):
        # On-screen text that does not fit: the model shortens it before anyone sees it.
        if progress:
            progress("Shortening on-screen text that does not fit")
        repaired, repair_ids = repair_layout(
            gateway,
            project_id,
            owner_id,
            key,
            proposal,
            lambda candidate: check(candidate).issues,
            validated.issues,
        )
        if repair_ids:
            request_ids["layout_repair"] = ",".join(repair_ids)
        if repaired is not proposal:
            proposal, validated = repaired, check(repaired)
    if scene_errors(validated.issues):
        # Any other scene problem (unknown evidence, figure not cited, invalid
        # settings...) goes back to the model once or twice before the author sees it.
        if progress:
            progress("Fixing scenes that failed checks")
        repaired, repair_ids = repair_scenes(
            gateway,
            project_id,
            owner_id,
            key,
            proposal,
            lambda candidate: check(candidate).issues,
            validated.issues,
            pack,
            catalog,
            skills=(frozen_report or {}).get("production_style") == "detailed",
        )
        if repair_ids:
            request_ids["scene_repair"] = ",".join(repair_ids)
        if repaired is not proposal:
            proposal, validated = repaired, check(repaired)
    require_renderable_scenes(validated.issues)
    validated = validated.model_copy(
        update={
            "issues": (*validated.issues, *numeric),
            "blocking": validated.blocking or bool(numeric),
        }
    )
    issues = list(validated.issues)
    if inputs["synthetic"] and wanted.page:
        issues.append(
            Issue(
                code="page_authors_unconfirmed",
                severity="warning",
                message="Page authors are a synthetic placeholder; confirm them before approval.",
                field_path="page/authors",
            )
        )
    document = assemble_document(
        validated,
        project_id=project_id,
        brief=brief,
        pack=pack,
        catalog=catalog,
        authors=[PLACEHOLDER_AUTHOR],
        page_status="synthetic_fixture" if inputs["synthetic"] else "unreviewed",
        figure_treatments=report.figure_treatments,
        production_style="detailed" if detailed else "basic",
    )
    if wanted.video and document.get("storyboard", {}).get("scenes"):
        # Phase B: coverage, paper tables and chart source checks against the assembled scenes.
        with store.connection() as raw_conn:
            review, review_issues = source_review(
                coverage=validated.plan.coverage,
                scenes=assembled_scenes(document),
                pack=pack,
                sources=inputs["sources"],
                intake_report=frozen_report or {},
                rows_for=frozen_rows(raw_conn, store, project_id, inputs),
                author_omitted=frozenset(report.omitted_elements),
            )
        if review_issues:
            validated = validated.model_copy(
                update={
                    "issues": (*validated.issues, *review_issues),
                    "blocking": validated.blocking
                    or any(i.severity in {"error", "critical"} for i in review_issues),
                }
            )
            issues.extend(review_issues)
            document = assemble_document(
                validated,
                project_id=project_id,
                brief=brief,
                pack=pack,
                catalog=catalog,
                authors=[PLACEHOLDER_AUTHOR],
                page_status="synthetic_fixture" if inputs["synthetic"] else "unreviewed",
                figure_treatments=report.figure_treatments,
                production_style="detailed" if detailed else "basic",
            )
    else:
        review = {}
    detailed = (frozen_report or {}).get("production_style") == "detailed"
    if wanted.video:
        from menumotion_api.planner.generated_video import generate_video

        document = generate_video(
            document,
            store=store,
            project=project_id,
            owner=owner_id,
            gateway=gateway,
            key=key,
            detailed=detailed,
            treatments=dict(report.figure_treatments),
            assessments=visual_analysis["figures"],
            progress=progress,
        )
    if wanted.lab and detailed:
        # Detailed labs: equations -> locked model -> generated Three.js module, checked
        # by the static policy and the headless control check; else the template lab.
        from menumotion_api.planner.assemble import DEFAULT_SEED
        from menumotion_api.planner.generated_lab import (
            generate_lab,
            install_lab,
            run_control_check,
        )

        if progress:
            progress("Generating the interactive lab")
        generated_lab, lab_record = generate_lab(
            document,
            validated=validated,
            pack=pack,
            gateway=gateway,
            project=project_id,
            owner=owner_id,
            key=key,
            seed=DEFAULT_SEED,
            verify_module=run_control_check,
            progress=progress,
        )
        document = install_lab(document, generated_lab, lab_record, pack)
        request_ids.update(
            {f"lab:{i}": request for i, request in enumerate(lab_record.request_ids)}
        )
    if wanted.video and any(
        i["kind"] == "figure" for i in document.get("evidence", {}).get("items", [])
    ):
        document = initial_workflow(document, report.figure_treatments, visual_analysis["figures"])
    _, general = scoped_issues(issues)
    summary = {
        "video_skills": skill_provenance(),
        # Whether Detailed video calls could read the local skills and the web.
        "local_skills": detailed
        and bool(getattr(getattr(gateway, "config", None), "detailed_skills", False)),
        "scientific_skills": {
            scope: scientific_skill_provenance(scope)
            for scope in (
                *[part for part, _ in selected_parts(wanted)],
                *(["figure_analysis"] if visual_analysis.get("requests") else []),
                *(["shot_list"] if any(k.startswith("scene:") for k in request_ids) else []),
                *(["scene_repair"] if request_ids.get("scene_repair") else []),
                *(["layout_repair"] if request_ids.get("layout_repair") else []),
            )
        },
        "visual_analysis": visual_analysis,
        "source_review": review,
        "version": PLANNER_VERSION,
        "production_style": "detailed" if detailed else "basic",
        "approved": False,
        "blocking": validated.blocking,
        "issues": [issue.model_dump(mode="json") for issue in issues],
        "project_issues": [issue.model_dump(mode="json") for issue in general],
        "simulation": validated.simulation.model_dump(mode="json"),
        "instructions": report.model_dump(mode="json", exclude={"video_text", "lab_text"}),
        "outputs": wanted.model_dump(),
        "narration": (frozen_report or {}).get(
            "narration", {"mode": "silent", "voice": "af_heart"}
        ),
        "proposal": proposal.model_dump(mode="json"),
        "gateway_request_ids": request_ids,
        "key_topics": [topic.model_dump(mode="json") for topic in topics],
        "validated_plan": validated.plan.model_dump(mode="json"),
    }
    if dry_run:
        from menumotion_api.revision_rules import checked_document, sealed_document

        # Read-only: bind only results that already exist; never build or store here.
        with store.connection() as raw_conn:
            existing = resolve_in_connection(
                raw_conn, project_id, owner_id, pack_id, store, build=False
            )
        document = bind_scene_results(document, existing)
        sealed = sealed_document(document, 1, None)
        checked_document(sealed, synthetic=inputs["synthetic"])
        return {"plan_run_id": None, "revision": None, "document": sealed, "summary": summary}
    if progress:
        progress("Saving storyboard draft")
    with store.connection() as raw_conn:
        conn = raw_conn
        project = store.lock_project(conn, project_id, owner_id)
        check_operation(conn, project_id)
        if project.status != "planning":
            raise ProjectConflict("Initial planning requires a project in planning status")
        current = planning_inputs(conn, store, project_id, owner_id, pack_id)
        if current["intake"]["content_hash"] != inputs["intake"]["content_hash"]:
            raise ProjectConflict("Intake changed during planning; no stale plan was stored")
        if conn.execute(
            "SELECT 1 FROM project_revisions WHERE project_id=%s LIMIT 1", (project_id,)
        ).fetchone():
            raise ProjectConflict("An initial plan already exists; use revisions instead")
        # Task 4.2 glue: build canonical results in the same transaction as revision 1,
        # so every chart scene ships with the result hash the renderer and lab both read.
        results = resolve_in_connection(conn, project_id, owner_id, pack_id, store, build=True)
        document = bind_scene_results(document, results)
        summary["results"] = {key: ref.model_dump(mode="json") for key, ref in results.items()}
        created = append_revision(conn, project_id, document, None)
        run_id = uuid4()
        conn.execute(
            "INSERT INTO plan_runs (id,project_id,evidence_pack_id,gateway_request_id,revision,"
            "catalog_digest,prompt_version,prefix_digest,document) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                run_id,
                project_id,
                pack_id,
                UUID(request_ids["scenes"]),
                created["revision"],
                catalog.digest(),
                CUSTOM_PROMPT.version if detailed else PROMPT_VERSION,
                prefix_digest(catalog),
                Jsonb(summary),
            ),
        )
        conn.execute("UPDATE projects SET status='storyboard_review' WHERE id=%s", (project_id,))
        if wanted.video and summary["narration"]["mode"] == "ai":
            from menumotion_pipeline.queue import Queue

            from menumotion_api.ai_voice import enqueue_voice

            enqueue_voice(
                conn,
                Queue(store.settings.database_url),
                project_id,
                created["revision"],
                created["document"],
                summary["narration"]["voice"],
                natural=True,
            )
        conn.execute(
            "INSERT INTO project_events (project_id,event_type,payload) "
            "VALUES (%s,'plan.created',%s)",
            (
                project_id,
                Jsonb(
                    {
                        "plan_run_id": str(run_id),
                        "revision": created["revision"],
                        "blocking": validated.blocking,
                        "approved": False,
                    }
                ),
            ),
        )
    return {"plan_run_id": run_id, **created, "summary": summary}


def read_plan(conn: Any, project_id: UUID, run_id: UUID | None = None) -> dict[str, Any]:
    row = (
        conn.execute(
            "SELECT * FROM plan_runs WHERE project_id=%s ORDER BY created_at DESC,id DESC LIMIT 1",
            (project_id,),
        )
        if run_id is None
        else conn.execute(
            "SELECT * FROM plan_runs WHERE project_id=%s AND id=%s", (project_id, run_id)
        )
    ).fetchone()
    if row is None:
        raise ProjectNotFound("Plan run not found")
    return dict(row)

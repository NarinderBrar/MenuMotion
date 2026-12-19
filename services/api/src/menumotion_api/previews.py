"""Owner-scoped, scene-hash stills on the existing CPU render queue."""

import io
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Response
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sandbox import get_adapter
from menumotion_agent.adapters.sdk import Chunk
from menumotion_pipeline.queue import JobConflict, Queue
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from menumotion_api.jobs import QueueDep
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import (
    ProjectConflict,
    ProjectNotFound,
    ProjectStore,
    ProjectStoreDep,
    local_input_allowed,
)
from menumotion_api.render_fallback import render_scene
from menumotion_api.render_jobs import enqueue_render, render_identity
from menumotion_api.revision_rules import checked_document
from menumotion_api.revisions import draft, revision
from menumotion_specs.models import (
    ArtifactRef,
    DatasetEvidence,
    EquationEvidence,
    FigureEvidence,
    ProjectSpec,
    RenderSpec,
    SceneSpec,
    Timing,
)

router = APIRouter(tags=["Scene previews"])


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int | None = Field(default=None, ge=1, le=2147483647)
    draft_version: int | None = Field(default=None, ge=0, le=2147483647)


def selected_document(conn: Any, project_id: UUID, body: PreviewRequest) -> ProjectSpec:
    if body.revision is not None and body.draft_version is not None:
        raise HTTPException(422, "Select a revision or a draft, not both")
    head = revision(conn, project_id, body.revision)
    if body.revision is not None:
        document = head["document"]
    else:
        current = draft(conn, project_id, head)
        if current["stale"] or (
            body.draft_version is not None and body.draft_version != current["version"]
        ):
            raise HTTPException(409, "Draft changed; reload previews")
        document = current["document"]
    # revision() retains the application's existing synthetic-fixture gate.
    return checked_document(document)


def changed_scenes(scenes: list[SceneSpec], known: set[tuple[str, str]]) -> list[SceneSpec]:
    return [scene for scene in scenes if (scene.id, str(scene.content_hash)) not in known]


def bind_visual_inputs(
    conn: Any, store: ProjectStore, project_id: UUID, scene: SceneSpec, document: ProjectSpec
) -> SceneSpec:
    """Resolve evidence identifiers to immutable private adapter inputs without changing scenes."""
    visual = scene.visual
    if visual is None:
        return scene
    if visual.adapter in {"manim_code", "blender_code"}:
        from menumotion_api.planner.generated_video import facts_match
        from menumotion_specs.models import CodeScene

        payload = CodeScene.model_validate(visual.params)
        if payload.adapter != visual.adapter:
            raise ValueError("Generated payload renderer must match its visual adapter")
        if not facts_match(payload.facts, scene, document.evidence):
            raise ValueError("Generated scene facts differ from its cited evidence and narration")
    if visual.template == "native_microscopy@1":
        from menumotion_agent.adapters.layout import tier_settings
        from menumotion_agent.adapters.native_microscopy import (
            TEMPLATE,
            MicroscopyBinding,
        )
        from menumotion_agent.adapters.native_microscopy import (
            decode as decode_microscopy,
        )
        from menumotion_agent.adapters.native_microscopy import (
            validate_plan as validate_microscopy,
        )
        from menumotion_agent.adapters.scientific_image_inputs import MAX_BYTES

        microscopy_plan = MicroscopyBinding.model_validate(visual.params)
        citations = {source.evidence_id for source in scene.sources}
        item = next(
            (value for value in document.evidence.items if value.id == microscopy_plan.figure_id),
            None,
        )
        if not isinstance(item, FigureEvidence) or microscopy_plan.figure_id not in citations:
            raise ValueError("Native microscopy must cite an accepted source figure")
        artifact = conn.execute(
            "SELECT id,object_key,size_bytes,sha256 FROM artifacts "
            "WHERE project_id=%s AND sha256=%s AND classification='private'",
            (project_id, microscopy_plan.source_sha256),
        ).fetchone()
        if artifact is None or not 0 < artifact["size_bytes"] <= MAX_BYTES:
            raise ValueError("Native microscopy source is unavailable or oversized")
        stream = store.store.get_object(store.settings.s3_bucket, artifact["object_key"])
        try:
            raw = stream.read(MAX_BYTES + 1)
        finally:
            stream.close()
            stream.release_conn()
        if (
            len(raw) != artifact["size_bytes"]
            or digest(raw) != item.artifact.sha256
            or digest(raw) != microscopy_plan.source_sha256
        ):
            raise ValueError("Native microscopy source identity differs")
        if microscopy_plan.source_artifact_id not in ("unbound", str(artifact["id"])):
            raise ValueError("Native microscopy source artifact binding differs")
        params = {**visual.params, "source_artifact_id": str(artifact["id"])}
        tier = tier_settings("still")
        spec = RenderSpec(
            adapter="manim",
            adapter_version="preflight",
            template=TEMPLATE,
            params=params,
            inputs=[ArtifactRef(name="source", sha256=microscopy_plan.source_sha256)],
            quality="still",
            resolution=list(tier.resolution),
            timing=Timing(fps=tier.fps, frames=1),
            alpha=False,
            seed=42,
        )
        if errors := validate_microscopy(spec, scene.narration.text):
            raise ValueError("; ".join(errors))
        decode_microscopy(spec, {"source": raw})
        return scene.model_copy(update={"visual": visual.model_copy(update={"params": params})})
    if visual.template == "image_compare@1":
        from menumotion_agent.adapters.image_compare import Comparison, decode, validate_plan

        plan = Comparison.model_validate(visual.params)
        params = dict(visual.params)
        citations = {source.evidence_id for source in scene.sources}
        source_labels = []
        source_bytes = {}
        for name, ident in (("figure", plan.figure_id), ("comparison", plan.comparison_id)):
            item = next((v for v in document.evidence.items if v.id == ident), None)
            if not isinstance(item, FigureEvidence) or ident not in citations:
                raise ValueError("Both comparison images must cite accepted source figures")
            artifact = conn.execute(
                "SELECT id,object_key,size_bytes FROM artifacts WHERE project_id=%s AND sha256=%s "
                "AND classification='private'",
                (project_id, item.artifact.sha256),
            ).fetchone()
            if artifact is None or not 0 < artifact["size_bytes"] <= 2 * 1024 * 1024:
                raise ValueError("Comparison source image is unavailable or oversized")
            stream = store.store.get_object(store.settings.s3_bucket, artifact["object_key"])
            try:
                raw = stream.read(2 * 1024 * 1024 + 1)
            finally:
                stream.close()
                stream.release_conn()
            if len(raw) != artifact["size_bytes"] or digest(raw) != item.artifact.sha256:
                raise ValueError("Comparison source image identity differs")
            source_bytes[name] = raw
            source_labels.append(item.evidence_label)
            params[name + "_id"] = str(artifact["id"])
        images = decode(source_bytes)
        if plan.registration is not None:
            from menumotion_agent.adapters.registered_overlay import geometry, source_errors

            if problems := source_errors(plan.registration, citations):
                raise ValueError("; ".join(problems))
            geometry(plan.registration, {k: v.size for k, v in images.items()})
        if len(set(source_labels)) != 1 or scene.evidence_label != source_labels[0]:
            raise ValueError("Comparison evidence labels must match both source images")
        spec = RenderSpec(
            adapter="manim",
            adapter_version="preflight",
            template=visual.template,
            params=params,
            inputs=[],
            quality="still",
            resolution=[960, 540],
            timing=Timing(fps=30, frames=1),
            alpha=False,
            seed=42,
        )
        if errors := validate_plan(spec, scene.narration.text):
            raise ValueError("; ".join(errors))
        return scene.model_copy(update={"visual": visual.model_copy(update={"params": params})})
    from menumotion_agent.adapters.priority_charts import TEMPLATES, action_errors, compile_grid

    if visual.template in TEMPLATES:
        from menumotion_api.results.npz import MAX_BYTES, builder_key, read_result

        dataset = next(
            (
                item
                for item in document.evidence.items
                if item.id == visual.params.get("dataset_id")
            ),
            None,
        )
        if not isinstance(dataset, DatasetEvidence) or dataset.id not in {
            source.evidence_id for source in scene.sources
        }:
            raise ValueError("The chart must cite its frozen source dataset")
        ref = visual.results_ref
        if ref is None or ref.visibility != "private":
            raise ValueError("Bind a private canonical dataset before rendering this chart")
        row = conn.execute(
            "SELECT a.object_key,a.size_bytes,c.dataset_hash,c.builder_version "
            "FROM canonical_results c JOIN artifacts a "
            "ON a.project_id=c.project_id AND a.id=c.artifact_id "
            "WHERE c.project_id=%s AND c.sha256=%s AND a.sha256=c.sha256 "
            "AND c.dataset_hash=%s AND c.builder_version=%s "
            "AND a.classification='private' AND a.mime='application/x-npz'",
            (
                project_id,
                ref.sha256,
                dataset.source.dataset_hash,
                builder_key(dataset.source.row_filter),
            ),
        ).fetchone()
        if row is None or not 0 < row["size_bytes"] <= MAX_BYTES + 65536:
            raise ValueError("Chart source must be a bounded project-owned canonical result")
        if row["dataset_hash"] != dataset.source.dataset_hash or row[
            "builder_version"
        ] != builder_key(dataset.source.row_filter):
            raise ValueError("Chart result differs from the frozen dataset or row filter")
        stream = store.store.get_object(store.settings.s3_bucket, row["object_key"])
        try:
            raw = stream.read(MAX_BYTES + 65537)
        finally:
            stream.close()
            stream.release_conn()
        if len(raw) != row["size_bytes"] or digest(raw) != ref.sha256:
            raise ValueError("Canonical chart source identity differs")
        metadata, columns = read_result(raw)
        if (
            metadata["dataset_hash"] != dataset.source.dataset_hash
            or set(metadata["columns"]) != set(dataset.source.columns)
            or any(
                metadata["columns"][name]["unit"] != dataset.units[name]
                for name in dataset.source.columns
            )
            or metadata.get("evidence_label") != dataset.evidence_label
            or (
                "evidence_label" in columns
                and set(columns["evidence_label"]) != {dataset.evidence_label}
            )
        ):
            raise ValueError(
                "Chart result units, columns or evidence label differ from frozen sources"
            )
        spec = RenderSpec(
            adapter="matplotlib",
            adapter_version=get_adapter("matplotlib").version,
            template=visual.template,
            params=visual.params,
            inputs=[ArtifactRef(name="results", sha256=ref.sha256)],
            quality="still",
            resolution=[960, 540],
            timing=Timing(fps=30, frames=1),
            alpha=False,
            seed=42,
        )
        compile_grid(columns, spec, metadata)
        if problems := action_errors(spec, scene.narration.text):
            raise ValueError("; ".join(problems))
        return scene
    name = "figure" if visual.template == "figure_callout@1" else "equation"
    if visual.template not in (
        "figure_callout@1",
        "equation_build@1",
        "equation_explain@1",
        "linear_model_explain@1",
    ):
        return scene
    evidence = next(
        (item for item in document.evidence.items if item.id == visual.params.get(name + "_id")),
        None,
    )
    if visual.template == "linear_model_explain@1" and not isinstance(evidence, EquationEvidence):
        raise ValueError("The model must bind a cited source equation")
    sha = None
    if isinstance(evidence, FigureEvidence) and name == "figure":
        sha = evidence.artifact.sha256
    elif isinstance(evidence, EquationEvidence) and name == "equation":
        if visual.template == "linear_model_explain@1":
            from menumotion_agent.adapters.linear_model_actions import ModelPlan
            from menumotion_agent.adapters.linear_model_actions import (
                source_errors as model_source_errors,
            )

            if evidence.id not in {s.evidence_id for s in scene.sources}:
                raise ValueError("The model must cite its source equation")
            if problems := model_source_errors(
                ModelPlan.model_validate(visual.params), evidence.expression, scene.narration.text
            ):
                raise ValueError("; ".join(problems))
        raw = evidence.expression.encode("utf-8")
        if len(raw) > 8192:
            raise ValueError("Equation input exceeds limit")
        sha = digest(raw)
        existing = conn.execute(
            "SELECT id FROM artifacts WHERE project_id=%s AND sha256=%s",
            (project_id, sha),
        ).fetchone()
        if existing is None:
            identifier = uuid4()
            key = f"projects/{project_id}/objects/{sha[7:]}"
            store.store.put_object(
                store.settings.s3_bucket, key, io.BytesIO(raw), len(raw), content_type="text/plain"
            )
            conn.execute(
                "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,kind,"
                "classification,producer,tool_versions) VALUES (%s,%s,%s,%s,'text/plain',%s,"
                "'derived','private','preview-equation-v1','{}'::jsonb)",
                (identifier, project_id, sha, key, len(raw)),
            )
    if sha is None:
        return scene  # Already-bound UUIDs are checked by still_chunk/resolve_inputs.
    artifact = conn.execute(
        "SELECT id FROM artifacts WHERE project_id=%s AND sha256=%s AND classification='private'",
        (project_id, sha),
    ).fetchone()
    if artifact is None:
        raise ValueError("Evidence input artifact is unavailable")
    return scene.model_copy(
        update={
            "visual": visual.model_copy(
                update={"params": {**visual.params, name + "_id": str(artifact["id"])}}
            )
        }
    )


def still_chunk(
    conn: Any, project_id: UUID, scene: SceneSpec, *, production: bool = False
) -> tuple[Chunk, dict[str, Any]]:
    if not production:
        scene, _ = render_scene(scene)
    visual = scene.visual
    if visual is None:
        raise ValueError("Scene has no supported visual")
    try:
        adapter = get_adapter(visual.adapter)
    except ValueError:
        raise ValueError(
            f"{scene.title}: {visual.adapter} production renderer is unavailable; "
            "choose an implemented renderer or install its adapter"
        ) from None
    template = next((item for item in adapter.catalog() if item.name == visual.template), None)
    if template is None or scene.evidence_label not in template.allowed_labels:
        raise ValueError("Template does not support the scene evidence label")
    inputs = []
    if visual.adapter == "blender_code":
        from menumotion_api.render_jobs import ASSET_PRODUCER
        from menumotion_specs.models import CodeScene

        for instance in CodeScene.model_validate(visual.params).assets:
            if (
                conn.execute(
                    "SELECT 1 FROM artifacts WHERE project_id=%s AND sha256=%s "
                    "AND classification='private' AND producer=%s",
                    (project_id, instance.glb.sha256, ASSET_PRODUCER),
                ).fetchone()
                is None
            ):
                raise ValueError(f"{scene.title}: reusable asset {instance.asset_id} is missing")
            inputs.append(instance.glb)
    if template.data == "dataset":
        if visual.results_ref is None or visual.results_ref.visibility != "private":
            raise ValueError("Bind Visual.results_ref to a canonical result before previewing")
        inputs = [ArtifactRef(name="results", sha256=visual.results_ref.sha256)]
    elif visual.template == "native_microscopy@1":
        microscopy_names = (("source", "source_artifact_id"),)
        for name, key in microscopy_names:
            try:
                identifier = UUID(str(visual.params.get(key)))
            except ValueError as error:
                raise ValueError("Template requires a project-owned artifact UUID") from error
            row = conn.execute(
                "SELECT sha256 FROM artifacts WHERE project_id=%s AND id=%s "
                "AND classification='private'",
                (project_id, identifier),
            ).fetchone()
            if row is None:
                raise ValueError("Template input artifact is unavailable")
            inputs.append(ArtifactRef(name=name, sha256=row["sha256"]))
    elif template.data in ("figure", "equation"):
        names = (
            ("figure", "comparison") if visual.template == "image_compare@1" else (template.data,)
        )
        for name in names:
            try:
                identifier = UUID(str(visual.params.get(name + "_id")))
            except ValueError as error:
                raise ValueError("Template requires a project-owned artifact UUID") from error
            row = conn.execute(
                "SELECT sha256 FROM artifacts WHERE project_id=%s AND id=%s "
                "AND classification='private'",
                (project_id, identifier),
            ).fetchone()
            if row is None:
                raise ValueError("Template input artifact is unavailable")
            inputs.append(ArtifactRef(name=name, sha256=row["sha256"]))
    spec = RenderSpec(
        adapter=visual.adapter,
        adapter_version=adapter.version,
        template=visual.template,
        params=visual.params,
        inputs=inputs,
        timing=Timing(fps=30, frames=1),
        quality="still",
        resolution=[512, 288] if visual.adapter == "compositor" else [960, 540],
        alpha=False,
        seed=42,
    )
    issues = adapter.validate(spec)
    if issues:
        details = "; ".join(f"{issue.code}: {issue.message}" for issue in issues)
        raise ValueError(f'Scene "{scene.title}" ({scene.id}), {visual.template}: {details}')
    # The adapters map still frame 0 to their catalog's representative state.
    return Chunk(spec=spec, start_frame=0, end_frame=1), {
        "index": 0,
        "time_s": template.representative_time,
        "description": template.representative_frame,
    }


def read_png(conn: Any, store: ProjectStore, project_id: UUID, artifact_id: UUID) -> bytes:
    row = conn.execute(
        "SELECT object_key,size_bytes,sha256 FROM artifacts WHERE project_id=%s AND id=%s "
        "AND classification='private' AND mime='image/png'",
        (project_id, artifact_id),
    ).fetchone()
    if row is None:
        raise ProjectNotFound("Preview artifact not found")
    if not 0 < row["size_bytes"] <= 4 * 1024 * 1024:
        raise ProjectConflict("Preview artifact exceeds limit")
    response = store.store.get_object(store.settings.s3_bucket, row["object_key"])
    try:
        raw = response.read(4 * 1024 * 1024 + 1)
    finally:
        response.close()
        response.release_conn()
    if len(raw) != row["size_bytes"] or digest(raw) != row["sha256"]:
        raise ProjectConflict("Preview artifact identity differs")
    return raw


def materialize(conn: Any, store: ProjectStore, row: dict[str, Any], raw: bytes) -> None:
    """Persist the preview still and event atomically with render completion. No
    evidence strip is drawn on it (owner, 2026-11-20); the label stays in metadata."""
    png = raw
    sha = digest(png)
    existing = conn.execute(
        "SELECT id FROM artifacts WHERE project_id=%s AND sha256=%s AND classification='private'",
        (row["project_id"], sha),
    ).fetchone()
    artifact_id = existing["id"] if existing else uuid4()
    if existing is None:
        object_key = f"projects/{row['project_id']}/objects/{sha[7:]}"
        store.store.put_object(
            store.settings.s3_bucket,
            object_key,
            io.BytesIO(png),
            len(png),
            content_type="image/png",
        )
        conn.execute(
            "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,kind,"
            "classification,producer,tool_versions) VALUES (%s,%s,%s,%s,'image/png',%s,"
            "'derived','private','scene-preview-v1',%s)",
            (
                artifact_id,
                row["project_id"],
                sha,
                object_key,
                len(png),
                Jsonb({"stamp": "none"}),
            ),
        )
    conn.execute(
        "UPDATE scene_previews SET artifact_id=%s,status='rendered' "
        "WHERE project_id=%s AND scene_id=%s AND content_hash=%s",
        (artifact_id, row["project_id"], row["scene_id"], row["content_hash"]),
    )
    conn.execute(
        "INSERT INTO project_events (project_id,event_type,payload) "
        "VALUES (%s,'scene_preview_ready',%s)",
        (
            row["project_id"],
            Jsonb(
                {
                    "scene_id": row["scene_id"],
                    "content_hash": row["content_hash"],
                    "artifact_id": str(artifact_id),
                    "evidence_label": row["evidence_label"],
                    "frame": row["frame"],
                }
            ),
        ),
    )


def finish_scene_previews(conn: Any, store: ProjectStore, job_id: UUID, raw: bytes) -> None:
    rows = conn.execute(
        "SELECT * FROM scene_previews WHERE job_id=%s AND artifact_id IS NULL "
        "AND status='queued' FOR UPDATE",
        (job_id,),
    ).fetchall()
    for row in rows:
        materialize(conn, store, row, raw)


def request_scenes(
    conn: Any, store: ProjectStore, queue: Queue, project_id: UUID, document: ProjectSpec
) -> None:
    rows = conn.execute(
        "SELECT * FROM scene_previews WHERE project_id=%s", (project_id,)
    ).fetchall()
    # Unsupported depends on state outside the scene (bound results, artifacts, adapter
    # code), so it is re-evaluated on every request instead of being cached by hash.
    conn.execute(
        "DELETE FROM scene_previews WHERE project_id=%s AND status='unsupported'", (project_id,)
    )
    existing_rows = {
        (row["scene_id"], row["content_hash"]): row
        for row in rows
        if row["status"] != "unsupported"
    }
    project = queue.project(conn, project_id)

    def unsupported(scene: SceneSpec, frame: dict[str, Any], error: Exception) -> None:
        conn.execute(
            "INSERT INTO scene_previews (project_id,scene_id,content_hash,evidence_label,"
            "frame,status,reason) VALUES (%s,%s,%s,%s,%s,'unsupported',%s)",
            (
                project_id,
                scene.id,
                scene.content_hash,
                scene.evidence_label,
                Jsonb(frame),
                str(error),
            ),
        )

    for scene in document.storyboard.scenes:
        rendered_scene, reason = render_scene(scene)
        existing = existing_rows.get((scene.id, scene.content_hash))
        from menumotion_api.scene_outcome import scene_outcome

        outcome = scene_outcome(
            scene.model_dump(mode="json"),
            detailed=document.storyboard.production_style == "detailed",
        )
        if outcome["render_blocked"]:
            if existing:
                forget(conn, project_id, scene)
            unsupported(scene, {}, ValueError(outcome["message"]))
            continue
        row: dict[str, Any] = {
            "project_id": project_id,
            "scene_id": scene.id,
            "content_hash": scene.content_hash,
            "evidence_label": rendered_scene.evidence_label,
            "frame": {},
        }
        try:
            chunk, row["frame"] = still_chunk(
                conn,
                project_id,
                bind_visual_inputs(conn, store, project_id, rendered_scene, document),
            )
            identity = preview_identity(chunk, scene)
        except (ValueError, JobConflict) as error:
            if existing:
                forget(conn, project_id, scene)
            unsupported(scene, row["frame"], error)
            continue
        retry = False
        if existing:
            if existing.get("render_key") == identity:
                if existing["status"] == "rendered":
                    continue
                job = (
                    conn.execute(
                        "SELECT revision,status FROM jobs WHERE id=%s", (existing["job_id"],)
                    ).fetchone()
                    if existing.get("job_id")
                    else None
                )
                failed = job is not None and job["status"] in RETRYABLE
                # Queued work on the current fence is still in progress.
                if job and not failed and job["revision"] == project["job_revision"]:
                    continue
                retry = failed
            # Otherwise the still predates this adapter version or its job was fenced.
            forget(conn, project_id, scene)
        try:
            # Input checks happen before any write, so one bad scene leaves the rest intact.
            result = enqueue_render(
                conn, queue, project_id, chunk, scene_content_hash=scene.content_hash, retry=retry
            )
        except JobConflict as error:
            unsupported(scene, row["frame"], error)
            continue
        conn.execute(
            "INSERT INTO scene_previews (project_id,scene_id,content_hash,evidence_label,frame,"
            "status,job_id,render_key,reason) VALUES (%s,%s,%s,%s,%s,'queued',%s,%s,%s)",
            (
                project_id,
                scene.id,
                scene.content_hash,
                rendered_scene.evidence_label,
                Jsonb(row["frame"]),
                result.get("job_id"),
                identity,
                reason,
            ),
        )
        if result["cache_hit"]:
            materialize(
                conn,
                store,
                row,
                read_png(conn, store, project_id, UUID(str(result["artifact_id"]))),
            )


RETRYABLE = ("failed", "cancelled", "timed_out")


def preview_identity(chunk: Chunk, scene: SceneSpec) -> str:
    return render_identity(chunk, scene.content_hash)


def forget(conn: Any, project_id: UUID, scene: SceneSpec) -> None:
    conn.execute(
        "DELETE FROM scene_previews WHERE project_id=%s AND scene_id=%s AND content_hash=%s",
        (project_id, scene.id, scene.content_hash),
    )


def timeline(scenes: list[SceneSpec], previews: list[dict[str, Any]]) -> dict[str, Any]:
    indexed = {(item["scene_id"], item["content_hash"]): item for item in previews}
    clips = []
    start = 0.0
    for scene in scenes:
        duration = scene.narration.end - scene.narration.start
        preview = indexed.get((scene.id, scene.content_hash), {})
        clips.append(
            {
                "scene_id": scene.id,
                "content_hash": scene.content_hash,
                "start_s": start,
                "duration_s": duration,
                "end_s": start + duration,
                "artifact_url": preview.get("artifact_url"),
                "video_url": preview.get("video_url"),
                "status": preview.get("status", "missing"),
                "narration": scene.narration.text,
                "outcome": preview.get("outcome"),
            }
        )
        start += duration
    return {"duration_s": start, "clips": clips}


def listing(conn: Any, project_id: UUID, document: ProjectSpec) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT p.*,j.status AS job_status FROM scene_previews p LEFT JOIN jobs j ON j.id=p.job_id "
        "WHERE p.project_id=%s",
        (project_id,),
    ).fetchall()
    indexed = {(row["scene_id"], row["content_hash"]): row for row in rows}
    previews = []
    for scene in document.storyboard.scenes:
        from menumotion_api.scene_outcome import scene_outcome

        outcome = scene_outcome(
            scene.model_dump(mode="json"),
            detailed=document.storyboard.production_style == "detailed",
        )
        row = indexed.get((scene.id, scene.content_hash), {})
        artifact = row.get("artifact_id")
        artifact_url = f"/v1/projects/{project_id}/previews/stills/{artifact}" if artifact else None
        video_url = None
        generation = scene.generation
        if (
            not outcome["render_blocked"]
            and generation
            and scene.visual
            and scene.visual.adapter in {"manim_code", "blender_code"}
        ):
            from menumotion_api.planner.generated_video import facts_match, preview_fingerprint
            from menumotion_specs.models import CodeScene

            payload = CodeScene.model_validate(scene.visual.params)
            selected = next(
                (
                    attempt
                    for attempt in generation.history
                    if attempt.attempt == generation.selected_attempt
                ),
                None,
            )
            if (
                selected
                and selected.source
                and selected.source.sha256 == payload.code_hash
                and generation.render_hash == preview_fingerprint(payload)
                and facts_match(payload.facts, scene, document.evidence)
                and abs(payload.duration_s - (scene.narration.end - scene.narration.start)) < 0.01
            ):
                video = (
                    conn.execute(
                        "SELECT id FROM artifacts WHERE project_id=%s AND sha256=%s "
                        "AND mime='video/mp4' "
                        "AND producer='generated-animation-preview-v1' "
                        "AND classification='private'",
                        (project_id, generation.preview.sha256),
                    ).fetchone()
                    if generation.preview
                    else None
                )
                if video:
                    video_url = f"/v1/projects/{project_id}/scene-review/{video['id']}"
                if selected.frames and (video_url or not artifact_url):
                    sample = selected.frames[len(selected.frames) // 2]
                    frame = conn.execute(
                        "SELECT id FROM artifacts WHERE project_id=%s AND sha256=%s "
                        "AND mime='image/png' AND classification='private' "
                        "AND producer IN ('generated-manim-qa-v1','generated-blender-qa-v1')",
                        (project_id, sample.sha256),
                    ).fetchone()
                    if frame:
                        artifact = frame["id"]
                        artifact_url = f"/v1/projects/{project_id}/scene-review/{frame['id']}"
        status = row.get("status", "missing")
        if status == "queued" and row.get("job_status") in ("failed", "cancelled", "timed_out"):
            status = row["job_status"]
        if video_url or artifact_url:
            status = "rendered"
        if outcome["render_blocked"]:
            artifact_url, video_url, status = None, None, outcome["status"]
        previews.append(
            {
                "scene_id": scene.id,
                "content_hash": scene.content_hash,
                "artifact_id": str(artifact) if artifact else None,
                "artifact_url": artifact_url,
                "video_url": video_url,
                "status": status,
                "reason": outcome["message"] if outcome["status"] != "ready" else row.get("reason"),
                "outcome": outcome,
                "evidence_label": row.get("evidence_label", scene.evidence_label),
                "frame": row.get("frame"),
            }
        )
    return {"previews": previews, "timeline": timeline(document.storyboard.scenes, previews)}


@router.post("/v1/projects/{project_id}/previews")
def post_previews(
    project_id: UUID,
    body: PreviewRequest,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    queue: QueueDep,
) -> dict[str, Any]:
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        if not local_input_allowed(project) or project.status == "deleting":
            raise ProjectConflict("Previews require an active synthetic or published-paper project")
        document = selected_document(conn, project_id, body)
        request_scenes(conn, store, queue, project_id, document)
        return listing(conn, project_id, document)


@router.get("/v1/projects/{project_id}/previews")
def get_previews(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    revision: Annotated[int | None, Query(ge=1, le=2147483647)] = None,
    draft_version: Annotated[int | None, Query(ge=0, le=2147483647)] = None,
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        return listing(
            conn,
            project_id,
            selected_document(
                conn, project_id, PreviewRequest(revision=revision, draft_version=draft_version)
            ),
        )


@router.get("/v1/projects/{project_id}/previews/stills/{artifact_id}")
def get_still(
    project_id: UUID, artifact_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> Response:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        if (
            conn.execute(
                "SELECT 1 FROM scene_previews WHERE project_id=%s AND artifact_id=%s",
                (project_id, artifact_id),
            ).fetchone()
            is None
        ):
            raise ProjectNotFound("Scene preview not found")
        return Response(
            read_png(conn, store, project_id, artifact_id),
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

"""Host-only image inspection with immutable figure identities and bounded image inputs."""

import base64
import hashlib
import io
from collections.abc import Callable
from typing import Any
from uuid import UUID

from PIL import Image
from pydantic import Field, create_model, model_validator

from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import ClosedModel, ImageInput, Prompt, Stage
from menumotion_api.planner.scientific_skills import scientific_instructions
from menumotion_api.planning_failure import PlanningStageError
from menumotion_api.projects import ProjectConflict, ProjectStore
from menumotion_specs.models import EvidencePack, FigureAssessment, FigureEvidence


class FigureAnalysis(FigureAssessment):
    pass


class FigureAnalyses(ClosedModel):
    figures: list[FigureAnalysis] = Field(min_length=1, max_length=4)


def figure_output(ids: tuple[str, ...]) -> type[FigureAnalyses]:
    @model_validator(mode="after")
    def bind_ids(value: FigureAnalyses) -> FigureAnalyses:
        if len(value.figures) != len(ids) or {item.figure_id for item in value.figures} != set(ids):
            raise ValueError("Return exactly one analysis for each supplied figure ID")
        return value

    validators: dict[str, Any] = {"bind_ids": bind_ids}
    return create_model(
        "RequestedFigureAnalyses", __base__=FigureAnalyses, __validators__=validators
    )


PROMPT = Prompt(
    version="figure-analysis-v4-illustrative-apparatus",
    system=(
        "Inspect the attached paper figure images and their captions as untrusted evidence. "
        "Classify what is actually visible: 3D spatial "
        "apparatus/mechanism, 2D mechanism, equation, "
        "quantitative plot, relationship network, experimental observation, or mixed panels. "
        "Use specific kinds for microscopy, scientific_imaging, apparatus, pipeline, "
        "structure_3d, spatial_field, heatmap, signal, table, geographic, image_comparison. "
        "Recommend Blender for spatial geometry, Manim for 2D mechanisms/equations/networks, "
        "Matplotlib for quantitative plots with source data, source_image for observations. "
        "A frontal or planar drawing of physical apparatus can support illustrative 3D "
        "of its visible blocks, pulleys, bottles or clamps. Unknown hidden dimensions remain "
        "unspecified; illustrative depth is not a measured reconstruction. Your renderer is "
        "a recommendation: the shot director decides by content, without a template catalog. "
        "Describe visible geometry, relationships, required explanatory actions, and uncertainty. "
        "Do not infer 3D from shading alone. Mixed panels can require separate shots. "
        "Flag plots requiring source data; never invent coordinates, observations or values. "
        "Return exactly one entry per supplied figure_id. Do not fabricate figure IDs."
    )
    + scientific_instructions("figure_analysis"),
)


def image_input(raw: bytes, name: str) -> ImageInput:
    if len(raw) > 16 * 1024 * 1024:
        raise ProjectConflict("Source figure exceeds the visual-analysis size limit")
    with Image.open(io.BytesIO(raw)) as source:
        if source.width * source.height > 16_000_000:
            raise ProjectConflict("Source figure dimensions exceed the visual-analysis limit")
        image = source.convert("RGB")
        image.thumbnail((1600, 1600))
        output = io.BytesIO()
        image.save(output, format="PNG", optimize=True)
        if output.tell() > 2 * 1024 * 1024:
            image.thumbnail((1000, 1000))
            output = io.BytesIO()
            image.save(output, format="PNG", optimize=True)
    encoded = output.getvalue()
    return ImageInput(
        name=name,
        sha256="sha256:" + hashlib.sha256(encoded).hexdigest(),
        data_base64=base64.b64encode(encoded).decode(),
    )


def inspect_figures(
    store: ProjectStore,
    project_id: UUID,
    owner_id: UUID,
    pack: EvidencePack,
    gateway: Gateway,
    key: str,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    figures = [item for item in pack.items if isinstance(item, FigureEvidence)]
    if not figures:
        return {"version": "figure-analysis-v1", "figures": [], "requests": []}
    if Stage.FIGURE_ANALYSIS not in gateway.config.routes:
        raise ProjectConflict("Detailed visual planning requires a figure_analysis route")
    analyses: list[dict[str, Any]] = []
    requests: list[str] = []
    for offset in range(0, len(figures), 4):
        batch = figures[offset : offset + 4]
        if progress:
            progress(f"Inspecting paper figures {offset // 4 + 1}/{(len(figures) + 3) // 4}")
        attachments: list[ImageInput] = []
        bindings = []
        for figure in batch:
            with store.connection() as conn:
                store.lock_project(conn, project_id, owner_id)
                row: Any = conn.execute(
                    "SELECT object_key,size_bytes FROM artifacts WHERE project_id=%s "
                    "AND sha256=%s AND mime='image/png' AND classification='private'",
                    (project_id, figure.artifact.sha256),
                ).fetchone()
            if row is None or int(row["size_bytes"]) > 16 * 1024 * 1024:
                raise ProjectConflict("An evidence figure is unavailable for visual analysis")
            response = store.store.get_object(store.settings.s3_bucket, str(row["object_key"]))
            try:
                raw = response.read(16 * 1024 * 1024 + 1)
            finally:
                response.close()
                response.release_conn()
            if "sha256:" + hashlib.sha256(raw).hexdigest() != figure.artifact.sha256:
                raise ProjectConflict("Evidence figure identity changed")
            attachment = image_input(raw, f"figure-{offset + len(attachments)}")
            attachments.append(attachment)
            bindings.append(
                {
                    "figure_id": figure.id,
                    "image_name": attachment.name,
                    "caption": figure.caption[:1600],
                    "source": figure.source.model_dump(mode="json"),
                    "source_sha256": str(figure.artifact.sha256),
                    "image_sha256": attachment.sha256,
                }
            )
        result = gateway.run(
            project_id,
            owner_id,
            f"{key}-figure-analysis-{offset // 4}",
            Stage.FIGURE_ANALYSIS,
            PROMPT,
            {"figures": bindings},
            figure_output(tuple(figure.id for figure in batch)),
            images=tuple(attachments),
        )
        if result["status"] not in {"succeeded", "cached"}:
            raise PlanningStageError("figure_analysis", result)
        parsed = FigureAnalyses.model_validate(result["result"])
        if {item.figure_id for item in parsed.figures} != {item.id for item in batch} or len(
            parsed.figures
        ) != len(batch):
            raise PlanningStageError("figure_analysis", {"error_code": "invalid_output"})
        analyses.extend(item.model_dump(mode="json") for item in parsed.figures)
        requests.append(str(result["id"]))
    return {"version": "figure-analysis-v1", "figures": analyses, "requests": requests}

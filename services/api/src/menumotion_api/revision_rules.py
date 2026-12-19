"""Bounded field patches, contract sealing and deterministic review diffs."""

from copy import deepcopy
from typing import Any

from menumotion_specs.canonical import canonical_json, seal, verify_content_hash
from menumotion_specs.models import FigureWorkflow, ProjectSpec

# Owner, 2026-11-20: 512 KB so a storyboard of generated scenes fits (was 256 KB).
MAX_DOCUMENT_BYTES = 512 * 1024
EDITABLE = {"storyboard", "lab", "page"}


def bounded(value: Any, depth: int = 0) -> None:
    if depth > 32:
        raise ValueError("Revision nesting exceeds 32 levels")
    if isinstance(value, dict):
        for child in value.values():
            bounded(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            bounded(child, depth + 1)
    if depth == 0 and len(canonical_json(value)) > MAX_DOCUMENT_BYTES:
        raise ValueError("Revision exceeds 256 KiB")


def sealed_document(document: dict[str, Any], revision: int, parent: str | None) -> dict[str, Any]:
    bounded(document)
    from menumotion_api.figure_workflow import refresh_workflow

    document = refresh_workflow(document)
    value = {**document, "revision": revision, "parent_hash": parent, "content_hash": None}
    project = ProjectSpec.model_validate(value, strict=True)
    scenes = [seal(scene) for scene in project.storyboard.scenes]
    storyboard = seal(project.storyboard.model_copy(update={"scenes": scenes}))
    lab = project.lab
    if lab is not None:
        lab = seal(lab.model_copy(update={"chapters": [seal(chapter) for chapter in lab.chapters]}))
    result = seal(
        project.model_copy(
            update={"storyboard": storyboard, "lab": lab, "page": seal(project.page)}
        )
    ).model_dump(mode="json")
    bounded(result)
    return result


def checked_document(document: dict[str, Any], *, synthetic: bool = False) -> ProjectSpec:
    bounded(document)
    project = ProjectSpec.model_validate(document, strict=True)
    parts = [
        project,
        project.brief,
        project.evidence,
        project.storyboard,
        project.page,
        *project.storyboard.scenes,
    ]
    if project.lab is not None:
        parts += [project.lab, *project.lab.chapters]
    if project.storyboard.figure_workflow is not None:
        parts += project.storyboard.figure_workflow.proposals
        scene_hashes = {scene.id: scene.content_hash for scene in project.storyboard.scenes}
        for proposal in project.storyboard.figure_workflow.proposals:
            if any(scene_hashes.get(b.scene_id) != b.scene_hash for b in proposal.production):
                raise ValueError("Figure proposal production binding is stale")
    if not all(verify_content_hash(part) for part in parts):
        raise ValueError("Stored revision has an invalid content hash")
    if synthetic:
        labels: list[str | None] = [scene.evidence_label for scene in project.storyboard.scenes]
        labels += [getattr(item, "evidence_label", None) for item in project.evidence.items]
        if project.lab is not None:
            labels += [project.lab.evidence_label]
            labels += [chapter.evidence_label for chapter in project.lab.chapters]
        if project.page.status != "synthetic_fixture" or "recorded_data" in labels:
            raise ValueError(
                "Synthetic revisions must retain fixture status and generated-data labels"
            )
    return project


def merge_fields(original: Any, patch: Any) -> Any:
    # Object fields merge; arrays and null replace the value. Null is not deletion.
    if isinstance(original, dict) and isinstance(patch, dict):
        result = deepcopy(original)
        for key, value in patch.items():
            result[key] = merge_fields(result.get(key), value)
        return result
    return deepcopy(patch)


def apply_patch(
    document: dict[str, Any],
    patch: dict[str, Any],
    *,
    figure_assessments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    bounded(patch)
    if not patch or not patch.keys() <= EDITABLE:
        raise ValueError("Patches may edit only storyboard, lab and page fields")
    value = merge_fields(document, patch)
    if not isinstance(value.get("storyboard"), dict):
        raise ValueError("Storyboard must be an object")
    before = document["storyboard"].get("figure_workflow")
    after = value["storyboard"].get("figure_workflow")
    if before is None and after is not None:
        from menumotion_api.figure_workflow import initial_workflow

        requested = FigureWorkflow.model_validate(after)
        known = {item["id"] for item in document["evidence"]["items"] if item["kind"] == "figure"}
        if set(requested.choices) != known or requested.assessments:
            raise ValueError(
                "Enable figure review with exact source choices and no client assessments"
            )
        value = initial_workflow(value, requested.choices, figure_assessments or [])
    if before is not None:
        FigureWorkflow.model_validate(after)
        if after is None or any(after.get(k) != before.get(k) for k in ("version", "assessments")):
            raise ValueError("Figure source assessments cannot be edited through draft patches")
        # Proposals are derived from current scenes and choices, never trusted client metadata.
        value["storyboard"]["figure_workflow"] = {**before, "choices": after["choices"]}
    return sealed_document(value, document["revision"], document["parent_hash"])


def editable_content(document: dict[str, Any]) -> dict[str, Any]:
    return {key: document[key] for key in EDITABLE}


def authored_content(document: dict[str, Any]) -> dict[str, Any]:
    """Editable content without derived parts, to tell a real author edit from drift.

    Figure proposals are rebuilt on every save from the scenes, the author's choices and
    the current adapter versions, and content hashes follow from the rest. An adapter
    code change alone must not make an untouched draft look edited (2026-11-20: that
    blocked "Apply accepted changes" with a hidden 409).
    """

    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k != "content_hash"}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value

    content: dict[str, Any] = strip(editable_content(document))
    workflow = (content.get("storyboard") or {}).get("figure_workflow")
    if isinstance(workflow, dict):
        workflow.pop("proposals", None)
    return content


def diff(before: Any, after: Any, limit: int = 200) -> dict[str, Any]:
    changes: list[dict[str, Any]] = []
    total = 0

    def visit(left: Any, right: Any, path: str) -> None:
        nonlocal total
        if not isinstance(left, (dict, list)) and type(left) is type(right) and left == right:
            return
        if isinstance(left, dict) and isinstance(right, dict):
            for key in sorted(left.keys() | right.keys()):
                if key == "content_hash":
                    continue  # Derived hashes add noise without explaining an edit.
                pointer = path + "/" + key.replace("~", "~0").replace("/", "~1")
                if key in left and key in right:
                    visit(left[key], right[key], pointer)
                else:
                    record(pointer, key in left, left.get(key), key in right, right.get(key))
        elif isinstance(left, list) and isinstance(right, list):
            for index in range(max(len(left), len(right))):
                pointer = path + f"/{index}"
                if index < min(len(left), len(right)):
                    visit(left[index], right[index], pointer)
                else:
                    record(
                        pointer,
                        index < len(left),
                        left[index] if index < len(left) else None,
                        index < len(right),
                        right[index] if index < len(right) else None,
                    )
        else:
            record(path, True, left, True, right)

    def record(path: str, had_before: bool, left: Any, has_after: bool, right: Any) -> None:
        nonlocal total
        total += 1
        if len(changes) < limit:
            changes.append(
                {
                    "path": path,
                    "before_present": had_before,
                    "before": left,
                    "after_present": has_after,
                    "after": right,
                }
            )

    visit(before, after, "")
    return {"changes": changes, "total_changes": total, "truncated": total > limit}

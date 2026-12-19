"""One scene outcome for previews, explicit alternative selection and production gates."""

from typing import Any

from menumotion_agent.adapters.code_policy import code_hash

from menumotion_specs.canonical import content_hash

NOT_GENERATED = "scene_not_generated"
SOURCE_TEMPLATES = {"figure_callout@1", "image_compare@1", "native_microscopy@1"}
RENDERERS = {
    "manim": "Manim",
    "blender_workbench": "Blender Workbench",
    "blender_cycles": "Blender Cycles",
}


def choice_fingerprint(scene: dict[str, Any]) -> str:
    return content_hash(
        {
            key: scene.get(key)
            for key in (
                "id",
                "title",
                "evidence_label",
                "overlays",
                "narration",
                "sources",
                "direction",
                "visual",
                "generation",
            )
        }
    )


def scene_outcome(scene: dict[str, Any], *, detailed: bool = False) -> dict[str, Any]:
    visual = scene.get("visual") or {}
    generation = scene.get("generation") or {}
    direction = scene.get("direction") or {}
    requested = direction.get("renderer")
    if requested is None and generation.get("adapter"):
        requested = (
            (
                "blender_cycles"
                if generation.get("render_style") == "realistic"
                else "blender_workbench"
            )
            if generation["adapter"] == "blender_code"
            else "manim"
        )
    history = generation.get("history") or []
    selected: dict[str, Any] = next(
        (a for a in history if a["attempt"] == generation.get("selected_attempt")), {}
    )
    last = history[-1] if history else {}
    code = visual.get("adapter") in {"manim_code", "blender_code"}
    selected_code = code and generation.get("route") == "generated"
    params = visual.get("params") or {}
    invalid_identity = code and (
        not isinstance(params.get("code"), str)
        or code_hash(params["code"]) != params.get("code_hash")
    )
    source_matches = bool(
        selected
        and selected.get("source")
        and selected["source"]["sha256"] == visual.get("params", {}).get("code_hash")
    )
    static = (
        "passed"
        if source_matches and selected["outcome"] != "static_rejected"
        else "rejected"
        if last.get("outcome") == "static_rejected"
        else "unknown"
    )
    rendered = (
        "rendered"
        if source_matches and (selected.get("frames") or selected.get("preview"))
        else ("failed" if last.get("outcome") == "render_failed" else "unknown")
    )
    stale_candidate = bool(selected_code and selected.get("source") and not source_matches)
    qa_current = False
    if selected_code and not invalid_identity and generation.get("render_hash"):
        from menumotion_api.planner.generated_video import preview_fingerprint
        from menumotion_specs.models import CodeScene

        try:
            payload = CodeScene.model_validate(params)
            narration = scene.get("narration") or {}
            qa_current = (
                generation["render_hash"] == preview_fingerprint(payload)
                and abs(payload.duration_s - (narration.get("end", 0) - narration.get("start", 0)))
                < 0.01
            )
        except ValueError:
            invalid_identity = True
    if selected_code and not qa_current:
        rendered = "unknown"
    qa = (
        generation.get("review_status")
        if selected_code and qa_current and not stale_candidate and not invalid_identity
        else None
    )
    accepted = bool(visual and scene.get("alternative_choice") == choice_fingerprint(scene))
    marker = any(i.get("code") == NOT_GENERATED for i in scene.get("unresolved", []))
    failed = generation.get("route") == "fallback"
    custom = detailed or bool(direction)
    exempt = visual.get("adapter") == "matplotlib" or visual.get("template") in SOURCE_TEMPLATES
    mismatch = bool(
        requested
        and code
        and (
            visual["adapter"] != ("manim_code" if requested == "manim" else "blender_code")
            or (
                requested == "blender_cycles"
                and visual.get("params", {}).get("render_style", "shaded") != "realistic"
            )
        )
    )
    awaiting = custom and bool(direction or generation.get("adapter")) and not code and not exempt
    fallback = (
        marker
        or failed
        or mismatch
        or awaiting
        or stale_candidate
        or (custom and generation.get("route") == "generated" and not code)
    )
    missing = "visual" in scene and not visual
    blocked = invalid_identity or missing or (not accepted and (marker or (custom and fallback)))
    if invalid_identity:
        status, label, message = (
            "invalid",
            "Selected code rejected",
            "Selected code no longer matches its declared source identity; "
            "regenerate or choose a valid alternative.",
        )
        static = "rejected"
    elif missing:
        status, label, message = (
            "missing",
            "No usable visual",
            "Generate a usable visual for this scene.",
        )
    elif accepted:
        status, label, message = (
            "alternative",
            "Author-selected alternative",
            "The author selected this alternative; generation findings remain in history.",
        )
    elif blocked:
        status, label = "not_generated", "Requested animation unavailable"
        message = f"{RENDERERS.get(requested or '', 'Custom animation')} requested; " + (
            "the selected visual is a fallback. Generate the requested animation "
            "or explicitly choose this alternative."
            if visual
            else "no matching generated visual is available."
        )
    elif fallback:
        status, label, message = (
            "fallback",
            "Fallback visual",
            "Showing the retained alternative after generation failed.",
        )
    elif selected_code and qa != "passed":
        status, label, message = (
            "needs_review",
            "Generated · Visual review needed",
            "This candidate rendered; visual QA is advisory and has not passed.",
        )
    else:
        status, label, message = (
            "ready",
            "Generated" if selected_code else "Source / template visual",
            "Showing the selected visual.",
        )
    return {
        "status": status,
        "label": label,
        "message": message,
        "render_blocked": blocked,
        "alternative_available": bool(visual and fallback and not accepted),
        "requested_renderer": requested,
        "generated_adapter": generation.get("adapter"),
        "selected_adapter": visual.get("adapter"),
        "selected_template": visual.get("template"),
        "selected_candidate": generation.get("selected_attempt")
        if selected_code and not stale_candidate and not invalid_identity
        else None,
        "static_status": static,
        "generation_render_status": rendered,
        "qa_status": qa or "unavailable",
        "alternative_selected": accepted,
    }


def require_scene_visuals(scenes: list[dict[str, Any]], *, detailed: bool = False) -> None:
    from menumotion_pipeline.queue import JobConflict

    blocked = [(s.get("id", "scene"), scene_outcome(s, detailed=detailed)) for s in scenes]
    messages = [
        f"{sid}: {outcome['message']}" for sid, outcome in blocked if outcome["render_blocked"]
    ]
    if messages:
        raise JobConflict(" ".join(messages[:6]))

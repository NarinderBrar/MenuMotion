"""Explain project token use by purpose, latest plan run, scene and outcome (plan Phase 6).

Everything here is derived from existing records: gateway calls and the request IDs
each scene's generation record already keeps. Nothing is estimated or back-filled;
calls that no current scene references stay unlinked rather than being guessed.
"""

from collections import defaultdict
from typing import Any

# Ordered: the first matching prefix wins. Stages share `combined_plan`, so the
# prompt version is the only reliable signal for what a planning-stage call did.
PURPOSES: tuple[tuple[str, str], ...] = (
    ("generated-blender-qa", "visual_qa"),
    ("generated-manim-qa", "visual_qa"),
    ("generated-visual-qa", "visual_qa"),
    ("generated-blender-", "blender_generation"),
    ("generated-manim-", "manim_generation"),
    ("generated-inventory", "figure_inventory"),
    ("figure-inventory", "figure_inventory"),
    ("generated-style", "style"),
    ("generated-lab", "lab_generation"),
    ("evidence-", "evidence"),
    ("custom-topics", "key_claims"),
    ("combined-plan", "planning"),
    ("custom-storyboard", "planning"),
    ("production-shot-list", "planning"),
    ("production-scene-detail", "planning"),
    ("scene-repair", "scene_repair"),
    ("layout-repair", "scene_repair"),
    ("scoped-revision", "revision"),
    ("figure-analysis", "figure_analysis"),
    ("draft-instructions", "instructions"),
    ("asset-spec", "asset_spec"),
    ("asset-build", "asset_build"),
)
CODE_PURPOSES = {"blender_generation", "manim_generation"}
USABLE = {"ready", "needs_review"}


def purpose(stage: str, prompt_version: str) -> str:
    for prefix, name in PURPOSES:
        if prompt_version.startswith(prefix):
            return name
    return stage


def counted(call: dict[str, Any]) -> bool:
    """Same rule as lifetime totals: loopback inference is real, other simulation is not."""
    return not call["is_simulated"] or call["provider"] == "ollama_loopback"


def tokens(call: dict[str, Any]) -> int:
    return int(call["tokens_in"]) + int(call["tokens_out"])


def provider_failed(call: dict[str, Any]) -> bool:
    return call["status"] not in {"succeeded", "reserved"}


def totals(calls: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "calls": len(calls),
        "failed": sum(provider_failed(c) for c in calls),
        "unknown_usage": sum(not c["usage_confirmed"] and c["status"] != "reserved" for c in calls),
        "input_tokens": sum(int(c["tokens_in"]) for c in calls),
        "output_tokens": sum(int(c["tokens_out"]) for c in calls),
        "cache_read_tokens": sum(int(c["cache_read_input_tokens"]) for c in calls),
        "total_tokens": sum(tokens(c) for c in calls),
    }


def ranked(groups: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = [
        {"purpose": name, **totals(items)} for name, items in groups.items()
    ]
    return sorted(rows, key=lambda row: (-int(row["total_tokens"]), str(row["purpose"])))


def attribute(
    calls: list[dict[str, Any]],
    scenes: list[dict[str, Any]],
    outcomes: dict[str, dict[str, Any]],
    assets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Break counted calls down without counting any call twice.

    `outcomes` maps scene id to its `scene_outcome`. A request referenced by more
    than one scene (style, shared inventory) is reported once as shared work.
    """
    calls = [dict(c, purpose=purpose(c["stage"], c["prompt_version"])) for c in calls if counted(c)]
    by_purpose: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for call in calls:
        by_purpose[call["purpose"]].append(call)
    purposes = ranked(by_purpose)

    planning = [c["created_at"] for c in calls if c["purpose"] == "planning"]
    since = max(planning) if planning else None
    latest = [c for c in calls if since is not None and c["created_at"] >= since]
    latest_run = (
        None
        if since is None
        else {
            "since": since.isoformat() if hasattr(since, "isoformat") else str(since),
            **totals(latest),
            "purposes": ranked(
                {
                    name: [c for c in latest if c["purpose"] == name]
                    for name in {c["purpose"] for c in latest}
                }
            ),
        }
    )

    owners: dict[str, set[str]] = defaultdict(set)
    for scene in scenes:
        for request_id in (scene.get("generation") or {}).get("request_ids") or []:
            owners[str(request_id)].add(str(scene.get("id")))
    by_request: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for call in calls:
        if call["request_id"] is not None:
            by_request[str(call["request_id"])].append(call)
    shared = [
        c for request_id, ids in owners.items() if len(ids) > 1 for c in by_request[request_id]
    ]

    rows: list[dict[str, Any]] = []
    code_calls: list[dict[str, Any]] = []
    rejected = 0
    usable = 0
    generated = 0
    for scene in scenes:
        scene_id = str(scene.get("id"))
        generation = scene.get("generation") or {}
        own = [
            c
            for request_id in generation.get("request_ids") or []
            if owners[str(request_id)] == {scene_id}
            for c in by_request[str(request_id)]
        ]
        code = [c for c in own if c["purpose"] in CODE_PURPOSES]
        outcome = outcomes.get(scene_id, {})
        is_generated = bool(generation.get("adapter"))
        is_usable = bool(
            is_generated
            and generation.get("route") == "generated"
            and outcome.get("status") in USABLE
            and outcome.get("selected_candidate") is not None
        )
        generated += is_generated
        usable += is_usable
        code_calls.extend(code)
        if not is_usable:
            rejected += sum(tokens(c) for c in code)
        rows.append(
            {
                "scene_id": scene_id,
                "title": str(scene.get("title") or "")[:160],
                "status": outcome.get("status", "unknown"),
                "label": outcome.get("label", ""),
                "adapter": generation.get("adapter"),
                "usable": is_usable,
                "attempts": int(generation.get("attempts") or 0),
                "own_tokens": sum(tokens(c) for c in own),
                "code_tokens": sum(tokens(c) for c in code),
                "provider_failed_tokens": sum(tokens(c) for c in code if provider_failed(c)),
            }
        )

    # Shared asset builds (plan Phase 7) are counted once per asset, never per scene.
    asset_rows = []
    asset_calls: list[dict[str, Any]] = []
    for record in assets or []:
        own = [c for rid in record.get("request_ids", []) for c in by_request[str(rid)]]
        asset_calls.extend(own)
        users = [
            str(scene.get("id"))
            for scene in scenes
            if any(
                instance.get("asset_id") == record["id"]
                for instance in ((scene.get("visual") or {}).get("params") or {}).get("assets", [])
            )
        ]
        asset_rows.append(
            {
                "asset_id": record["id"],
                "subject": str(record.get("spec", {}).get("subject", ""))[:200],
                "status": record.get("status", "unknown"),
                "scientific_status": record.get("spec", {}).get("status", "illustrative"),
                "tokens": sum(tokens(c) for c in own),
                "build_attempts": sum(c["purpose"] == "asset_build" for c in own),
                "used_by": users,
            }
        )
    linked = (
        {id(c) for c in shared}
        | {id(c) for c in asset_calls}
        | {
            id(c)
            for request_id, ids in owners.items()
            if len(ids) == 1
            for c in by_request[request_id]
        }
    )
    code_total = sum(tokens(c) for c in code_calls)
    return {
        "purposes": purposes,
        "latest_run": latest_run,
        "scenes": rows,
        "shared_scene_tokens": sum(tokens(c) for c in shared),
        "assets": asset_rows,
        "unlinked_tokens": sum(tokens(c) for c in calls if id(c) not in linked),
        "generation": {
            "scenes": generated,
            "usable_scenes": usable,
            "code_tokens": code_total,
            "rejected_tokens": rejected,
            "provider_failed_tokens": sum(tokens(c) for c in code_calls if provider_failed(c)),
            "tokens_per_usable_scene": round(code_total / usable) if usable else None,
        },
    }

"""Deterministic preflight of requested Blender effects the bounded generator cannot make.

The generated Blender checker allows keyframes on location, rotation_euler and scale
only, rejects modifiers, shape keys and simulations, and lets the scene build any
static mesh with from_pydata. Requests outside that are named before code generation,
so the generator gets an honest approximation and the author sees the limitation,
instead of a model call spent on code the checker must reject. Nothing is blocked:
the author's treatment is kept for recovery once support exists.
"""

import re
from typing import Any

CAPABILITY_LIMIT = "renderer_capability_limit"

# (id, pattern, what cannot be generated, supported approximation)
GAPS: tuple[tuple[str, str, str, str], ...] = (
    (
        "deformation",
        r"\b(deform\w*|morph\w*|bend(?:s|ing)?|flex\w*|roll(?:s|ed|ing)? up|"
        r"curl\w*|wrinkl\w*|shape[- ]?keys?)\b",
        "continuous mesh deformation or morphing",
        "show stages as separate static meshes that swap or scale between keyframes",
    ),
    (
        "simulation",
        r"\b(fluid|smoke|particle system|cloth|soft[- ]?body|physics simulation|"
        r"rigid[- ]?body)\b",
        "fluid, particle, cloth or physics simulation",
        "animate a bounded set of simple meshes (for example spheres for bubbles) with "
        "keyframed location and scale",
    ),
    (
        "material_animation",
        r"\b(fade\w*|glow\w* (?:up|brighter)|colou?r (?:change|shift)\w*|"
        r"(?:become|turn)s? transparent|dissolv\w*|pulsing light)\b",
        "animated colour, transparency or emission",
        "keep materials fixed; reveal or hide objects by moving or scaling them",
    ),
    (
        "boolean_cutaway",
        r"\b(boolean|modifier|cut[- ]?away|cross[- ]?section)\b",
        "modifier-based cutaways",
        "build the already-cut geometry directly with from_pydata or half primitives",
    ),
)


def blender_gaps(texts: list[str]) -> list[dict[str, str]]:
    """Gaps named in the scene's direction and author request, in a fixed order."""
    joined = " ".join(t for t in texts if t).lower()
    found = []
    for gap_id, pattern, limit, approximation in GAPS:
        match = re.search(pattern, joined)
        if match:
            found.append(
                {
                    "id": gap_id,
                    "requested": match.group(0)[:60],
                    "unsupported": limit,
                    "approximation": approximation,
                }
            )
    return found


def direction_texts(direction: Any, request: str) -> list[str]:
    if direction is None:
        return [request]
    return [
        request,
        direction.visual_intent,
        direction.motion,
        direction.camera,
        *direction.objects,
    ]


def capability_issue(gaps: list[dict[str, str]]) -> dict[str, Any]:
    """Advisory (`info`) note on the scene; it never blocks Render."""
    names = "; ".join(f"{g['unsupported']} ('{g['requested']}')" for g in gaps)
    return {
        "code": CAPABILITY_LIMIT,
        "severity": "info",
        "message": (
            f"The Blender generator cannot yet make {names}. "
            "The animation approximates it; the requested treatment is kept."
        )[:1000],
        "field_path": "direction",
        "evidence_ids": [],
    }

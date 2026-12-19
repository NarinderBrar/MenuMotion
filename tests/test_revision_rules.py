"""Field patch validation, nested seals and diffs explain changes without losing JSON types."""

from copy import deepcopy
from typing import Any
from uuid import uuid4

import pytest
from menumotion_api.revision_rules import apply_patch, bounded, checked_document, diff
from menumotion_api.revisions import DraftPatch
from scripts.check_local_revisions import fixture_document


def test_patch_reseals_children_and_preserves_source_contracts() -> None:
    original = fixture_document(uuid4())
    scenes = deepcopy(original["storyboard"]["scenes"])
    scenes[0]["title"] = "An edited scene"
    edited = apply_patch(original, {"storyboard": {"scenes": scenes}})
    checked_document(edited)
    assert edited["brief"] == original["brief"] and edited["evidence"] == original["evidence"]
    assert edited["storyboard"]["content_hash"] != original["storyboard"]["content_hash"]
    assert (
        edited["storyboard"]["scenes"][0]["content_hash"]
        != original["storyboard"]["scenes"][0]["content_hash"]
    )
    assert original["storyboard"]["scenes"][0]["title"] != "An edited scene"


@pytest.mark.parametrize(
    "patch",
    [
        {"revision": 2},
        {"evidence": {}},
        {"brief": {}},
        {"project_id": "foreign"},
        {"parent_hash": None},
        {"storyboard": {"scenes": []}},
    ],
)
def test_protected_or_invalid_fields_cannot_be_patched(patch: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        apply_patch(fixture_document(uuid4()), patch)


def test_unknown_sources_do_not_enter_a_valid_draft() -> None:
    original = fixture_document(uuid4())
    scenes = deepcopy(original["storyboard"]["scenes"])
    scenes[0]["sources"][0]["evidence_id"] = "unknown-evidence"
    with pytest.raises(ValueError):
        apply_patch(original, {"storyboard": {"scenes": scenes}})


def test_diff_preserves_boolean_vs_number_and_escapes_keys() -> None:
    result = diff({"a/b~c": {"x": True}}, {"a/b~c": {"x": 1}})
    assert result["changes"] == [
        {
            "path": "/a~1b~0c/x",
            "before_present": True,
            "before": True,
            "after_present": True,
            "after": 1,
        }
    ]
    assert diff({"content_hash": "old"}, {"content_hash": "new"})["total_changes"] == 0


def test_diff_reports_removal_and_bounds_output() -> None:
    result = diff({"values": [1, None]}, {"values": [2]}, limit=1)
    assert result["truncated"] and result["total_changes"] == 2
    removed = diff({"x": None}, {})["changes"][0]
    assert removed["before_present"] and not removed["after_present"]


def test_nested_hash_damage_and_oversized_or_deep_json_are_rejected() -> None:
    document = fixture_document(uuid4())
    document["storyboard"]["scenes"][0]["title"] = "Tampered"
    with pytest.raises(ValueError, match="hash"):
        checked_document(document)
    with pytest.raises(ValueError, match="256 KiB"):
        bounded({"text": "x" * (512 * 1024)})
    deep: object = None
    for _ in range(34):
        deep = [deep]
    with pytest.raises(ValueError, match="32 levels"):
        bounded(deep)


@pytest.mark.parametrize("value", [float("nan"), 2**54, "x" * (512 * 1024)])
def test_invalid_patch_is_rejected_before_request_hashing(value: object) -> None:
    with pytest.raises(ValueError):
        DraftPatch.model_validate(
            {"base_revision": 1, "expected_version": 0, "patch": {"page": {"title": value}}}
        )


def test_authored_content_ignores_derived_workflow_and_hashes() -> None:
    from copy import deepcopy

    from menumotion_api.revision_rules import authored_content

    base: dict[str, Any] = {
        "content_hash": "sha256:" + "0" * 64,
        "storyboard": {
            "content_hash": "sha256:" + "1" * 64,
            "scenes": [{"id": "s1", "title": "Hook", "content_hash": "sha256:" + "2" * 64}],
            "figure_workflow": {
                "choices": {"f1": "animate"},
                "proposals": [{"production": [{"adapter_version": "manim-code-1"}]}],
            },
        },
        "lab": None,
        "page": {"title": "Page"},
    }
    drifted = deepcopy(base)
    # A rebuilt adapter changes derived proposals and every hash, not the author's work.
    drifted["storyboard"]["figure_workflow"]["proposals"][0]["production"][0]["adapter_version"] = (
        "manim-code-2"
    )
    drifted["storyboard"]["content_hash"] = "sha256:" + "3" * 64
    drifted["storyboard"]["scenes"][0]["content_hash"] = "sha256:" + "4" * 64
    assert authored_content(drifted) == authored_content(base)
    chosen = deepcopy(base)
    chosen["storyboard"]["figure_workflow"]["choices"]["f1"] = "original"
    assert authored_content(chosen) != authored_content(base)
    edited = deepcopy(base)
    edited["storyboard"]["scenes"][0]["title"] = "New hook"
    assert authored_content(edited) != authored_content(base)
    # The caller's document is never modified.
    assert base["storyboard"]["figure_workflow"]["proposals"]

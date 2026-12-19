"""The published adapter stubs are deterministic and prompt safe."""

import json
import os
import subprocess
import sys

from menumotion_api.planner.catalog import stub_catalog


def test_catalog_inventory_and_closed_schemas() -> None:
    catalog = stub_catalog()
    assert len(catalog.templates) == 33
    assert {item.name for item in catalog.templates} == {
        "bar_compare@1",
        "benchmark_compare@1",
        "heatmap_reveal@1",
        "scalar_field_map@1",
        "masked_field_compare@1",
        "mesh_field@1",
        "trajectory_playback@1",
        "structure_trace@1",
        "ode_trace@1",
        "volcano_plot@1",
        "histogram_reveal@1",
        "distribution_compare@1",
        "image_compare@1",
        "cargo_transport@1",
        "equation_explain@1",
        "linear_model_explain@1",
        "pipeline_trace@1",
        "title_card@1",
        "concept_sketch@1",
        "stage_sequence@1",
        "flow_chain@1",
        "figure_callout@1",
        "equation_build@1",
        "line_reveal@1",
        "scatter_fit@1",
        "mechanism_sequence@1",
        "network_graph@1",
        "hero_object_closeup@1",
        "csv_explorer@1",
        "precomputed_sweep@1",
        "generated_lab@1",
        "feedback_delay_lab@1",
        "native_microscopy@1",
    }
    for item in catalog.templates:
        assert item.status == (
            "stub" if item.name in {"csv_explorer@1", "precomputed_sweep@1"} else "implemented"
        )
        assert item.params_schema["type"] == "object"
        assert item.params_schema["additionalProperties"] is False
        assert "required" in item.params_schema
        assert item.description and item.representative_frame
        assert (item.surface == "lab") == (item.lab_mode is not None)
    listing = catalog.prompt_listing()
    assert [entry["name"] for entry in listing] == sorted(entry["name"] for entry in listing)
    assert json.loads(json.dumps(listing)) == listing
    assert all("status" not in entry for entry in listing)


def test_digest_stable_across_processes_and_hash_seeds() -> None:
    expected = stub_catalog().digest()
    assert expected == stub_catalog().digest()
    for seed in ("1", "8192"):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from menumotion_api.planner.catalog import stub_catalog; "
                "print(stub_catalog().digest())",
            ],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
        )
        assert result.stdout.strip() == expected


def test_catalog_instances_are_independent() -> None:
    first = stub_catalog()
    first.templates[0].params_schema["properties"].clear()
    assert first.digest() != stub_catalog().digest()

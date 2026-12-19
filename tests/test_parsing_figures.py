def test_profile_ids_skip_figures_extracted_from_the_manuscript() -> None:
    from menumotion_api.parsing_figures import profile_ids

    sources = [
        {"source_id": "b", "profile_id": "p2"},
        {"source_id": "a", "profile_id": "p1"},
        {"source_id": "fig", "path": "pdf-figure-1.png", "role": "figure"},
    ]
    assert profile_ids(sources) == ["p1", "p2"]


def test_all_extracted_figures_have_stable_private_identities_and_page_provenance() -> None:
    from menumotion_api.intake_figures import extracted_figures

    parent = "sha256:" + "a" * 64
    crop = {
        "sha256": "sha256:" + "b" * 64,
        "artifact_id": "private-crop",
        "source_sha256": parent,
        "caption": "Figure 1. A supported diagram.",
        "page": 1,
    }
    source = {
        "source_id": "paper",
        "path": "paper.pdf",
        "sha256": parent,
        "report": {
            "kind": "pdf",
            "figures": [crop, {**crop, "page": 3}, {**crop, "source_sha256": "wrong"}],
        },
    }
    figures = extracted_figures([source])
    assert len(figures) == 1 and figures[0]["pages"] == [1, 3]
    assert figures[0]["label"] == "Figure 1" and figures[0]["artifact_id"] == "private-crop"
    assert extracted_figures([source]) == figures
    assert extracted_figures([{**source, "source_id": "other-paper"}])[0]["id"] != figures[0]["id"]


def test_unselected_crops_still_enter_evidence_with_the_pdf_as_parent() -> None:
    from menumotion_api.evidence.rules import Proposal, build

    source = {
        "source_id": "paper",
        "path": "paper.pdf",
        "role": "manuscript",
        "sha256": "sha256:" + "a" * 64,
        "report": {
            "kind": "pdf",
            "figures": [
                {
                    "sha256": "sha256:" + "b" * 64,
                    "artifact_id": "private-crop",
                    "source_sha256": "sha256:" + "a" * 64,
                    "caption": "Figure 1. Original diagram from the paper.",
                    "page": 2,
                }
            ],
        },
    }
    result = build([source], Proposal())
    figure = next(item for item in result["pack"]["items"] if item["kind"] == "figure")
    assert figure["source"]["artifact_hash"] == source["sha256"]
    assert figure["source"]["page"] == 2 and figure["evidence_label"] == "illustration"
    assert result["source_bindings"][figure["id"]] == "paper"

"""Quote checks preserve page identity and meaning; unresolved evidence stays out of findings."""

from copy import deepcopy
from typing import Any
from uuid import UUID

import pytest
from menumotion_api.evidence.rules import (
    Candidate,
    Proposal,
    build,
    context_for,
    extractive_proposal,
    media_plan,
    quote_matches,
)

from menumotion_specs import verify_content_hash
from menumotion_specs.models import EvidencePack, ResearchBrief

PDF = "00000000-0000-4000-8000-000000000001"
CSV = "00000000-0000-4000-8000-000000000002"
QUOTE = "Synthetic model output does not establish work extraction."


def sources() -> list[dict[str, Any]]:
    return [
        {
            "source_id": PDF,
            "profile_id": "profile-pdf",
            "path": "manuscript.pdf",
            "role": "manuscript",
            "sha256": "sha256:" + "a" * 64,
            "report": {
                "kind": "pdf",
                "pages": 2,
                "extractable_text": True,
                "chunks": [
                    {"text": QUOTE, "anchor": {"page": 1, "offset": 0, "layer": "native_pdf_text"}},
                    {
                        "text": "A second page contains different evidence.",
                        "anchor": {"page": 2, "offset": 0, "layer": "native_pdf_text"},
                    },
                ],
            },
        },
        {
            "source_id": CSV,
            "profile_id": "profile-csv",
            "path": "data.csv",
            "role": "dataset",
            "sha256": "sha256:" + "b" * 64,
            "evidence_label": "model_output",
            "columns": {
                "speed": {"type": "DOUBLE", "unit": "µm/s"},
                "condition": {"type": "VARCHAR", "unit": None},
            },
            "report": {"kind": "csv", "row_count": 2, "columns": {"speed": {}, "condition": {}}},
        },
    ]


def candidate(**changes: Any) -> Candidate:
    return Candidate.model_validate(
        {
            "source_id": PDF,
            "page": 1,
            "quote": QUOTE,
            "statement": QUOTE,
            "evidence_label": "model_output",
            **changes,
        }
    )


def test_page_source_and_negation_must_match() -> None:
    source = sources()[0]
    assert quote_matches(source, 1, QUOTE.replace(" ", "\n"))
    assert not quote_matches(source, 2, QUOTE)
    assert not quote_matches(source, 1, QUOTE.replace("does not", "does"))
    assert not quote_matches(source, 3, QUOTE)
    source["report"]["extractable_text"] = False
    assert not quote_matches(source, 1, QUOTE)


def test_normalization_does_not_fold_case_units_or_exponents() -> None:
    source = sources()[0]
    source["report"]["chunks"][0]["text"] = "MSD = 2 µm²; café"
    assert quote_matches(source, 1, "MSD = 2 µm²; cafe\u0301")
    assert not quote_matches(source, 1, "MSD = 2 µm2; café")
    assert not quote_matches(source, 1, "msd = 2 µm²; café")


def test_native_chunks_join_only_contiguous_offsets_and_docling_items_do_not_join() -> None:
    source = sources()[0]
    source["report"]["chunks"] = [
        {
            "text": "Synthetic model ",
            "anchor": {"page": 1, "offset": 0, "layer": "native_pdf_text"},
        },
        {
            "text": "output is illustrative.",
            "anchor": {"page": 1, "offset": 16, "layer": "native_pdf_text"},
        },
    ]
    assert quote_matches(source, 1, "Synthetic model output is illustrative.")
    source["report"]["chunks"][1]["anchor"]["offset"] = 20
    assert not quote_matches(source, 1, "Synthetic model output is illustrative.")
    source["report"]["chunks"] = [
        {"text": "Synthetic model", "anchor": {"page": 1}},
        {"text": "output is illustrative.", "anchor": {"page": 1}},
    ]
    assert not quote_matches(source, 1, "Synthetic model output is illustrative.")


def test_stable_ids_verified_findings_and_shared_contract_hashes() -> None:
    proposal = Proposal(
        candidates=[candidate()], problem=0, method=0, findings=[0], limitations=[0]
    )
    first, second = build(sources(), proposal), build(sources(), proposal)
    assert first == second and not first["planning_ready"]
    pack = EvidencePack.model_validate(first["pack"])
    brief = ResearchBrief.model_validate(first["brief"])
    assert verify_content_hash(pack) and verify_content_hash(brief)
    claim = next(item for item in pack.items if item.kind == "claim")
    assert claim.quote_verified and brief.findings[0].evidence_ids == [claim.id]
    assert first["source_bindings"][claim.id] == PDF


def test_grounded_brief_can_plan_only_with_ready_intake_and_never_auto_approves() -> None:
    proposal = Proposal(
        candidates=[candidate()], problem=0, method=0, findings=[0], limitations=[0]
    )
    blocked = build(sources(), proposal, mode="local_semantic_preview")
    assert not blocked["planning_ready"]
    ready = build(sources(), proposal, mode="local_semantic_preview", intake_ready=True)
    assert ready["planning_ready"] and not ready["approved"]
    assert any(
        issue["code"] == "author_review_pending" and issue["severity"] == "warning"
        for issue in ready["pack"]["unresolved"]
    )
    # A real paper may not state every part; missing ones are warnings for the author.
    partial = build(
        sources(),
        Proposal(candidates=[candidate()], findings=[0]),
        mode="local_semantic_preview",
        intake_ready=True,
    )
    assert partial["planning_ready"] and not partial["approved"]
    assert {
        issue["field_path"]
        for issue in partial["pack"]["unresolved"]
        if issue["code"] == "brief_missing" and issue["severity"] == "warning"
    } == {"brief/problem", "brief/method", "brief/limitations"}
    # Without a single finding there is nothing to plan a video from.
    invalid = build(
        sources(),
        Proposal(candidates=[candidate()], problem=0, method=0, limitations=[0]),
        mode="local_semantic_preview",
        intake_ready=True,
    )
    assert not invalid["planning_ready"] and not invalid["approved"]


@pytest.mark.parametrize(
    "change,code",
    [
        ({"page": 2}, "unmatched_quote"),
        ({"source_id": CSV}, "unmatched_quote"),
        ({"statement": "This proves work extraction."}, "interpretation_unreviewed"),
        ({"evidence_label": None}, "evidence_label_unresolved"),
        ({"evidence_label": "recorded_data"}, "evidence_label_unresolved"),
    ],
)
def test_bad_claims_are_unresolved_and_never_populate_brief_findings(
    change: dict[str, Any], code: str
) -> None:
    result = build(sources(), Proposal(candidates=[candidate(**change)], findings=[0]))
    assert code in {issue["code"] for issue in result["pack"]["unresolved"]}
    assert not any(item["kind"] == "claim" for item in result["pack"]["items"])
    assert result["brief"]["findings"] == []


def test_dataset_hash_columns_and_units_come_from_frozen_source() -> None:
    data = sources()
    result = build(data, Proposal())
    item = result["pack"]["items"][0]
    assert item["source"]["dataset_hash"] == data[1]["sha256"]
    assert item["units"] == {"speed": "µm/s", "condition": "1"}
    data[1]["columns"]["speed"]["unit"] = None
    result = build(data, Proposal())
    assert not result["pack"]["items"]
    assert "dataset_units" in {issue["code"] for issue in result["pack"]["unresolved"]}


def test_extractive_preview_does_not_infer_labels_or_interpretation() -> None:
    data = sources()
    context = context_for(data)
    proposal = extractive_proposal(context)
    assert proposal.candidates and all(item.evidence_label is None for item in proposal.candidates)
    result = build(data, proposal)
    assert all(check["matched"] for check in result["quote_checks"])
    assert not result["brief"]["findings"] and not result["planning_ready"]
    assert "evidence_label_unresolved" in {issue["code"] for issue in result["pack"]["unresolved"]}


def test_foreign_figure_hash_and_ungrounded_equation_are_rejected() -> None:
    result = build(
        sources(),
        Proposal(
            candidates=[
                candidate(kind="figure", figure_hash="sha256:" + "c" * 64),
                candidate(kind="equation", statement="x = 2"),
            ]
        ),
    )
    codes = {issue["code"] for issue in result["pack"]["unresolved"]}
    assert {"figure_provenance", "equation_unmatched"} <= codes
    assert media_plan(
        sources(), Proposal(candidates=[candidate(kind="equation", statement="model output")])
    ) == [{"sha256": "sha256:" + "a" * 64, "kind": "page", "page": 1}]


def test_quote_candidate_order_does_not_change_persistent_id() -> None:
    a, b = (
        candidate(),
        candidate(
            page=2,
            quote="A second page contains different evidence.",
            statement="A second page contains different evidence.",
        ),
    )
    first = build(sources(), Proposal(candidates=[a, b]))
    second = build(sources(), Proposal(candidates=[b, a]))
    assert {item["id"] for item in first["pack"]["items"]} == {
        item["id"] for item in second["pack"]["items"]
    }
    assert sources()[0]["source_id"] == str(UUID(PDF))


def test_unicode_and_many_documents_cannot_overflow_context_or_omission_metadata() -> None:
    data = []
    for index in range(200):
        item = deepcopy(sources()[0])
        item["source_id"] = f"00000000-0000-4000-8000-{index:012d}"
        item["path"] = f"paper-{index}.pdf"
        item["report"]["pages"] = 100
        item["report"]["chunks"] = [
            {"text": "研究結果" * 500, "anchor": {"page": page}} for page in range(1, 101)
        ]
        data.append(item)
    context = context_for(data)
    from menumotion_api.llm.types import canonical

    assert len(canonical(context)) < 20000
    assert len(context["documents"]) <= 8 and len(context["omitted_pages"]) <= 32
    assert context["omitted_page_count"] > 100


def test_recorded_data_is_allowed_only_for_non_synthetic_projects() -> None:
    # Migration 026: a published paper may hold recorded data; a synthetic fixture never.
    proposal = Proposal(
        candidates=[candidate()], problem=0, method=0, findings=[0], limitations=[0]
    )
    recorded = sources()
    recorded[1]["evidence_label"] = "recorded_data"
    synthetic = build(recorded, proposal, mode="local_semantic_preview", intake_ready=True)
    assert not synthetic["planning_ready"]
    assert "dataset_label" in {issue["code"] for issue in synthetic["pack"]["unresolved"]}
    published = build(
        recorded, proposal, synthetic=False, mode="local_semantic_preview", intake_ready=True
    )
    assert published["planning_ready"]
    assert "dataset_label" not in {issue["code"] for issue in published["pack"]["unresolved"]}


def test_a_split_file_becomes_one_labelled_dataset_per_kind_of_row() -> None:
    # Plan 3.13: one CSV holds measured and interpolated rows marked by a text column.
    data = sources()
    data[1]["evidence_label"] = None
    data[1]["splits"] = [
        {"label": "recorded_data", "column": "condition", "values": ["val"]},
        {"label": "model_output", "column": "condition", "values": ["interpolation"]},
    ]
    result = build(data, Proposal(), synthetic=False)
    datasets = [item for item in result["pack"]["items"] if item["kind"] == "dataset"]
    assert [d["evidence_label"] for d in datasets] == ["recorded_data", "model_output"]
    assert all(d["source"]["columns"] == ["speed"] for d in datasets)
    assert [d["source"]["row_filter"]["values"] for d in datasets] == [["val"], ["interpolation"]]
    assert datasets[0]["id"] != datasets[1]["id"]
    # An unsplit file keeps exactly the old shape (no row_filter key, same hash inputs).
    plain = build(sources(), Proposal())["pack"]["items"][0]
    assert "row_filter" not in plain["source"]

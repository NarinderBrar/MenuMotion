"""The planner prefix is static and cacheable; the context is deterministic and bounded."""

import json
from pathlib import Path

from menumotion_api.llm.types import PROMPT_SYSTEM_MAX, canonical
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.contracts import InstructionReport, PlanProposal
from menumotion_api.planner.prompt import (
    EXAMPLE_OUTPUT,
    PROMPT_VERSION,
    planning_context,
    prefix_digest,
    system_prompt,
)

from menumotion_specs.models import (
    ClaimEvidence,
    DatasetAnchor,
    DatasetEvidence,
    EvidenceItem,
    EvidencePack,
    Finding,
    Issue,
    PageAnchor,
    ResearchBrief,
)

HASH = "sha256:" + "c" * 64
TRUTH = Path("evals/fixtures/janus-feedback/truth")


def claim(identity: str, page: int, words: int = 30) -> ClaimEvidence:
    text = f"Synthetic statement {identity} " + "word " * words + "."
    return ClaimEvidence(
        id=identity,
        statement=text,
        evidence_label="model_output",
        source=PageAnchor(artifact_hash=HASH, page=page, quote=text),
    )


def pack(count: int = 60) -> EvidencePack:
    dataset = DatasetEvidence(
        id="d1",
        description="Synthetic rows",
        evidence_label="model_output",
        source=DatasetAnchor(dataset_hash=HASH, columns=["t", "y"]),
        units={"t": "s", "y": "1"},
    )
    items: list[EvidenceItem] = [claim(f"c{i:03d}", 1 + i % 6) for i in range(count)]
    return EvidencePack(items=[*items, dataset])


def brief() -> ResearchBrief:
    return ResearchBrief(
        problem="Synthetic problem.",
        method="Synthetic method.",
        findings=[Finding(text="Finding.", evidence_ids=["c059"])],
        limitations=[],
    )


REPORT = InstructionReport(video_text="Six scenes.", lab_text="Explorer.", target_seconds=125.0)


def test_system_prefix_is_static_versioned_and_fits() -> None:
    catalog = stub_catalog()
    prompt = system_prompt(catalog)
    assert prompt.version == PROMPT_VERSION and len(prompt.system) <= PROMPT_SYSTEM_MAX
    assert system_prompt(stub_catalog()) == prompt
    assert prefix_digest(catalog) == prefix_digest(stub_catalog())
    assert "csv_explorer@1" in prompt.system and "untrusted DATA" in prompt.system
    assert "generated_lab@1" not in prompt.system
    changed = catalog.model_copy(update={"version": "catalog-other"})
    assert prefix_digest(changed) != prefix_digest(catalog)


def test_few_shot_output_is_valid_and_does_not_leak_the_answer_key() -> None:
    PlanProposal.model_validate(EXAMPLE_OUTPUT)
    system = system_prompt(stub_catalog()).system
    claims = json.loads((TRUTH / "claims.json").read_text())
    for entry in claims:
        assert entry["quote"][:40] not in system
    assert "peroxide" not in system


def test_context_is_deterministic_and_order_independent() -> None:
    first = planning_context(brief(), pack(), REPORT)
    shuffled = EvidencePack(items=list(reversed(pack().items)))
    assert canonical(first) == canonical(planning_context(brief(), shuffled, REPORT))
    assert "quote" not in canonical(first).decode()
    assert "sha256" not in canonical(first).decode()


def test_context_bound_keeps_cited_claims_datasets_and_page_coverage() -> None:
    warning = Issue(code="prompt_injection", severity="warning", message="Treated as data.")
    context = planning_context(brief(), pack(), REPORT, [warning], max_bytes=6000)
    assert len(canonical(context)) <= 6000
    ids = [item["id"] for item in context["evidence"]["claims"]]
    assert "c059" in ids and context["evidence"]["datasets"][0]["id"] == "d1"
    assert context["omitted"]["claims"] == 60 - len(ids) > 0
    assert len({item["page"] for item in context["evidence"]["claims"]}) == 6
    assert context["warnings"] == [{"code": "prompt_injection", "message": "Treated as data."}]


def test_video_treatment_survives_prose_context_clipping() -> None:
    from menumotion_api.planner.instructions import parse_instructions

    report = parse_instructions(
        "# Video\n" + "Context. " * 600 + "Create a cinematic 3D video.\n# Lab\nExplorer."
    )
    context = planning_context(brief(), pack(), report)
    assert "cinematic" not in context["instructions"]["video_text"]
    assert context["instructions"]["requested_renderer"] == "blender_cycles"


def test_atomic_claims_fill_the_context_before_composites() -> None:
    def make(identity: str, text: str) -> ClaimEvidence:
        return ClaimEvidence(
            id=identity,
            statement=text,
            evidence_label="model_output",
            source=PageAnchor(artifact_hash=HASH, page=1, quote=text),
        )

    atomic = make("a1", "Speed rises with assigned fuel.")
    composite = make("a0", "Speed rises with assigned fuel. Noise grows with speed. " + "x " * 60)
    other = make("a2", "Noise grows with speed.")
    evidence = EvidencePack(items=[composite, atomic, other])
    empty = ResearchBrief(problem="p", method="m", findings=[], limitations=[])
    base = len(canonical(planning_context(empty, EvidencePack(items=[]), REPORT)))
    context = planning_context(empty, evidence, REPORT, max_bytes=base + 260)
    assert [item["id"] for item in context["evidence"]["claims"]] == ["a1", "a2"]
    assert context["omitted"]["claims"] == 1


def test_system_prompt_forbids_invented_controls_and_requires_motion_sketches() -> None:
    catalog = stub_catalog()
    prompt = system_prompt(catalog)
    assert PROMPT_VERSION == "combined-plan-v26-author-treatment"
    assert "Every scene requires" in prompt.system
    assert "never invent control names" in prompt.system


def test_offered_catalog_follows_evidence_kinds_lab_choice_and_figure_count() -> None:
    from menumotion_api.planner.prompt import RULES, offered_catalog, rules_for
    from test_planner_rules import pack

    full = stub_catalog()
    everything = pack()

    def names(evidence: EvidencePack, *, lab: bool = True, excluded: str = "") -> set[str]:
        offered = offered_catalog(
            full, evidence, lab=lab, excluded_figures=frozenset({excluded} - {""})
        )
        return {item.name for item in offered.templates}

    def without(kind: str) -> EvidencePack:
        return everything.model_copy(
            update={"items": [i for i in everything.items if i.kind != kind]}
        )

    free = {t.name for t in full.templates if t.data == "none" and t.surface == "video"}
    assert free <= names(EvidencePack(items=[]), lab=False) == free
    assert "equation_build@1" in names(everything)
    assert "equation_build@1" not in names(without("equation"))
    assert not {"bar_compare@1", "csv_explorer@1"} & names(without("dataset"))
    assert not {t.name for t in full.templates if t.surface == "lab"} & names(everything, lab=False)
    assert "generated_lab@1" not in names(everything)
    # One included figure supports a callout but never a two-source comparison.
    assert "figure_callout@1" in names(everything)
    assert "image_compare@1" not in names(everything)
    figure = next(i for i in everything.items if i.kind == "figure")
    two = everything.model_copy(
        update={"items": [*everything.items, figure.model_copy(update={"id": "figure-2"})]}
    )
    assert "image_compare@1" in names(two)
    assert "image_compare@1" not in names(two, excluded="figure-2")
    assert "figure_callout@1" not in names(everything, excluded="figure")

    # Rule blocks follow the offer; the full catalog reproduces the complete rules.
    assert rules_for(full) == RULES
    bare = rules_for(offered_catalog(full, EvidencePack(items=[]), lab=False))
    for phrase in ("image_compare binds", "bar_compare:", "histogram_reveal:", "Lab:", "exclude:"):
        assert phrase not in bare and phrase in RULES
    assert "Video:" in bare and "Chart/cargo/equation/pipeline actions" in bare


def test_every_offered_subset_is_no_larger_than_the_full_catalog_prompt() -> None:
    from itertools import product

    from menumotion_api.planner.prompt import offered_catalog
    from test_planner_rules import pack

    full = stub_catalog()
    worst = len(system_prompt(full, "scenes").system)
    assert worst < PROMPT_SYSTEM_MAX - 300
    everything = pack()
    for keep, lab in product(product((True, False), repeat=3), (True, False)):
        kinds = {k for k, kept in zip(("dataset", "figure", "equation"), keep, strict=True) if kept}
        evidence = everything.model_copy(
            update={"items": [i for i in everything.items if i.kind in kinds | {"claim"}]}
        )
        offered = offered_catalog(full, evidence, lab=lab)
        for part in (None, "key_topics", "scenes", "lab", "page"):
            assert len(system_prompt(offered, part).system) <= len(system_prompt(full, part).system)

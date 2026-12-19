"""Page-bound quote verification and shared evidence/brief contracts."""

import re
import unicodedata
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from menumotion_api.intake_figures import extracted_figures
from menumotion_api.llm.types import ClosedModel
from menumotion_specs.canonical import content_hash, seal
from menumotion_specs.models import (
    ArtifactRef,
    ClaimEvidence,
    DatasetAnchor,
    DatasetEvidence,
    EquationEvidence,
    EvidencePack,
    FigureEvidence,
    Finding,
    Issue,
    PageAnchor,
    ResearchBrief,
    RowFilter,
)

VERSION = "evidence-local-v1"
# How the brief is chosen. Packs built by older rules are rebuilt, not reused (2026-11-16:
# the brief now comes from the AI's sentence labels instead of fixed phrases).
BRIEF_RULES = "ai-labels-v1"


class Candidate(ClosedModel):
    kind: Literal["claim", "figure", "equation"] = "claim"
    source_id: UUID
    page: int = Field(ge=1, le=100, strict=True)
    quote: str = Field(min_length=8, max_length=2000)
    statement: str = Field(min_length=1, max_length=2000)
    evidence_label: Literal["recorded_data", "model_output", "illustration"] | None = None
    figure_hash: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")


class Proposal(ClosedModel):
    candidates: list[Candidate] = Field(default_factory=list, max_length=2048)
    problem: int | None = Field(default=None, ge=0, le=2047)
    method: int | None = Field(default=None, ge=0, le=2047)
    findings: list[int] = Field(default_factory=list, max_length=2048)
    limitations: list[int] = Field(default_factory=list, max_length=2048)
    # The AI's label for each candidate (same order), kept so a reader can see its choices.
    roles: list[str] = Field(default_factory=list, max_length=2048)
    extraction_warnings: list[Issue] = Field(default_factory=list, max_length=256)


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


COLUMN_GAP = re.compile(r"\S {4,}\S")


def side_by_side_columns(text: str) -> bool:
    """True when a page prints columns side by side on enough of its lines. Pages with a
    figure beside one column are mixed, so a modest share of gap lines is enough;
    justified single-column text has no wide gaps inside lines."""
    lines = [line for line in text.splitlines() if len(line.strip()) >= 20]
    gaps = sum(1 for line in lines if COLUMN_GAP.search(line.strip()))
    return gaps >= 3 and gaps / max(1, len(lines)) >= 0.15


def page_segments(report: dict[str, Any], page: int) -> list[str]:
    chunks = [
        chunk for chunk in report.get("chunks", []) if chunk.get("anchor", {}).get("page") == page
    ]
    native = [chunk for chunk in chunks if chunk["anchor"].get("layer") == "native_pdf_text"]
    layout = [chunk for chunk in chunks if chunk["anchor"].get("layer") != "native_pdf_text"]
    if not native or (layout and side_by_side_columns("".join(c["text"] for c in native))):
        # Docling items are independent: don't invent adjacency between columns.
        # `pdftotext -layout` prints a multi-column page's columns side by side on each
        # line, which would merge unrelated sentences; Docling keeps reading order.
        return [chunk["text"] for chunk in layout or chunks]
    segments: list[str] = []
    end = None
    for chunk in sorted(native, key=lambda chunk: chunk["anchor"]["offset"]):
        offset = chunk["anchor"]["offset"]
        if end == offset:
            segments[-1] += chunk["text"]
        else:
            segments.append(chunk["text"])
        end = offset + len(chunk["text"])
    # Linked Docling captions are independently source-backed text. Retain them even
    # when the native page layer is preferred for the surrounding prose.
    return segments + [
        chunk["text"] for chunk in layout if chunk["anchor"].get("layer") == "figure_caption"
    ]


def quote_matches(source: dict[str, Any], page: int, quote: str) -> bool:
    report = source["report"]
    if (
        report.get("kind") != "pdf"
        or not report.get("extractable_text")
        or not 1 <= page <= report.get("pages", 0)
    ):
        return False
    target = normalized(quote)
    return bool(target) and any(
        target in normalized(segment) for segment in page_segments(report, page)
    )


def context_for(sources: list[dict[str, Any]]) -> dict[str, Any]:
    documents: list[dict[str, Any]] = []
    remaining = 12000
    omitted: list[dict[str, Any]] = []
    omitted_count = 0
    for source in sorted(sources, key=lambda source: source["path"]):
        if source["role"] != "manuscript":
            continue
        page_count = min(source["report"].get("pages", 0), 100)
        if len(documents) >= 8:
            omitted_count += page_count
            if len(omitted) < 32:
                omitted.append({"source_id": source["source_id"], "page": None})
            continue
        pages: list[dict[str, Any]] = []
        for page in range(1, page_count + 1):
            text = next(
                (
                    normalized(part)
                    for part in page_segments(source["report"], page)
                    if normalized(part)
                ),
                "",
            )
            if not text:
                continue
            if (
                remaining < 32
                or sum(len(document["pages"]) for document in documents) + len(pages) >= 16
            ):
                omitted_count += 1
                if len(omitted) < 32:
                    omitted.append({"source_id": source["source_id"], "page": page})
                continue
            excerpt = text.encode()[: min(750, remaining)].decode("utf-8", errors="ignore")
            remaining -= len(excerpt.encode())
            pages.append({"page": page, "text": excerpt})
        documents.append(
            {"source_id": source["source_id"], "sha256": source["sha256"], "pages": pages}
        )
    return {
        "mode": "extractive_preview",
        "documents": documents,
        "omitted_pages": omitted,
        "omitted_page_count": omitted_count,
        "instruction": (
            "Extract source quotations only. Do not infer evidence labels or scientific meaning."
        ),
    }


def extractive_proposal(context: dict[str, Any]) -> Proposal:
    candidates = []
    for document in context["documents"]:
        for page in document["pages"]:
            quote = page["text"][:500].strip()
            if len(quote) >= 8:
                candidates.append(
                    Candidate(
                        source_id=UUID(document["source_id"]),
                        page=page["page"],
                        quote=quote,
                        statement=quote,
                    )
                )
    return Proposal(candidates=candidates)


def build(
    sources: list[dict[str, Any]],
    proposal: Proposal,
    *,
    synthetic: bool = True,
    mode: Literal["extractive_preview", "local_semantic_preview"] = "extractive_preview",
    intake_ready: bool = False,
) -> dict[str, Any]:
    by_id = {source["source_id"]: source for source in sources}
    items: list[Any] = []
    issues: list[Issue] = list(proposal.extraction_warnings)
    checks = []
    accepted: dict[int, Any] = {}
    bindings: dict[str, str] = {}

    def unresolved(code: str, message: str, field: str, evidence_id: str | None = None) -> None:
        issues.append(
            Issue(
                code=code,
                severity="error",
                message=message,
                field_path=field,
                evidence_ids=[evidence_id] if evidence_id else [],
            )
        )

    def add(item: Any, source_id: str) -> None:
        if item.id not in bindings:
            items.append(item)
            bindings[item.id] = source_id

    for index, candidate in enumerate(proposal.candidates):
        field = f"candidates/{index}"
        source = by_id.get(str(candidate.source_id))
        matched = bool(source and quote_matches(source, candidate.page, candidate.quote))
        checks.append(
            {
                "candidate": index,
                "source_id": str(candidate.source_id),
                "page": candidate.page,
                "matched": matched,
                "normalization": "NFC and whitespace only",
            }
        )
        if not matched or source is None:
            unresolved("unmatched_quote", "Quote did not match this source and page.", field)
            continue
        quote = normalized(candidate.quote)
        statement = normalized(candidate.statement)
        if candidate.kind != "equation" and statement != quote:
            unresolved(
                "interpretation_unreviewed",
                "Paraphrased interpretation requires scientific review.",
                field,
            )
            continue
        if candidate.kind == "equation" and statement not in quote:
            unresolved(
                "equation_unmatched",
                "Equation expression is not verbatim in the cited quote.",
                field,
            )
            continue
        anchor = PageAnchor(artifact_hash=source["sha256"], page=candidate.page, quote=quote)
        label = candidate.evidence_label
        if candidate.kind != "equation" and (
            label is None or (synthetic and label == "recorded_data")
        ):
            unresolved(
                "evidence_label_unresolved",
                (
                    "A supported evidence label is required; "
                    "synthetic inputs cannot be recorded measurements."
                ),
                field,
            )
            continue
        identity = (
            "ev-"
            + content_hash(
                {
                    "version": VERSION,
                    "source_id": source["source_id"],
                    "kind": candidate.kind,
                    "anchor": anchor.model_dump(mode="json"),
                    "statement": statement,
                    "label": label,
                    "figure_hash": candidate.figure_hash,
                }
            )[7:31]
        )
        if candidate.kind == "claim":
            assert label is not None
            item: Any = ClaimEvidence(
                id=identity,
                statement=statement,
                evidence_label=label,
                source=anchor,
                quote_verified=True,
            )
        elif candidate.kind == "equation":
            item = EquationEvidence(id=identity, expression=statement, source=anchor)
        else:
            assert label is not None
            image = next(
                (
                    item
                    for item in sources
                    if item["role"] == "figure" and item["sha256"] == candidate.figure_hash
                ),
                None,
            )
            if image is None or image.get("evidence_label") != label:
                unresolved(
                    "figure_provenance",
                    "Figure must belong to this intake with the same accepted label.",
                    field,
                )
                continue
            item = FigureEvidence(
                id=identity,
                caption=statement,
                evidence_label=label,
                source=anchor,
                artifact=ArtifactRef(
                    name="figure-" + image["sha256"][7:19], sha256=image["sha256"]
                ),
            )
        add(item, source["source_id"])
        accepted[index] = item
    # Preserve every accepted crop as image evidence, even if the model did not
    # select its caption. This adds image provenance, never inferred measurements.
    for figure in extracted_figures(sources):
        if any(
            isinstance(item, FigureEvidence)
            and item.artifact.sha256 == figure["sha256"]
            and item.source.artifact_hash == figure["source_sha256"]
            for item in items
        ):
            continue
        add(
            FigureEvidence(
                id=figure["id"],
                caption=figure["caption"],
                evidence_label="illustration",
                source=PageAnchor(
                    artifact_hash=figure["source_sha256"],
                    page=figure["page"],
                    quote=figure["caption"],
                ),
                artifact=ArtifactRef(
                    name="figure-" + figure["sha256"][7:19], sha256=figure["sha256"]
                ),
            ),
            figure["source_id"],
        )
    for source in sorted(sources, key=lambda source: source["path"]):
        if source["role"] != "dataset":
            continue
        columns = source.get("columns", {})
        parsed = source["report"].get("columns", {})
        if (
            not columns
            or set(columns) != set(parsed)
            or any(
                stats.get("type") == "DOUBLE" and not stats.get("unit")
                for stats in columns.values()
            )
        ):
            unresolved(
                "dataset_units",
                "Dataset columns need resolved units from the frozen intake.",
                f"sources/{source['source_id']}",
            )
            continue
        # A file may hold several kinds of rows (e.g. measured and interpolated), split
        # by one text column; each kind becomes its own labelled dataset.
        splits = source.get("splits") or [
            {"label": source.get("evidence_label"), "column": None, "values": None}
        ]
        if any(
            split["label"] not in {"recorded_data", "model_output"}
            or (synthetic and split["label"] == "recorded_data")
            for split in splits
        ):
            unresolved(
                "dataset_label",
                "Dataset evidence type is unresolved.",
                f"sources/{source['source_id']}",
            )
            continue
        for split in splits:
            label = split["label"]
            kept = [name for name in columns if name != split["column"]]
            units = {
                name: columns[name]["unit"] if columns[name].get("type") == "DOUBLE" else "1"
                for name in kept
            }
            row_filter = (
                RowFilter(column=split["column"], values=list(split["values"]))
                if split["column"]
                else None
            )
            document: dict[str, Any] = {
                "source_id": source["source_id"],
                "hash": source["sha256"],
                "columns": kept,
                "units": units,
                "label": label,
            }
            if row_filter is not None:
                document["row_filter"] = row_filter.model_dump(mode="json")
            identity = "ev-" + content_hash(document)[7:31]
            kind = (
                f" (rows where {split['column']} is {', '.join(split['values'])})"
                if row_filter is not None
                else ""
            )
            add(
                DatasetEvidence(
                    id=identity,
                    description=(
                        f"Accepted dataset {source['path']}{kind}; "
                        f"{source['report']['row_count']} rows in the file."
                    ),
                    evidence_label=label,
                    source=DatasetAnchor(
                        dataset_hash=source["sha256"], columns=kept, row_filter=row_filter
                    ),
                    units=units,
                ),
                source["source_id"],
            )

    if not synthetic:
        # Verified paper tables: every number was matched against the page text.
        from menumotion_api.evidence.table_datasets import table_datasets

        for table in table_datasets(sources):
            add(table.dataset, table.source_id)

    semantic = mode == "local_semantic_preview"

    def missing(name: str, message: str) -> None:
        # The AI reads a real paper; a part it could not find is shown to the author as a
        # warning instead of stopping the storyboard (owner, 2026-11-16).
        if semantic:
            issues.append(
                Issue(
                    code="brief_missing",
                    severity="warning",
                    message=message,
                    field_path=f"brief/{name}",
                )
            )
        else:
            unresolved("brief_unresolved", message, f"brief/{name}")

    def text_at(index: int | None, name: str) -> str:
        item = accepted.get(index) if index is not None else None
        if not isinstance(item, ClaimEvidence):
            if semantic:
                missing(name, f"No {name} statement was found in the paper.")
            else:
                missing(name, f"A verified {name} quotation is required.")
            return f"Unresolved: a source-backed {name} statement is required."
        return item.statement

    problem, method = text_at(proposal.problem, "problem"), text_at(proposal.method, "method")
    findings = []
    for index in proposal.findings:
        item = accepted.get(index)
        if isinstance(item, ClaimEvidence):
            findings.append(Finding(text=item.statement, evidence_ids=[item.id]))
        else:
            unresolved(
                "brief_reference", "Finding references unresolved evidence.", "brief/findings"
            )
    limitations = []
    for index in proposal.limitations:
        item = accepted.get(index)
        if isinstance(item, ClaimEvidence):
            limitations.append(item.statement)
        else:
            unresolved(
                "brief_reference", "Limitation references unresolved evidence.", "brief/limitations"
            )
    if semantic and not findings:
        unresolved("brief_unresolved", "No findings were found in the paper.", "brief/findings")
    if semantic and not limitations:
        missing("limitations", "No limitations were found in the paper.")
    planning_ready = (
        semantic
        and intake_ready
        and not any(issue.severity in {"error", "critical"} for issue in issues)
        and bool(findings)
    )
    if mode == "local_semantic_preview":
        issues.append(
            Issue(
                code="author_review_pending",
                severity="warning",
                message="Source-verified draft; author review is required before approval.",
                field_path="brief",
            )
        )
    else:
        unresolved(
            "scientific_review_pending",
            "Local extractive preview; semantic synthesis and scientific review are pending.",
            "brief",
        )
    pack = seal(EvidencePack(items=items, unresolved=issues))
    brief = seal(
        ResearchBrief(
            problem=problem,
            method=method,
            findings=findings,
            limitations=limitations,
            unresolved_questions=list(dict.fromkeys(issue.message for issue in issues)),
        )
    )
    return {
        "version": VERSION,
        "mode": mode,
        "planning_ready": planning_ready,
        "brief_rules": BRIEF_RULES,
        "labels": {
            accepted[index].id: proposal.roles[index]
            for index in sorted(accepted)
            if len(proposal.roles) == len(proposal.candidates)
        },
        "approved": False,
        "pack": pack.model_dump(mode="json"),
        "brief": brief.model_dump(mode="json"),
        "quote_checks": checks,
        "source_bindings": bindings,
    }


def media_plan(sources: list[dict[str, Any]], proposal: Proposal) -> list[dict[str, Any]]:
    # The proposal selects the page; verified worker preparation remains offline.
    plan: list[dict[str, Any]] = []
    by_id = {source["source_id"]: source for source in sources}
    for candidate in proposal.candidates:
        source = by_id.get(str(candidate.source_id))
        if (
            candidate.kind == "equation"
            and source
            and quote_matches(source, candidate.page, candidate.quote)
        ):
            entry = {"sha256": source["sha256"], "kind": "page", "page": candidate.page}
        elif (
            candidate.kind == "figure"
            and candidate.figure_hash
            and any(
                source["sha256"] == candidate.figure_hash and source["role"] == "figure"
                for source in sources
            )
        ):
            entry = {"sha256": candidate.figure_hash, "kind": "figure"}
        else:
            continue
        if entry not in plan and len(plan) < 4:
            plan.append(entry)
    return plan

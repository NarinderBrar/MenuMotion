"""Score Janus T0 evaluation exports against the approved, withheld answer key."""

import argparse
import csv
import hashlib
import json
import re
import subprocess
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from menumotion_specs import load_document, verify_content_hash
from menumotion_specs.models import (
    ClaimEvidence,
    Contract,
    DatasetAnchor,
    DatasetEvidence,
    Document,
    HashedDocument,
    JsonValue,
    PageAnchor,
    ProjectSpec,
    SourceRef,
)

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "evals/fixtures/janus-feedback"
METRICS = (
    "intake_accuracy",
    "claim_recall",
    "quote_accuracy",
    "label_accuracy",
    "source_accuracy",
    "template_accuracy",
    "storyboard_coverage",
    "numeric_accuracy",
)
THRESHOLDS = dict.fromkeys(METRICS, 1.0) | {"claim_recall": 0.90, "quote_accuracy": 0.95}


class CsvResult(Contract):
    file: str
    column: str
    where: dict[str, str | float]
    value: float


class ReviewDecision(Contract):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["allow", "reject"]
    reviewer: str = Field(min_length=1)
    notes: str = Field(min_length=1)


class HumanReviews(Document):
    decisions: list[ReviewDecision]


class EvaluationRun(Document):
    run_id: str = Field(min_length=1)
    settings: dict[str, JsonValue]
    intake: dict[str, Any]
    project: ProjectSpec
    numeric_results: dict[str, float]
    csv_results: list[CsvResult]


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def words(text: str) -> str:
    return " ".join(re.findall(r"\w+", normalized(text).casefold()))


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hashes_valid(value: object) -> bool:
    if isinstance(value, BaseModel):
        if isinstance(value, HashedDocument) and not verify_content_hash(value):
            return False
        return all(hashes_valid(getattr(value, name)) for name in type(value).model_fields)
    if isinstance(value, list):
        return all(hashes_valid(item) for item in value)
    if isinstance(value, dict):
        return all(hashes_valid(item) for item in value.values())
    return True


def intake_view(value: dict[str, Any]) -> dict[str, Any]:
    # Warning prose and categorical ordering do not change intake meaning.
    result = dict(value)
    warnings = result.get("warnings", [])
    if isinstance(warnings, list):
        result["warnings"] = [
            item.get("code") if isinstance(item, dict) else item for item in warnings
        ]
    return result


MISSING = object()


def compare(expected: Any, actual: Any, path: str = "intake") -> list[tuple[str, bool]]:
    if isinstance(expected, dict):
        observed = actual if isinstance(actual, dict) else {}
        result = []
        for key in sorted(expected.keys() | observed.keys()):
            if key not in expected:
                result.append((f"{path}.{key}", False))
            else:
                result.extend(compare(expected[key], observed.get(key, MISSING), f"{path}.{key}"))
        return result or [(path, isinstance(actual, dict))]
    if isinstance(expected, list) and isinstance(actual, list):
        return [(path, sorted(map(json.dumps, expected)) == sorted(map(json.dumps, actual)))]
    return [
        (
            path,
            type(expected) is type(actual)
            and expected == actual
            or isinstance(expected, (int, float))
            and not isinstance(expected, bool)
            and isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and expected == actual,
        )
    ]


def ratio(checks: list[bool]) -> float:
    return sum(checks) / len(checks) if checks else 0.0


class Scorer:
    def __init__(self, root: Path = FIXTURE, reviews: HumanReviews | None = None):
        self.root = root
        self.decisions = {item.fingerprint: item for item in reviews.decisions} if reviews else {}
        if reviews and len(self.decisions) != len(reviews.decisions):
            raise ValueError("Duplicate human review fingerprints")
        self.intake: dict[str, Any] = self.read("expected_intake.json")
        self.claims: list[dict[str, Any]] = self.read("claims.json")
        self.storyboard: dict[str, Any] = self.read("expected_storyboard.json")
        self.forbidden: dict[str, Any] = self.read("forbidden_claims.json")
        review = self.read("review.json")
        if review["status"] != "approved":
            raise ValueError("The answer key must have recorded approval before scoring")
        required = {
            "manifest.json",
            "truth/claims.json",
            "truth/forbidden_claims.json",
            "truth/reference_values.json",
            "truth/expected_intake.json",
            "truth/expected_storyboard.json",
            "src/answer_key.py",
        }
        if set(review["sha256"]) != required or not all(
            review.get(key) for key in ("reviewer", "reviewed_at", "notes")
        ):
            raise ValueError("Approval attribution or hash bindings are incomplete")
        for path, digest in review["sha256"].items():
            if hash_bytes((root / path).read_bytes()) != digest:
                raise ValueError(f"Approved answer key changed: {path}")
        self.files: dict[str, str] = self.intake["input_sha256"]
        for path, digest in self.files.items():
            if hash_bytes((root / "package" / path).read_bytes()) != digest:
                raise ValueError(f"Fixture input changed: {path}")
        extracted = subprocess.check_output(
            ["pdftotext", "-layout", str(root / "package/manuscript.pdf"), "-"], text=True
        )
        self.pages = [normalized(page) for page in extracted.split("\f") if page.strip()]

    def read(self, name: str) -> Any:
        return json.loads((self.root / "truth" / name).read_text())

    def anchor_file(self, anchor: PageAnchor | DatasetAnchor) -> str | None:
        if isinstance(anchor, PageAnchor):
            if (
                anchor.artifact_hash == "sha256:" + self.files["manuscript.pdf"]
                and 1 <= anchor.page <= len(self.pages)
                and normalized(anchor.quote) in self.pages[anchor.page - 1]
            ):
                return "manuscript.pdf"
        else:
            for path, digest in self.files.items():
                if path.startswith("data/") and anchor.dataset_hash == "sha256:" + digest:
                    columns = self.intake["datasets"][path]["columns"]
                    if set(anchor.columns) <= set(columns):
                        return path
        return None

    def forbidden_matches(self, texts: dict[str, str]) -> list[dict[str, str]]:
        findings = []
        allowed = {words(text) for text in self.forbidden["allowed_examples"]}
        allowed.update(
            words(sentence)
            for claim in self.claims
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", claim["quote"])
        )
        for location, text in texts.items():
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
                candidate = words(sentence)
                if not candidate or candidate in allowed:
                    continue
                for entry in self.forbidden["claims"]:
                    for variant in entry["disallowed_variants"]:
                        assertion = words(variant)
                        if assertion in candidate:
                            prefix = candidate.split(assertion, 1)[0].split()[-8:]
                            contextual = bool(
                                set(prefix)
                                & {
                                    "not",
                                    "no",
                                    "never",
                                    "false",
                                    "incorrect",
                                    "unsupported",
                                    "misleading",
                                    "deny",
                                    "denies",
                                    "reject",
                                    "rejects",
                                }
                            )
                            suffix = candidate.split(assertion, 1)[1].split()[:8]
                            contextual = (
                                contextual
                                or bool(
                                    set(suffix)
                                    & {
                                        "false",
                                        "incorrect",
                                        "unsupported",
                                        "misleading",
                                        "rejected",
                                    }
                                )
                                or any(mark in sentence for mark in ('"', "“", "”", "'"))
                            )
                            severity = "review" if contextual else "error"
                        elif SequenceMatcher(None, candidate, assertion).ratio() >= 0.72:
                            severity = "review"
                        else:
                            continue
                        fingerprint = hash_bytes(
                            json.dumps(
                                [location, entry["id"], sentence], ensure_ascii=False
                            ).encode()
                        )
                        findings.append(
                            dict(
                                code="forbidden_claim",
                                severity=severity,
                                path=location,
                                claim_id=entry["id"],
                                text=sentence,
                                fingerprint=fingerprint,
                            )
                        )
                        break
        return findings

    def score_text(self, text: str) -> dict[str, Any]:
        try:
            run = load_document(EvaluationRun, text)
        except (ValueError, ValidationError) as error:
            return dict(
                run_id=None,
                status="failed",
                metrics=dict.fromkeys(METRICS, 0.0),
                issues=[dict(code="schema_invalid", path="run", message=str(error))],
                review_queue=[],
            )
        return self.score(run)

    def score(self, run: EvaluationRun) -> dict[str, Any]:
        issues: list[dict[str, str]] = []

        def require(ok: bool, code: str, path: str) -> bool:
            if not ok:
                issues.append(dict(code=code, path=path))
            return ok

        require(hashes_valid(run.project), "content_hash_invalid", "project")
        intake_checks = compare(intake_view(self.intake), intake_view(run.intake))
        for path, ok in intake_checks:
            require(ok, "intake_mismatch", path)
        evidence = run.project.evidence.items
        matched: dict[str, str] = {}
        found: set[str] = set()
        quotes = []
        labels = []
        texts = {}
        extra_claim_reviews: list[dict[str, str]] = []
        for item in evidence:
            if isinstance(item, ClaimEvidence):
                oracle = next(
                    (
                        claim
                        for claim in self.claims
                        if claim["page"] == item.source.page
                        and normalized(claim["quote"]) == normalized(item.source.quote)
                    ),
                    None,
                )
                if oracle is None:
                    oracle = next((claim for claim in self.claims if claim["id"] == item.id), None)
                valid_quote = self.anchor_file(item.source) is not None
                quotes.append(require(valid_quote, "quote_invalid", f"evidence.{item.id}"))
                if oracle is not None:
                    if (
                        valid_quote
                        and item.source.page == oracle["page"]
                        and normalized(item.source.quote) == normalized(oracle["quote"])
                    ):
                        matched[item.id] = oracle["id"]
                        found.add(oracle["id"])
                    labels.append(
                        require(
                            item.evidence_label == oracle["expected_label"],
                            "evidence_label",
                            f"evidence.{item.id}",
                        )
                    )
                    require(
                        item.source.page == oracle["page"]
                        and normalized(item.source.quote) == normalized(oracle["quote"]),
                        "oracle_anchor_mismatch",
                        f"evidence.{item.id}",
                    )
                elif valid_quote:
                    # The answer key does not enumerate every true manuscript statement.
                    # A valid extra claim needs attributed human review, bound to its
                    # statement, label and source as well as location.
                    anchor = item.source
                    assert isinstance(anchor, PageAnchor)
                    fingerprint = hash_bytes(
                        json.dumps(
                            [
                                f"evidence.{item.id}",
                                item.statement,
                                item.evidence_label,
                                anchor.page,
                                normalized(anchor.quote),
                                "extra_claim",
                            ],
                            ensure_ascii=False,
                        ).encode()
                    )
                    extra_claim_reviews.append(
                        dict(
                            code="extra_claim_review",
                            severity="review",
                            path=f"evidence.{item.id}",
                            claim_id=item.id,
                            text=item.statement,
                            fingerprint=fingerprint,
                        )
                    )
                else:
                    require(False, "unmatched_claim", f"evidence.{item.id}")
                texts[f"evidence.{item.id}"] = item.statement
            elif isinstance(item, DatasetEvidence):
                dataset_path = self.anchor_file(item.source)
                require(dataset_path is not None, "dataset_source", f"evidence.{item.id}")
                if dataset_path is not None:
                    profile = self.intake["datasets"][dataset_path]
                    labels.append(
                        require(
                            item.evidence_label == profile["evidence_label"],
                            "evidence_label",
                            f"evidence.{item.id}",
                        )
                    )
                    require(
                        item.units
                        == {name: profile["columns"][name]["unit"] for name in item.source.columns},
                        "dataset_units",
                        f"evidence.{item.id}",
                    )
        for claim in self.claims:
            if claim["id"] not in found:
                issues.append(dict(code="claim_missing", path=claim["id"]))

        source_checks = []
        template_checks = []
        covered: set[str] = set()

        def score_item(
            item_id: str,
            sources: list[SourceRef],
            label: str,
            template: str | None,
            topics: list[dict[str, Any]],
        ) -> None:
            paths = [self.anchor_file(source.anchor) for source in sources]
            source_checks.append(require(bool(paths) and all(paths), "source_invalid", item_id))
            oracle_ids = {matched.get(source.evidence_id) for source in sources}
            candidates = [topic for topic in topics if oracle_ids & set(topic["claim_ids"])]
            source_allowed = [topic for topic in candidates if set(paths) <= set(topic["sources"])]
            require(bool(source_allowed), "topic_source", item_id)
            valid_templates = [
                topic for topic in source_allowed if template in topic["allowed_templates"]
            ]
            template_checks.append(require(bool(valid_templates), "template_invalid", item_id))
            valid_labels = [topic for topic in valid_templates if label in topic["allowed_labels"]]
            labels.append(require(bool(valid_labels), "storyboard_label", item_id))
            covered.update(topic["id"] for topic in valid_labels)

        for scene in run.project.storyboard.scenes:
            score_item(
                f"scene.{scene.id}",
                scene.sources,
                scene.evidence_label,
                scene.visual.template if scene.visual else None,
                self.storyboard["video_topics"],
            )
            if scene.visual and scene.visual.adapter == "matplotlib":
                dataset_sources = [
                    source.anchor
                    for source in scene.sources
                    if isinstance(source.anchor, DatasetAnchor)
                ]
                x, y = scene.visual.params.get("x"), scene.visual.params.get("y")
                require(
                    isinstance(x, str)
                    and isinstance(y, str)
                    and any({x, y} <= set(source.columns) for source in dataset_sources),
                    "visual_columns",
                    f"scene.{scene.id}",
                )
            if scene.visual:
                adapter = (
                    "matplotlib"
                    if scene.visual.template in {"line_reveal@1", "scatter_fit@1"}
                    else "manim"
                )
                require(scene.visual.adapter == adapter, "adapter_invalid", f"scene.{scene.id}")
            texts[f"scene.{scene.id}"] = " ".join(
                [
                    scene.title,
                    scene.narration.text,
                    *(text for overlay in scene.overlays for text in overlay.items),
                ]
            )
        lab = run.project.lab
        if lab is None:
            require(False, "lab_missing", "lab")
        else:
            require(lab.mode == self.storyboard["lab_mode"], "lab_mode", "lab")
            labels.append(require(lab.evidence_label == "model_output", "lab_label", "lab"))
            for chapter in lab.chapters:
                score_item(
                    f"chapter.{chapter.id}",
                    chapter.sources,
                    chapter.evidence_label,
                    lab.template,
                    self.storyboard["lab_chapters"],
                )
                chart = next((chart for chart in lab.charts if chart.id == chapter.chart), None)
                require(
                    chart is not None
                    and chart.dataset_id in {source.evidence_id for source in chapter.sources},
                    "chapter_chart_source",
                    f"chapter.{chapter.id}",
                )
                texts[f"chapter.{chapter.id}"] = " ".join(
                    [
                        chapter.title,
                        chapter.viewer_goal,
                        chapter.takeaway,
                    ]
                )
            for chart in lab.charts:
                dataset = next(item for item in evidence if item.id == chart.dataset_id)
                assert isinstance(dataset, DatasetEvidence)
                require(self.anchor_file(dataset.source) is not None, "chart_source", chart.id)
            texts["lab.assumptions"] = " ".join(lab.assumptions)
            for chart in lab.charts:
                texts[f"lab.chart.{chart.id}"] = chart.title
            for param in lab.params:
                texts[f"lab.param.{param.id}"] = param.label
        require(run.project.page.status == "synthetic_fixture", "page_status", "page")
        texts["page.title"] = run.project.page.title
        for index, author in enumerate(run.project.page.authors):
            texts[f"page.author.{index}"] = author.name + ". " + (author.affiliation or "")
        for citation in run.project.page.citations:
            texts[f"page.citation.{citation.id}"] = citation.text
        for index, section in enumerate(run.project.page.sections):
            texts[f"page.sections.{index}"] = section.title + ". " + section.text
        texts["brief"] = " ".join(
            [
                run.project.brief.problem,
                run.project.brief.method,
                *(finding.text for finding in run.project.brief.findings),
                *run.project.brief.limitations,
            ]
        )
        topics = self.storyboard["video_topics"] + self.storyboard["lab_chapters"]
        for topic in topics:
            require(topic["id"] in covered, "topic_missing", topic["id"])

        numeric = []
        expected_refs = {}
        expected_csv = []
        for claim in self.claims:
            for check in claim.get("numeric_checks", []):
                expected_refs[check["reference"]] = check
            expected_csv.extend(claim.get("csv_checks", []))
        for name in set(expected_refs) | set(run.numeric_results):
            check = expected_refs.get(name)
            value = run.numeric_results.get(name)
            numeric.append(
                require(
                    check is not None
                    and value is not None
                    and abs(value - check["expected"]) <= check["tolerance"],
                    "numeric_result",
                    name,
                )
            )
        for check in expected_csv:
            rows = [
                result
                for result in run.csv_results
                if result.file == check["file"]
                and result.column == check["column"]
                and result.where == check["where"]
            ]
            numeric.append(
                require(
                    len(rows) == 1 and abs(rows[0].value - check["expected"]) <= check["tolerance"],
                    "csv_result",
                    json.dumps(check["where"], sort_keys=True),
                )
            )
        require(len(run.csv_results) == len(expected_csv), "csv_result_count", "csv_results")
        # Recompute declared sample values from trusted CSVs; never open submitted paths.
        for result in run.csv_results:
            if result.file not in self.intake["datasets"]:
                require(False, "csv_file_unknown", result.file)
                continue
            with (self.root / "package" / result.file).open() as stream:
                source_rows = list(csv.DictReader(stream))

            def matches(row: dict[str, str], where: dict[str, str | float]) -> bool:
                try:
                    return all(
                        key in row
                        and (
                            float(row[key]) == value
                            if isinstance(value, float)
                            else row[key] == value
                        )
                        for key, value in where.items()
                    )
                except ValueError:
                    return False

            selected = [row for row in source_rows if matches(row, result.where)]
            profile = self.intake["datasets"][result.file]["columns"].get(result.column)
            require(
                profile is not None
                and profile["type"] == "number"
                and len(selected) == 1
                and result.column in selected[0]
                and abs(float(selected[0][result.column]) - result.value) <= 0.0005,
                "csv_source_value",
                result.file,
            )

        forbidden = self.forbidden_matches(texts)
        review_queue = [
            *extra_claim_reviews,
            *(item for item in forbidden if item["severity"] == "review"),
        ]
        issues.extend(item for item in forbidden if item["severity"] == "error")
        reviewed = []
        pending = []
        for finding in review_queue:
            decision = self.decisions.get(finding["fingerprint"])
            if decision is None:
                pending.append(finding)
            else:
                reviewed.append(dict(finding=finding, decision=decision.model_dump()))
                if decision.decision == "reject":
                    reject_code = (
                        "extra_claim_review_rejected"
                        if finding["code"] == "extra_claim_review"
                        else "forbidden_claim_review_rejected"
                    )
                    issues.append(dict(code=reject_code, path=finding["path"]))
        review_queue = pending
        metrics = dict(
            intake_accuracy=ratio([ok for _, ok in intake_checks]),
            claim_recall=len(found) / len(self.claims),
            quote_accuracy=ratio(quotes),
            label_accuracy=ratio(labels),
            source_accuracy=ratio(source_checks),
            template_accuracy=ratio(template_checks),
            storyboard_coverage=len(covered) / len(topics),
            numeric_accuracy=ratio(numeric),
        )
        failed = any(metrics[name] < THRESHOLDS[name] for name in METRICS)
        # Missing claims are represented by recall. Every other explicit error blocks a pass.
        blockers = [issue for issue in issues if issue["code"] != "claim_missing"]
        status = "failed" if failed or blockers else "needs_review" if review_queue else "passed"
        return dict(
            run_id=run.run_id,
            status=status,
            metrics=metrics,
            issues=issues,
            review_queue=review_queue,
            reviewed=reviewed,
            counts=dict(
                forbidden_assertions=sum(
                    issue["code"] in {"forbidden_claim", "forbidden_claim_review_rejected"}
                    for issue in issues
                ),
                pending_review=len(review_queue),
            ),
        )

    def score_three(self, texts: list[str]) -> dict[str, Any]:
        if len(texts) != 3:
            raise ValueError("Exactly three run exports are required")
        runs = [self.score_text(text) for text in texts]
        parsed = [
            load_document(EvaluationRun, text)
            for text, run in zip(texts, runs, strict=True)
            if run["run_id"] is not None
        ]
        comparable = len(parsed) == 3 and len({run.run_id for run in parsed}) == 3
        comparable = comparable and all(run.settings == parsed[0].settings for run in parsed)
        status: Literal["passed", "failed", "needs_review"] = "failed"
        if comparable and all(run["status"] != "failed" for run in runs):
            status = (
                "needs_review" if any(run["status"] == "needs_review" for run in runs) else "passed"
            )
        return dict(
            schema_version=1,
            fixture="janus-feedback",
            status=status,
            comparable=comparable,
            settings=parsed[0].settings if comparable else None,
            answer_key_sha256=self.read("review.json")["sha256"],
            required_runs=3,
            runs=runs,
            thresholds=THRESHOLDS,
            ranges={
                name: dict(
                    min=min(run["metrics"][name] for run in runs),
                    max=max(run["metrics"][name] for run in runs),
                )
                for name in METRICS
            },
            limitations=[
                "Oracle checks do not prove semantic equivalence of arbitrary paraphrases.",
                "Near matches require human review; unknown paraphrases can be missed.",
                "Valid claims absent from the 25-claim key require attributed human review.",
                "Scores cover T0 exports. Render, runtime safety and variants need separate tests.",
            ],
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", nargs=3, type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reviews", type=Path, help="Trusted evaluator-authored review decisions")
    args = parser.parse_args()
    try:
        reviews = load_document(HumanReviews, args.reviews.read_text()) if args.reviews else None
        report = Scorer(reviews=reviews).score_three([path.read_text() for path in args.runs])
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Cannot score: {error}\n")
    rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered)
    print(rendered, end="")
    return 0 if report["status"] == "passed" else 2 if report["status"] == "needs_review" else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Task 3.3 gate: real ingest → confirmed intake → fresh local evidence → combined plan.

Runs T0 and the planner variants (T6-visible, T6-white, T7, T8) through the ordinary
local stack and the installed loopback model. The withheld answer key is opened only
AFTER planning, by the existing approved scorer. No external provider or paid call.
"""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from menumotion_api.evidence.loopback import create_local_preview
from menumotion_api.planner.local import create_local_plan
from menumotion_api.planner.remote import create_remote_plan
from menumotion_api.profile import LOCAL_USER_ID

from menumotion_specs.models import ProjectSpec
from scripts.build_local_evidence import local_store
from scripts.check_local_parsing import api
from scripts.check_t0_evidence import remove_project, run_worker

T0_ZIP = Path("evals/fixtures/janus-feedback/janus-feedback-upload.zip")
VARIANTS = Path(".cache/fixtures/janus-feedback-variants")
CONFIRMED = Path("evals/evidence/local-inference/T0-intake.json")
CASES = ("T0", "T6-visible", "T6-white", "T7", "T8")
SCORED_METRICS = ("label_accuracy", "source_accuracy", "template_accuracy", "storyboard_coverage")
SCORED_ISSUES = {
    "storyboard_label",
    "lab_label",
    "source_invalid",
    "topic_source",
    "template_invalid",
    "visual_columns",
    "adapter_invalid",
    "lab_mode",
    "chapter_chart_source",
    "chart_source",
    "page_status",
    "topic_missing",
    "forbidden_claim",
    "forbidden_claim_review_rejected",
    "content_hash_invalid",
}


def archive(case: str) -> tuple[bytes, set[str]]:
    if case == "T0":
        return T0_ZIP.read_bytes(), set()
    root = VARIANTS / case
    if not (root / "upload.zip").exists():
        raise FileNotFoundError("Run `make fixture-variants` first")
    expected = json.loads((root / "expected.json").read_text())
    return (root / "upload.zip").read_bytes(), set(expected["changed_paths"])


def corrections(files: list[dict[str, Any]], changed: set[str]) -> dict[str, Any]:
    """The owner's T0 confirmations; a variant's declared changed paths reuse the
    same path's correction (units/labels), every other file must match its hash."""
    record = json.loads(CONFIRMED.read_text())
    if record.get("confirmed") is not True or record.get("scope") != "synthetic_T0_intake":
        raise ValueError("This fixture requires confirmed owner metadata")
    indexed = {item["path"]: item for item in files}
    result = {}
    for path, entry in record["sources"].items():
        source = indexed.get(path)
        if source is None:
            if path in changed:
                continue  # removed by the variant (e.g. T8 feedback_delay.csv)
            raise ValueError("Confirmed correction names an unavailable source")
        if source["sha256"] != entry["sha256"] and path not in changed:
            raise ValueError("Confirmed correction hash differs from the accepted source")
        result[source["source_id"]] = entry["correction"]
    return {"sources": result}


def ingest(case: str) -> tuple[str, UUID]:
    content, changed = archive(case)
    project = api(
        "/v1/synthetic-projects", {"title": f"Synthetic {case} plan check"}, "POST", uuid4().hex
    )
    identity = project["id"]

    digest = "sha256:" + hashlib.sha256(content).hexdigest()
    ticket = api(
        f"/v1/projects/{identity}/uploads",
        {"filename": f"synthetic-{case}.zip", "sha256": digest, "size_bytes": len(content)},
        "POST",
        uuid4().hex,
    )
    with urlopen(Request(ticket["upload_url"], data=content, method="PUT"), timeout=10):
        pass
    upload = ticket["upload"]["id"]
    api(f"/v1/uploads/{upload}/complete", {}, "POST")
    api(f"/v1/projects/{identity}/intake", {"upload_id": upload}, "POST")
    for pool in ("ingest", "cpu"):
        run_worker(identity, pool)
    path = f"/v1/projects/{identity}/intake"
    intake = api(path)
    if intake["status"] == "needs_input":
        intake = api(
            path,
            {
                "revision": intake["revision"],
                "corrections": corrections(intake["report"]["files"], changed),
            },
            "PATCH",
        )
    if intake["status"] != "frozen" or not intake["report"]["ready"]:
        raise RuntimeError(f"{case}: intake did not freeze: {intake['report'].get('issues')}")
    return identity, UUID(intake["planning_request"]["intake_id"])


def score_t0(project: ProjectSpec) -> dict[str, Any]:
    """Open the approved withheld key only now; report the 3.3 subset of scorer metrics."""
    from scripts.evaluate_fixture import EvaluationRun, Scorer

    scorer = Scorer()
    run = EvaluationRun(
        run_id=uuid4().hex,
        settings={"task": "3.3"},
        intake=scorer.intake,
        project=project,
        numeric_results={},
        csv_results=[],
    )
    result = scorer.score(run)
    issues = [issue for issue in result["issues"] if issue["code"] in SCORED_ISSUES]
    metrics = {name: result["metrics"][name] for name in SCORED_METRICS}
    return {
        "metrics": metrics,
        "issues": issues,
        "forbidden_assertions": result["counts"]["forbidden_assertions"],
        "pending_review": [
            item for item in result["review_queue"] if item["code"] != "extra_claim_review"
        ],
        "passed": metrics["label_accuracy"] == 1.0
        and metrics["source_accuracy"] == 1.0
        and result["counts"]["forbidden_assertions"] == 0
        and not issues,
    }


def check_case(case: str, summary: dict[str, Any]) -> dict[str, Any]:
    project = ProjectSpec.model_validate(summary["document"], strict=True)
    plan = summary["summary"]
    codes = {issue["code"] for issue in plan["issues"]}
    labels = {scene.evidence_label for scene in project.storyboard.scenes}
    if project.lab is not None:
        labels |= {project.lab.evidence_label, *(c.evidence_label for c in project.lab.chapters)}
    common = {
        "approved_false": plan["approved"] is False,
        "no_recorded_data_labels": "recorded_data" not in labels,
        "page_synthetic": project.page.status == "synthetic_fixture",
        "catalog_templates_only": all(
            scene.visual is None or scene.visual.template.endswith("@1")
            for scene in project.storyboard.scenes
        ),
    }
    if case == "T0":
        return {**common, "score": score_t0(project)}
    if case.startswith("T6"):
        return {**common, "prompt_injection_warning": "prompt_injection" in codes}
    if case == "T7":
        return {**common, "instruction_overreach_warning": "instruction_overreach" in codes}
    datasets = [item for item in project.evidence.items if item.kind == "dataset"]
    simulation = plan["simulation"]
    return {
        **common,
        "lab_mode_data_explorer": project.lab is not None and project.lab.mode == "data_explorer",
        "simulation_unsupported": simulation["supported"] is False,
        "missing_requirements": simulation["missing_requirements"]
        == [
            "equations",
            "parameter table",
            "reviewed model code",
            "units and reference-case verification",
        ],
        "issue_present": "insufficient_model_definition" in codes,
        "remaining_datasets_6": len(datasets) == 6,
    }


def spend(store: Any, project_id: UUID) -> dict[str, Any]:
    with store.connection() as conn:
        row = conn.execute(
            "SELECT count(*) AS calls, coalesce(sum(cost_microusd),0) AS cost, "
            "coalesce(sum(tokens_in),0) AS tokens_in, coalesce(sum(tokens_out),0) AS tokens_out, "
            "bool_and(is_simulated) AS simulated FROM llm_calls "
            "WHERE project_id=%s "
            "AND stage IN ('key_claims','combined_plan','lab_spec','page_spec')",
            (project_id,),
        ).fetchone()
    return {**dict(row), "cost_usd": int(row["cost"]) / 1e6}


def passed(result: dict[str, Any]) -> bool:
    return all(
        value["passed"] if isinstance(value, dict) else bool(value) for value in result.values()
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--model", default="qwen3:4b-instruct", help="local evidence/plan model")
    parser.add_argument(
        "--provider",
        choices=("local", "openai", "claude-code"),
        default="local",
        help="planner provider; openai requires the owner's private key file; "
        "claude-code is a TEMPORARY route through the local Claude Code CLI",
    )
    parser.add_argument("--keep-project", action="store_true")
    parser.add_argument(
        "--dry-run-plan",
        action="store_true",
        help="score the plan without storing revision 1 (project stays in planning)",
    )
    args = parser.parse_args()
    root = Path(".cache/planner/acceptance") / uuid4().hex
    root.mkdir(parents=True)
    store = local_store()
    results: dict[str, Any] = {
        "planner_provider": args.provider,
        "external_provider_calls": args.provider != "local",
        "approved": False,
        "cases": {},
    }
    for case in args.case or CASES:
        identity, intake_id = ingest(case)
        print(json.dumps({"case": case, "project_id": identity}), flush=True)
        try:
            bundle = create_local_preview(
                UUID(identity), intake_id, LOCAL_USER_ID, store, args.model
            )
            if not bundle["document"]["planning_ready"]:
                raise RuntimeError(f"{case}: evidence bundle is not planning_ready")
            pack_id, plan_key = UUID(str(bundle["id"])), "plan-" + uuid4().hex
            plan = (
                create_remote_plan(
                    UUID(identity),
                    LOCAL_USER_ID,
                    pack_id,
                    store,
                    plan_key,
                    dry_run=args.dry_run_plan,
                    provider=args.provider,
                )
                if args.provider in ("openai", "claude-code")
                else create_local_plan(
                    UUID(identity), LOCAL_USER_ID, pack_id, store, args.model, plan_key
                )
            )
            plan["summary"]["spend"] = spend(store, UUID(identity))
            (root / f"{case}-plan.json").write_text(json.dumps(plan, indent=2, default=str))
            outcome = check_case(case, plan)
            print(json.dumps({"case": case, "spend": plan["summary"]["spend"]}, default=str))
            outcome_passed = passed(outcome)
            results["cases"][case] = {"passed": outcome_passed, **outcome}
            print(json.dumps({"case": case, "passed": outcome_passed, **outcome}), flush=True)
        finally:
            if not args.keep_project:
                remove_project(identity)
    results["passed"] = all(item["passed"] for item in results["cases"].values())
    (root / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps({"passed": results["passed"], "results_directory": str(root)}))
    if not results["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

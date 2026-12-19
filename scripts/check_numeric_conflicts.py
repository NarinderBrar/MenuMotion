"""Task 3.7: ingest → confirmed intake → local evidence → deterministic numeric check.

Requires the local stack and GPU. Does not run a planner or an external provider.
"""

import argparse
import json
import re
from pathlib import Path
from uuid import UUID, uuid4

from menumotion_api.evidence.loopback import create_local_preview
from menumotion_api.planner.service import check_numeric
from menumotion_api.profile import LOCAL_USER_ID

from scripts.build_local_evidence import local_store
from scripts.check_plan_fixtures import ingest
from scripts.check_t0_evidence import remove_project


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("T0", "T5"), action="append")
    parser.add_argument("--model", default="qwen3:4b-instruct", help="local evidence model only")
    parser.add_argument("--keep-project", action="store_true")
    args = parser.parse_args()
    root = Path(".cache/numeric/acceptance") / uuid4().hex
    root.mkdir(parents=True)
    store = local_store()
    results = {}
    for case in args.case or ("T0", "T5"):
        identity, intake_id = ingest(case)
        print(json.dumps({"case": case, "project_id": identity}), flush=True)
        try:
            bundle = create_local_preview(
                UUID(identity), intake_id, LOCAL_USER_ID, store, args.model
            )
            issues = check_numeric(UUID(identity), LOCAL_USER_ID, UUID(str(bundle["id"])), store)
            passed = (
                not issues
                if case == "T0"
                else any(
                    issue.code == "numeric_conflict"
                    and issue.severity == "critical"
                    and re.search(r"v_max = 20(?:\.0+)? μm/s", issue.message)
                    and re.search(r"v_max = 14\.1\d* μm/s", issue.message)
                    for issue in issues
                )
            )
            results[case] = {
                "passed": bool(passed),
                "issues": [issue.model_dump(mode="json") for issue in issues],
            }
            print(json.dumps({"case": case, **results[case]}), flush=True)
        finally:
            if not args.keep_project:
                remove_project(identity)
    passed_all = all(result["passed"] for result in results.values())
    summary = {"passed": passed_all, "external_provider_calls": False, "cases": results}
    (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({"passed": passed_all, "results_directory": str(root)}))
    if not passed_all:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

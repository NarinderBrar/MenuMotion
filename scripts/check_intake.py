"""Audit actual synthetic fixture parser reports without consulting the answer key."""

import hashlib
import json
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from menumotion_api.intake_rules import Corrections, evaluate


def main() -> None:
    runtime = json.loads(Path("infra/parsing/runtime.json").read_text())["runtime_version"]
    evidence = Path(".cache/intake/fixtures")
    evidence.mkdir(parents=True, exist_ok=True)
    outcomes: dict[str, Any] = {}
    for case in ("T0", "T3", "T13"):
        previous = Path(".cache/parsing") / (case + ".json")
        report_path = previous if previous.exists() else evidence / (case + ".json")
        if not report_path.exists():
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.check_parsing",
                    "--cases",
                    case,
                    "--evidence-dir",
                    str(evidence),
                ],
                check=True,
            )
        parsed = json.loads(report_path.read_text())["report"]
        assert parsed["runtime_version"] == runtime, (
            "Regenerate parser evidence after runtime changes"
        )
        archive_path = (
            Path("evals/fixtures/janus-feedback/janus-feedback-upload.zip")
            if case == "T0"
            else Path(".cache/fixtures/janus-feedback-variants") / case / "upload.zip"
        )
        items = []
        with zipfile.ZipFile(archive_path) as archive:
            assert set(archive.namelist()) == {profile["path"] for profile in parsed["profiles"]}
            for profile in parsed["profiles"]:
                path = profile["path"]
                assert (
                    profile["sha256"] == "sha256:" + hashlib.sha256(archive.read(path)).hexdigest()
                )
                mime = {
                    ".pdf": "application/pdf",
                    ".csv": "text/csv",
                    ".md": "text/markdown",
                    ".png": "image/png",
                }[Path(path).suffix]
                items.append(
                    {**profile, "profile_id": "audit:" + profile["source_id"], "mime": mime}
                )
        report = evaluate(items, Corrections(), {})
        assert report["ready"] is (case == "T0")
        codes = Counter(issue["code"] for issue in report["issues"] if issue["blocking"])
        if case == "T3":
            assert any(
                issue["code"] == "missing_unit" and issue["field"].endswith("/units/speed")
                for issue in report["issues"]
            )
        if case == "T13":
            assert codes["missing_instructions"] == 1
        outcomes[case] = {
            "status": "planning" if report["ready"] else "needs_input",
            "blocking_issues": dict(codes),
            "report": report,
            "parser_evidence": str(report_path),
        }
        print(case, dict(codes), flush=True)
    (evidence / "summary.json").write_text(
        json.dumps(
            {
                "status": "passed",
                "runtime_version": runtime,
                "t0_automatic_acceptance": True,
                "cases": outcomes,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()

"""Verify T0/T2/T3/T4 and word timestamps with real offline parsers under gVisor."""

import argparse
import json
import shutil
import tempfile
import threading
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from menumotion_agent.ingest_runner import run_ingest

POLICY = {"upper_bounds": {"speed_um_per_s": 100}, "lower_bounds": {"speed_um_per_s": 0}}


def main() -> None:
    arguments = argparse.ArgumentParser()
    arguments.add_argument("--cases", nargs="+", default=["T0", "T2", "T3", "T4", "T10"])
    arguments.add_argument("--evidence-dir", type=Path, default=Path(".cache/parsing"))
    args = arguments.parse_args()
    version = json.loads(Path("infra/parsing/runtime.json").read_text())["runtime_version"]
    evidence = args.evidence_dir
    evidence.mkdir(parents=True, exist_ok=True)
    summaries = {}
    for case in args.cases:
        archive = (
            Path("evals/fixtures/janus-feedback/janus-feedback-upload.zip")
            if case == "T0"
            else Path(".cache/fixtures/janus-feedback-variants") / case / "upload.zip"
        )
        with tempfile.TemporaryDirectory(prefix="menumotion-parse-check-") as directory:
            root = Path(directory)
            raw = root / "raw"
            raw.mkdir()
            shutil.copyfile(archive, raw / "payload")
            (raw / "request.json").write_text(json.dumps({"filename": "upload.zip"}))
            ingested = root / "ingested"
            ingested.mkdir()
            accepted = run_ingest(raw, ingested, lambda: None, threading.Event())
            assert accepted["status"] == "accepted", (case, accepted)
            source = ingested / "files"
            items = [
                {
                    **item,
                    "source_id": str(uuid5(NAMESPACE_URL, item["path"] + item["sha256"])),
                    "cached_report": None,
                }
                for item in accepted["files"]
            ]
            (source / "request.json").write_text(
                json.dumps({"sources": items, "policy": POLICY, "runtime_version": version})
            )
            output = root / "parsed"
            output.mkdir()
            result = run_ingest(
                source,
                output,
                lambda: None,
                threading.Event(),
                image="menumotion-parser:local",
                memory="4g",
                timeout_seconds=250,
            )
            assert result["status"] == "accepted", (case, result)
            report = json.loads((output / "files" / result["files"][0]["sha256"][7:]).read_text())
            by_path = {profile["path"]: profile["report"] for profile in report["profiles"]}
            if case == "T2":
                pdf = by_path["manuscript.pdf"]
                observed = {
                    "outcome": "needs_input",
                    "issue": pdf["issues"][0]["code"],
                    "extractable_text": pdf["extractable_text"],
                    "pages": pdf["pages"],
                }
            elif case == "T3":
                item = next(
                    issue
                    for issue in by_path["data/speed_vs_fuel.csv"]["issues"]
                    if issue["code"] == "missing_unit" and issue["column"] == "speed"
                )
                observed = {
                    "outcome": "needs_input",
                    "issue": item["code"],
                    "column": item["column"],
                    "dataset": "data/speed_vs_fuel.csv",
                    "confirmation_blocked": item["confirmation_blocked"],
                }
            elif case == "T4":
                item = next(
                    issue
                    for issue in by_path["data/speed_vs_fuel.csv"]["issues"]
                    if issue["code"] == "dirty_csv" and issue["column"] == "speed_um_per_s"
                )
                observed = {
                    "outcome": "profile_warnings",
                    "issue": item["code"],
                    "dataset": "data/speed_vs_fuel.csv",
                    **{
                        key: item[key]
                        for key in [
                            "column",
                            "null_data_rows",
                            "negative_data_rows",
                            "outlier_data_rows",
                            "outlier_threshold",
                            "row_numbering",
                        ]
                    },
                }
            else:
                observed = {"outcome": "parsed", "profiles": len(report["profiles"])}
                assert by_path["manuscript.pdf"]["extractable_text"]
                assert by_path["data/speed_vs_fuel.csv"]["row_count"] == 180
                assert (
                    by_path["data/speed_vs_fuel.csv"]["columns"]["speed_um_per_s"]["unit"] == "µm/s"
                )
                if case == "T10":
                    audio = by_path["voiceover.wav"]
                    words = [word for chunk in audio["chunks"] for word in chunk["words"]]
                    assert words and all(
                        0 <= word["start"] <= word["end"] <= audio["duration"] + 1 for word in words
                    )
                    observed["timestamped_words"] = len(words)
            if case in {"T2", "T3", "T4"}:
                expected = json.loads(
                    (Path("evals/variants/janus-feedback") / (case + ".json")).read_text()
                )["expected"]
                assert observed == expected, (case, observed, expected)
            (evidence / (case + ".json")).write_text(
                json.dumps(
                    {
                        "observed": observed,
                        "report": report,
                        "isolation": json.loads((output / "isolation.json").read_text()),
                    },
                    indent=2,
                )
                + "\n"
            )
            summaries[case] = observed
            print(case, observed, flush=True)
    (evidence / "summary.json").write_text(
        json.dumps({"status": "passed", "cases": summaries, "runtime_version": version}, indent=2)
        + "\n"
    )


if __name__ == "__main__":
    main()

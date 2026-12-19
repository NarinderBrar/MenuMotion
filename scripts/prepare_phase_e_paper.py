"""Parse a local benchmark paper offline for the controlled Phase E lifecycle check."""

import argparse
import json
import tempfile
import threading
from pathlib import Path
from uuid import uuid4

from menumotion_agent.adapters.reference import digest
from menumotion_agent.ingest_runner import run_ingest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = args.paper.read_bytes()
    sha = digest(raw)
    with tempfile.TemporaryDirectory(prefix="phase-e-paper-") as directory:
        root = Path(directory)
        inputs, output = root / "inputs", root / "output"
        inputs.mkdir()
        output.mkdir()
        (inputs / sha[7:]).write_bytes(raw)
        (inputs / "request.json").write_text(
            json.dumps(
                {
                    "runtime_version": json.loads(Path("infra/parsing/runtime.json").read_text())[
                        "runtime_version"
                    ],
                    "sources": [
                        {
                            "source_id": str(uuid4()),
                            "path": args.paper.name,
                            "sha256": sha,
                            "stored_only": False,
                            "cached_report": None,
                        }
                    ],
                }
            )
        )
        result = run_ingest(
            inputs,
            output,
            lambda: None,
            threading.Event(),
            image="menumotion-parser:local",
            memory="4g",
            timeout_seconds=300,
        )
        if result.get("status") != "accepted":
            raise RuntimeError(f"Offline paper parsing failed: {result}")
        entry = result["files"][0]
        parsed = json.loads((output / "files" / entry["sha256"][7:]).read_text())
        report = parsed["profiles"][0]["report"]
    route = "offline_parser_sandbox"
    if len(report.get("figures", [])) < 3:
        raise ValueError("This regression requires at least three accepted parser crops")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {
                **report,
                "paper_pdf": str(args.paper.resolve()),
                "paper_sha256": sha,
                "preparation": route,
            }
        )
    )
    print(
        json.dumps(
            {
                "output": str(args.output),
                "paper_sha256": sha,
                "figures": len(report["figures"]),
                "preparation": route,
            }
        )
    )


if __name__ == "__main__":
    main()

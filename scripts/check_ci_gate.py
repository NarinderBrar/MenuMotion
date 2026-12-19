"""Fail the required CI gate if any prerequisite failed, skipped or was cancelled."""

import json
import os


def main() -> None:
    jobs = json.loads(os.environ["NEEDS_JSON"])
    if not jobs:
        raise SystemExit("CI gate received no prerequisite results")
    failed = [name for name, job in jobs.items() if job.get("result") != "success"]
    if failed:
        raise SystemExit("Required checks did not pass: " + ", ".join(sorted(failed)))
    print("All required checks passed.")


if __name__ == "__main__":
    main()

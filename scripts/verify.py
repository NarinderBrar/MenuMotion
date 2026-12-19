"""One line per check: tests, lint, types and contracts (`make verify`).

    make verify            # everything
    make verify ONLY=py    # python only: pytest, ruff, format, mypy
    make verify ONLY=js    # js only: node tests, vitest, prettier, tsc

Prints failing test names or the last lines of a failing tool, never full logs.
Exit status is non-zero when any check fails.
"""

import argparse
import re
import sys
from concurrent.futures import ThreadPoolExecutor

from scripts.devtools import Outcome, Summarizer, last_match, run, tail

UV = ["uv", "run", "--locked", "--all-packages"]


def pytest_summary(output: str, code: int) -> tuple[str, list[str]]:
    summary = last_match(r"^=*\s*(\d+ (?:passed|failed).*?) in [\d.]+s", output) or last_match(
        r"^(\d+ passed.*)$", output
    )
    failed = re.findall(r"^FAILED (\S+)", output, flags=re.MULTILINE)
    errors = re.findall(r"^ERROR (\S+)", output, flags=re.MULTILINE)
    details = (failed + errors)[:15]
    return (summary or ("ok" if code == 0 else "failed")), details or (
        [] if code == 0 else tail(output)
    )


def node_summary(output: str, code: int) -> tuple[str, list[str]]:
    passed = sum(int(n) for n in re.findall(r"^ℹ pass (\d+)", output, flags=re.MULTILINE))
    failed = sum(int(n) for n in re.findall(r"^ℹ fail (\d+)", output, flags=re.MULTILINE))
    vitest = last_match(r"Tests\s+(\d+ passed[^\n]*)", output)
    summary = f"node {passed} passed, {failed} failed" + (
        f"; vitest {vitest.strip()}" if vitest else ""
    )
    bad = re.findall(r"^\s*(?:✖|not ok|FAIL)\s+(.+)$", output, flags=re.MULTILINE)
    return summary, [line[:160] for line in bad[:15]] or ([] if code == 0 else tail(output))


def simple(ok_text: str) -> Summarizer:
    def summarize(output: str, code: int) -> tuple[str, list[str]]:
        return (ok_text if code == 0 else "failed"), ([] if code == 0 else tail(output, 12))

    return summarize


def mypy_summary(output: str, code: int) -> tuple[str, list[str]]:
    line = last_match(r"^(Success: .*|Found \d+ errors? .*)$", output) or "failed"
    errors = re.findall(r"^(\S+\.py:\d+: error: .*)$", output, flags=re.MULTILINE)
    return line, [e[:200] for e in errors[:15]]


CHECKS: dict[str, list[tuple[str, list[str], Summarizer, int]]] = {
    "py": [
        ("pytest", [*UV, "pytest", "-q", "-p", "no:cacheprovider"], pytest_summary, 900),
        ("ruff check", [*UV, "ruff", "check", "."], simple("clean"), 300),
        ("ruff format", [*UV, "ruff", "format", "--check", "."], simple("formatted"), 300),
        ("mypy", [*UV, "mypy"], mypy_summary, 600),
    ],
    "js": [
        ("node+vitest", ["pnpm", "test"], node_summary, 900),
        ("prettier", ["pnpm", "lint"], simple("formatted"), 300),
        ("tsc", ["pnpm", "typecheck"], simple("clean"), 600),
        ("contracts", ["make", "-s", "contracts-check"], simple("up to date"), 300),
        # The production bundles type-check more strictly than `pnpm typecheck`; a failing
        # build once kept every screen change off the running app for hours.
        (
            "bundles",
            ["make", "-s", "app-build", "lab-build"],
            simple("built"),
            600,
        ),
    ],
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("py", "js", "all"), default="all")
    args = parser.parse_args()
    groups = ["py", "js"] if args.only == "all" else [args.only]
    checks = [check for group in groups for check in CHECKS[group]]
    # Python and JS checks touch different caches, so they run side by side.
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(run, name, argv, summarize, timeout=timeout)
            for name, argv, summarize, timeout in checks
        ]
        outcomes: list[Outcome] = [future.result() for future in futures]
    for outcome in outcomes:
        print(outcome.line())
        for detail in outcome.details:
            print(f"        {detail}")
    failed = [o.name for o in outcomes if not o.ok]
    print("ALL PASS" if not failed else f"FAILED: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

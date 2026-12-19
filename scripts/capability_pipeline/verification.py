"""Independent verification runner with an explicit command allowlist.

Checks run inside the attempt's isolated checkout, against the exact patch the
attempt produced, never against the user's working tree. Workspace packages are
installed editable from the user's checkout, so the checkout's own ``src``
directories are put first on ``PYTHONPATH`` to make the patched code the code
under test.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from scripts.capability_pipeline.artifacts import (
    ArtifactStore,
    canonical_json,
    content_hash,
    file_sha256,
)
from scripts.capability_pipeline.baseline import (
    BaselineError,
    changed_paths,
    checkout_diff,
    disallowed_paths,
)
from scripts.capability_pipeline.contracts import (
    VERIFICATION_SCHEMA,
    AttemptState,
    ReviewState,
    TaskState,
)
from scripts.capability_pipeline.state import StateStore, utc_now

# Import roots of the uv workspace members, relative to a checkout.
WORKSPACE_IMPORT_ROOTS = (
    "services/agent/src",
    "services/api/src",
    "services/pipeline/src",
    "packages/spec-types/python",
)
LIST_TOKENS = ("{changed_tests}", "{changed_python}")


class VerificationError(RuntimeError):
    """Verification prerequisites or allowlisted checks failed."""


def load_checks(path: Path) -> dict[str, Any]:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("checks"), dict):
        raise VerificationError(f"Invalid checks file: {path}")
    return data


def checkout_environment(checkout: Path) -> dict[str, str]:
    """Environment whose imports resolve to the checkout before editable installs."""
    environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    roots = [str(checkout / root) for root in WORKSPACE_IMPORT_ROOTS if (checkout / root).is_dir()]
    environment["PYTHONPATH"] = os.pathsep.join([str(checkout), *roots])
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def _token_values(paths: tuple[str, ...], checkout: Path) -> dict[str, list[str]]:
    existing = [path for path in paths if (checkout / path).is_file()]
    return {
        "{changed_tests}": [
            path
            for path in existing
            if path.startswith("tests/")
            and Path(path).name.startswith("test_")
            and path.endswith(".py")
        ],
        "{changed_python}": [path for path in existing if path.endswith(".py")],
    }


class VerificationRunner:
    def __init__(
        self,
        *,
        repo_root: Path,
        run_dir: Path,
        checks_path: Path,
        artifacts: ArtifactStore,
        state: StateStore,
        timeout_seconds: int = 300,
        max_output_bytes: int = 65536,
        allowed_changes: tuple[str, ...] = (),
    ) -> None:
        self.repo_root = repo_root
        self.run_dir = run_dir
        self.checks_path = checks_path
        self.artifacts = artifacts
        self.state = state
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes
        self.allowed_changes = allowed_changes

    def dependencies_hash(
        self, *, task_fingerprint: str, baseline_hash: str, diff_hash: str, catalog_digest: str
    ) -> str:
        return content_hash(
            canonical_json(
                {
                    "task_fingerprint": task_fingerprint,
                    "baseline_hash": baseline_hash,
                    "diff_hash": diff_hash,
                    "catalog_digest": catalog_digest,
                    "checks": load_checks(self.checks_path).get("checks"),
                    "contract_version": VERIFICATION_SCHEMA,
                }
            )
        )

    def verify(
        self,
        *,
        run_id: str,
        task_id: str,
        catalog_digest: str,
        microscopy_source: Path | None = None,
    ) -> dict[str, Any]:
        task = self.state.task(run_id, task_id)
        if task is None:
            raise VerificationError(f"Unknown task: {task_id}")
        if task.status not in (TaskState.IMPLEMENTED, TaskState.VERIFYING):
            raise VerificationError(f"Task {task_id} has no implementation to verify")
        attempts = self.state.attempts(run_id, task_id)
        if not attempts:
            raise VerificationError(f"Task {task_id} has no execution attempt")
        attempt = attempts[-1]
        if attempt.status not in (AttemptState.SUCCEEDED, AttemptState.RECONCILED):
            raise VerificationError("Verification requires a successful isolated execution")
        patch = (
            Path(attempt.result_path).with_name("patch.diff") if attempt.result_path else Path("")
        )
        if not patch.is_file() or patch.stat().st_size == 0:
            raise VerificationError("No reviewable patch was produced")
        checkout = Path(attempt.checkout_path)
        if not attempt.checkout_path or not (checkout / ".git").exists():
            raise VerificationError(f"Isolated checkout is missing: {checkout}")

        # The checkout must still contain exactly the patch the attempt recorded.
        try:
            current = content_hash(checkout_diff(checkout))
            paths = changed_paths(checkout)
        except BaselineError as exc:
            raise VerificationError(f"Cannot read the isolated checkout: {exc}") from exc
        if current != attempt.diff_hash or file_sha256(patch) != attempt.diff_hash:
            raise VerificationError(
                "Isolated checkout no longer matches the recorded patch; it was changed "
                "after the attempt finished"
            )
        if self.allowed_changes:
            outside = disallowed_paths(paths, self.allowed_changes)
            if outside:
                raise VerificationError(
                    "Patch touches paths outside the task allowlist: " + ", ".join(outside[:10])
                )

        checks = load_checks(self.checks_path)
        registry = checks.get("checks")
        assert isinstance(registry, dict)
        dependencies = self.dependencies_hash(
            task_fingerprint=task.fingerprint,
            baseline_hash=attempt.baseline_hash,
            diff_hash=attempt.diff_hash,
            catalog_digest=catalog_digest,
        )
        superseded = self.state.mark_verifications_stale(run_id, task_id, dependencies)
        self.state.set_task_status(run_id, task_id, TaskState.VERIFYING)

        environment = checkout_environment(checkout)
        token_values = _token_values(paths, checkout)
        results: dict[str, Any] = {}
        required = [
            name
            for name, item in registry.items()
            if isinstance(item, dict) and item.get("required")
        ]
        for name, definition in sorted(registry.items()):
            if not isinstance(definition, dict):
                continue
            argv = [str(part) for part in definition.get("argv", [])]
            if not argv:
                raise VerificationError(f"Check {name} has no command")
            for part in argv:
                if part.startswith("/"):
                    raise VerificationError(f"Check {name} references paths outside the repository")
            if argv[0] == "python":
                argv[0] = sys.executable
            if "{microscopy_source}" in argv:
                if microscopy_source is None or not microscopy_source.is_file():
                    results[name] = {
                        "status": "skipped_unavailable",
                        "argv": argv,
                        "reason": "real TIFF source unavailable",
                    }
                    continue
                argv = [
                    part.replace("{microscopy_source}", str(microscopy_source.resolve()))
                    for part in argv
                ]
            empty_token = next(
                (token for token in LIST_TOKENS if token in argv and not token_values[token]),
                None,
            )
            if empty_token is not None:
                passes = definition.get("if_empty") == "pass"
                results[name] = {
                    "status": "passed" if passes else "failed",
                    "argv": argv,
                    "reason": f"patch has no files for {empty_token}",
                }
                continue
            expanded: list[str] = []
            for part in argv:
                expanded.extend(token_values[part] if part in LIST_TOKENS else [part])
            argv = expanded
            try:
                completed = subprocess.run(
                    argv,
                    cwd=checkout,
                    env=environment,
                    capture_output=True,
                    timeout=self.timeout_seconds,
                    check=False,
                )
                output = completed.stdout + completed.stderr
                exit_code = completed.returncode
            except subprocess.TimeoutExpired:
                output = b"verification timeout"
                exit_code = 124
            log_path = self.run_dir / "logs" / f"{task_id}-{attempt.attempt_id}-{name}.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            truncated = len(output) > self.max_output_bytes
            log_path.write_bytes(output[-self.max_output_bytes :])
            results[name] = {
                "status": "passed" if exit_code == 0 else "failed",
                "argv": argv,
                "exit_code": exit_code,
                "log": str(log_path),
                "log_sha256": file_sha256(log_path),
                "output_truncated": truncated,
            }

        all_required_passed = all(
            results.get(name, {}).get("status") == "passed" for name in required
        )
        payload: dict[str, Any] = {
            "schema": VERIFICATION_SCHEMA,
            "run_id": run_id,
            "task_id": task_id,
            "attempt_id": attempt.attempt_id,
            "dependencies_hash": dependencies,
            "stale": False,
            "superseded_verifications": superseded,
            "commands": results,
            "required_checks": required,
            "changed_paths": list(paths),
            "runtime_fingerprints": {
                "catalog_digest": catalog_digest,
                "baseline_revision": attempt.baseline_revision,
                "baseline_hash": attempt.baseline_hash,
                "diff_hash": attempt.diff_hash,
                "checkout": str(checkout),
                "python": sys.version.split()[0],
            },
            "artifact_hashes": {
                "patch": file_sha256(patch),
            },
            "numeric_tolerances": "not_assessed",
            "visual_inspection": "pending_human",
            "passed": all_required_passed,
            "review_state": str(ReviewState.PENDING),
            "checked_at": utc_now(),
        }
        record = self.artifacts.write("verification", payload)
        self.state.record_verification(
            run_id,
            f"{task_id}:{attempt.attempt_id}:{dependencies[:16]}:{uuid.uuid4().hex[:8]}",
            task_id,
            attempt.attempt_id,
            dependencies,
            str(record.path),
            False,
        )
        if all_required_passed:
            self.state.set_task_status(run_id, task_id, TaskState.TECHNICALLY_VERIFIED)
        else:
            self.state.set_task_status(
                run_id, task_id, TaskState.IMPLEMENTED, "required verification check failed"
            )
        payload["artifact_path"] = str(record.path)
        payload["artifact_sha256"] = record.sha256
        return payload

"""Host-side controller for resumable Phase D capability pipeline work."""

from __future__ import annotations

import os
import socket
import uuid
from pathlib import Path

from scripts.capability_pipeline.artifacts import (
    ArtifactStore,
    artifact_payload,
    content_hash,
    file_sha256,
)
from scripts.capability_pipeline.assessment import assess_batch
from scripts.capability_pipeline.baseline import (
    capture_baseline,
    changed_paths,
    disallowed_paths,
    untracked_sources,
)
from scripts.capability_pipeline.catalog import export_catalog
from scripts.capability_pipeline.contracts import (
    AttemptState,
    PipelineLimits,
    ReviewState,
    RunResult,
    TaskRequest,
    TaskState,
    Usage,
)
from scripts.capability_pipeline.inventory import build_inventory
from scripts.capability_pipeline.planning import (
    ALLOWED_CHANGES,
    EXPECTED_DELIVERABLES,
    REQUIRED_CHECKS,
    STOPPING_CONDITIONS,
    plan_tasks,
)
from scripts.capability_pipeline.reports import export_tracker, report_all
from scripts.capability_pipeline.reviewed import RegisteredSource, load_registered_sources
from scripts.capability_pipeline.runner import Runner, make_runner
from scripts.capability_pipeline.state import AttemptRow, StateStore, TaskRow, parse_time, utc_now
from scripts.capability_pipeline.verification import VerificationRunner

DEFAULT_COLLECTION = (
    Path(os.environ.get("MENUMOTION_DATA", "~/MenuMotionData")).expanduser() / "Papers_50_Diverse"
)


class PipelineError(RuntimeError):
    """A command precondition was not satisfied."""


class Pipeline:
    def __init__(
        self,
        *,
        run_id: str,
        repo_root: Path,
        cache_root: Path,
        collection_dir: Path = DEFAULT_COLLECTION,
        limits: PipelineLimits | None = None,
    ) -> None:
        self.run_id = run_id
        self.repo_root = repo_root.resolve()
        self.run_dir = cache_root.resolve() / run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.collection_dir = collection_dir
        self.handoff_path = (
            self.repo_root / "scripts" / "capability_pipeline" / "Phase_D_Agent_Handoff_Plan.md"
        )
        self.first_batch_csv = self.repo_root / "docs" / "benchmarks" / "Phase_D_10_Papers.csv"
        self.rules_path = (
            self.repo_root / "docs" / "benchmarks" / "phase_d_pipeline" / "capability_rules_v1.json"
        )
        self.checks_path = (
            self.repo_root / "docs" / "benchmarks" / "phase_d_pipeline" / "checks_v1.json"
        )
        # One folder per batch: docs/benchmarks/phase_d_batch_NN/{sources.json,assessments/}.
        self.reviewed_root = self.repo_root / "docs" / "benchmarks"
        self.reviewed_glob = "phase_d_batch_*"
        self.limits = limits or PipelineLimits()
        self.artifacts = ArtifactStore(self.run_dir / "artifacts")
        self.state = StateStore(self.run_dir / "state.sqlite3")
        catalog_record, catalog = export_catalog(self.artifacts)
        config: dict[str, object] = {
            "repo_root": str(self.repo_root),
            "collection_dir": str(self.collection_dir),
            "handoff": str(self.handoff_path),
            "first_batch": str(self.first_batch_csv),
            "rules": str(self.rules_path),
            "checks": str(self.checks_path),
            "reviewed_inputs": str(self.reviewed_root / self.reviewed_glob),
        }
        self.state.initialize(run_id, config, str(catalog.get("digest", "unavailable")))
        self.state.set_pointer(run_id, "catalog", str(catalog_record.path))

    def _catalog(self) -> dict[str, object]:
        return artifact_payload(self._required("catalog"))

    def _required(self, kind: str) -> Path:
        """The artifact a stage last produced, as recorded in state (never by mtime)."""
        recorded = self.state.pointer(self.run_id, kind)
        if not recorded or not Path(recorded).is_file():
            raise PipelineError(
                f"Run {self.run_id} has no {kind} artifact; run the earlier stage first"
            )
        return Path(recorded)

    def _registered(self) -> list[RegisteredSource]:
        result: list[RegisteredSource] = []
        for manifest in sorted(self.reviewed_root.glob(f"{self.reviewed_glob}/sources.json")):
            result.extend(load_registered_sources(manifest, self.repo_root))
        ids = [item.source_id for item in result]
        if len(set(ids)) != len(ids):
            raise PipelineError("A source_id is registered in more than one batch manifest")
        return result

    def _reviewed_files(self) -> dict[str, Path]:
        files: dict[str, Path] = {}
        for path in sorted(self.reviewed_root.glob(f"{self.reviewed_glob}/assessments/*.json")):
            if path.stem in files:
                raise PipelineError(f"{path.stem} has reviewed assessments in two batches")
            files[path.stem] = path
        return files

    def export_tracker(self, *, batch: str, output: Path) -> dict[str, object]:
        result = export_tracker(
            run_id=self.run_id,
            state=self.state,
            inventory=artifact_payload(self._required("inventory")),
            assessment_summary=artifact_payload(self._required("assessment-summary")),
            batch=batch,
            output=output if output.is_absolute() else self.repo_root / output,
        )
        return {"stage": "export-tracker", **result}

    def inventory(self) -> dict[str, object]:
        result = build_inventory(
            run_id=self.run_id,
            collection_dir=self.collection_dir,
            handoff_path=self.handoff_path,
            first_batch_csv=self.first_batch_csv,
            state=self.state,
            artifacts=self.artifacts,
            registered_sources=self._registered(),
        )
        self.state.set_pointer(self.run_id, "inventory", str(result["artifact_path"]))
        return {
            "stage": "inventory",
            "counts": result["counts"],
            "artifact": result["artifact_path"],
        }

    def assess(self) -> dict[str, object]:
        inventory = artifact_payload(self._required("inventory"))
        result = assess_batch(
            run_id=self.run_id,
            inventory=inventory,
            catalog=self._catalog(),
            rules_path=self.rules_path,
            artifacts=self.artifacts,
            state=self.state,
            reviewed_files=self._reviewed_files(),
            collection_dir=self.collection_dir,
            registered_sources=self._registered(),
        )
        self.state.set_pointer(self.run_id, "assessment-summary", str(result["artifact_path"]))
        return {
            "stage": "assess",
            "counts": result["counts"],
            "reused": result["reused"],
            "created": result["created"],
            "artifact": result["artifact_path"],
        }

    def plan(self) -> dict[str, object]:
        inventory = artifact_payload(self._required("inventory"))
        plan = plan_tasks(
            run_id=self.run_id,
            run_dir=self.run_dir,
            inventory=inventory,
            assessment_summary=artifact_payload(self._required("assessment-summary")),
            catalog=self._catalog(),
            artifacts=self.artifacts,
            state=self.state,
            limits=self.limits,
        )
        self.state.set_pointer(self.run_id, "plan", str(plan["artifact_path"]))
        return {
            "stage": "plan",
            "counts": plan["counts"],
            "artifact": plan["artifact_path"],
        }

    def status(self) -> dict[str, object]:
        papers = [paper.as_dict() for paper in self.state.papers(self.run_id)]
        tasks = [task.as_dict() for task in self.state.tasks(self.run_id)]
        return {
            "stage": "status",
            "run_id": self.run_id,
            "papers": papers,
            "tasks": tasks,
            "counts": {
                "papers": len(papers),
                "tasks": len(tasks),
                "task_states": {
                    state: sum(1 for task in tasks if task["status"] == state)
                    for state in sorted({str(task["status"]) for task in tasks})
                },
                "review_pending": sum(
                    1 for paper in papers if paper["review"] == str(ReviewState.PENDING)
                ),
            },
            "catalog": self._catalog().get("digest"),
        }

    def _baseline_allowlist(self) -> tuple[str, ...]:
        """Every untracked, non-ignored source file, so uncommitted work is not omitted."""
        return untracked_sources(self.repo_root)

    def _request(
        self,
        task: object,
        *,
        attempt_number: int,
        checkout_path: Path,
        scenario: str,
        model: str,
    ) -> TaskRequest:
        assert isinstance(task, TaskRow)
        output = self.run_dir / "runs" / task.task_id / f"attempt-{attempt_number:02d}"
        return TaskRequest(
            task_id=task.task_id,
            fingerprint=task.fingerprint,
            handoff_path=str(Path(task.handoff_path)),
            benchmark_paths=task.benchmark_paths,
            checkout_path=str(checkout_path),
            output_path=str(output),
            allowed_paths=ALLOWED_CHANGES,
            allowed_commands=("git diff", *REQUIRED_CHECKS),
            required_checks=REQUIRED_CHECKS,
            stopping_conditions=STOPPING_CONDITIONS,
            expected_deliverables=EXPECTED_DELIVERABLES,
            timeout_seconds=self.limits.timeout_seconds,
            max_output_bytes=self.limits.max_output_bytes,
            prompt_budget_bytes=self.limits.prompt_budget_bytes,
            scenario=scenario,
            model=model,
        )

    def _runner(self, name: str, binary: str = "opencode") -> Runner:
        return make_runner(name, binary=binary)

    def _finalize(
        self,
        *,
        task_id: str,
        attempt_id: str,
        owner: str,
        result_path: str,
        result: object,
    ) -> dict[str, object]:
        assert isinstance(result, RunResult)
        task = self.state.task(self.run_id, task_id)
        if result.status == AttemptState.SUCCEEDED and task is not None:
            attempt = self.state.attempt(self.run_id, attempt_id)
            checkout = Path(attempt.checkout_path) if attempt is not None else Path("")
            if (checkout / ".git").exists():
                outside = disallowed_paths(changed_paths(checkout), task.allowed_changes)
                if outside:
                    result = RunResult(
                        status=AttemptState.FAILED,
                        usage=result.usage,
                        patch_path=result.patch_path,
                        log_path=result.log_path,
                        final_status={**result.final_status, "disallowed_paths": outside},
                        error="patch touches paths outside the task allowlist: "
                        + ", ".join(outside[:10]),
                        runner_version=result.runner_version,
                        output_truncated=result.output_truncated,
                    )
        usage_record = self.artifacts.write("usage", result.usage.as_dict())
        patch = Path(result.patch_path)
        diff_hash = ""
        if patch.is_file():
            diff_hash = file_sha256(patch)
        self.state.set_attempt_status(
            self.run_id,
            attempt_id,
            result.status,
            finished_at=utc_now(),
            result_path=result_path,
            usage_path=str(usage_record.path),
            error=result.error,
            diff_hash=diff_hash,
        )
        self.state.release_lease(self.run_id, task_id, owner)
        if result.status == AttemptState.SUCCEEDED:
            self.state.set_task_status(self.run_id, task_id, TaskState.IMPLEMENTED)
            if task is not None:
                for paper_id in task.dependent_papers:
                    self.state.set_paper_status(
                        self.run_id, paper_id, implementation=TaskState.IMPLEMENTED
                    )
        else:
            error = result.error or str(result.status)
            if task is not None and task.attempt_count < self.limits.max_attempts:
                error += "; targeted repair required, no automatic retry"
            else:
                error += "; repair attempts exhausted"
            self.state.set_task_status(self.run_id, task_id, TaskState.FAILED, error)
        return {
            "stage": "run-task",
            "task_id": task_id,
            "attempt_id": attempt_id,
            "status": str(result.status),
            "error": result.error,
        }

    def run_task(
        self,
        task_id: str,
        *,
        runner_name: str = "fake",
        model: str = "",
        opencode_binary: str = "opencode",
        enable_agent: bool = False,
        scenario: str = "success",
    ) -> dict[str, object]:
        if runner_name == "opencode" and not enable_agent:
            raise PipelineError("Live agent execution requires --enable-agent")
        task = self.state.task(self.run_id, task_id)
        if task is None:
            raise PipelineError(f"Unknown task: {task_id}")
        exhausted = task.attempt_count >= self.limits.max_attempts
        if exhausted and task.status in (TaskState.FAILED, TaskState.READY):
            raise PipelineError(
                f"Task {task_id} has exhausted its {self.limits.max_attempts} attempts"
            )
        if task.status == TaskState.FAILED:
            # One targeted repair: an explicit operator command, never an automatic retry.
            self.state.set_task_status(self.run_id, task_id, TaskState.READY)
            refreshed = self.state.task(self.run_id, task_id)
            assert refreshed is not None
            task = refreshed
        if task.status == TaskState.BENCHMARK_READY:
            raise PipelineError(
                f"Task {task_id} is waiting on inputs: {task.last_error or 'unspecified'}"
            )
        if task.status != TaskState.READY:
            detail = f" ({task.last_error})" if task.last_error else ""
            raise PipelineError(f"Task {task_id} is {task.status}{detail}")
        owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        now = utc_now()
        if not self.state.acquire_lease(
            self.run_id, task_id, owner, now, self.limits.timeout_seconds + 60
        ):
            raise PipelineError(f"Task {task_id} is already leased or running")
        attempt_number = task.attempt_count + 1
        attempt_id = f"A-{attempt_number:02d}-{owner.rsplit(':', 1)[-1]}"
        checkout = self.run_dir / "checkouts" / f"{task_id}-{attempt_id}"
        try:
            baseline = capture_baseline(
                repo_root=self.repo_root,
                destination=checkout,
                untracked_paths=self._baseline_allowlist(),
            )
            request = self._request(
                task,
                attempt_number=attempt_number,
                checkout_path=checkout,
                scenario=scenario,
                model=model,
            )
        except Exception as exc:
            # No agent ran, so this neither consumes an attempt nor leaves a lease behind.
            self.state.abort_lease(
                self.run_id, task_id, owner, f"baseline failed: {type(exc).__name__}: {exc}"
            )
            raise
        self.state.record_attempt(
            AttemptRow(
                run_id=self.run_id,
                attempt_id=attempt_id,
                task_id=task_id,
                runner=runner_name,
                provider=model or runner_name,
                status=AttemptState.RUNNING,
                baseline_revision=baseline.revision,
                baseline_hash=baseline.baseline_hash,
                checkout_path=str(checkout),
                started_at=now,
            )
        )
        output = Path(request.output_path)
        result_path = str(output / "result.json")
        try:
            runner = self._runner(runner_name, opencode_binary)
            result = runner.execute(request, baseline)
        except Exception as exc:
            log = output / "agent.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(f"runner error: {type(exc).__name__}: {exc}\n", encoding="utf-8")
            result = RunResult(
                status=AttemptState.FAILED,
                usage=Usage(source="runner error"),
                log_path=str(log),
                final_status={"status": "failed", "runner_error": type(exc).__name__},
                error=f"{type(exc).__name__}: {exc}",
            )
        return self._finalize(
            task_id=task_id,
            attempt_id=attempt_id,
            owner=owner,
            result_path=result_path,
            result=result,
        )

    def resume(
        self, *, runner_name: str = "fake", opencode_binary: str = "opencode"
    ) -> dict[str, object]:
        """Reconcile external runners before reclaiming any leased task."""
        running = [
            item for item in self.state.attempts(self.run_id) if item.status == AttemptState.RUNNING
        ]
        now = parse_time(utc_now())
        reconciled: list[str] = []
        interrupted: list[str] = []
        still_leased: list[str] = []
        orphaned: list[str] = []
        running_tasks = {item.task_id for item in running}
        for claimed in self.state.tasks(self.run_id):
            # Killed between claiming the lease and recording the attempt: no agent
            # started, so release the claim once its lease has expired.
            if claimed.status != TaskState.RUNNING or claimed.task_id in running_tasks:
                continue
            if claimed.lease_until and parse_time(claimed.lease_until) > now:
                still_leased.append(claimed.task_id)
                continue
            self.state.abort_lease(
                self.run_id, claimed.task_id, claimed.lease_owner, "claim abandoned before start"
            )
            orphaned.append(claimed.task_id)
        for attempt in running:
            task = self.state.task(self.run_id, attempt.task_id)
            if task is None:
                continue
            number = int(attempt.attempt_id.split("-")[1])
            request = self._request(
                task,
                attempt_number=number,
                checkout_path=Path(attempt.checkout_path),
                scenario="reconcile",
                model="",
            )
            runner = self._runner(attempt.runner or runner_name, opencode_binary)
            result = runner.reconcile(request)
            lease_live = bool(task.lease_until) and parse_time(task.lease_until) > now
            if result is None and lease_live:
                # Another controller may still be running this agent; never reclaim it.
                still_leased.append(attempt.attempt_id)
                continue
            if result is None:
                result = RunResult(
                    status=AttemptState.INTERRUPTED,
                    usage=Usage(source="reconciliation"),
                    error="no completion marker; not restarted automatically",
                )
                interrupted.append(attempt.attempt_id)
            else:
                reconciled.append(attempt.attempt_id)
            self._finalize(
                task_id=attempt.task_id,
                attempt_id=attempt.attempt_id,
                owner=task.lease_owner,
                result_path=str(Path(request.output_path) / "result.json"),
                result=result,
            )
        return {
            "stage": "resume",
            "reconciled": reconciled,
            "interrupted": interrupted,
            "still_leased": still_leased,
            "orphaned_claims_released": orphaned,
            "running": len(running),
        }

    def verify(self, task_id: str, *, microscopy_source: Path | None = None) -> dict[str, object]:
        config = self.state.config(self.run_id)
        task = self.state.task(self.run_id, task_id)
        if task is None:
            raise PipelineError(f"Unknown task: {task_id}")
        runner = VerificationRunner(
            repo_root=self.repo_root,
            run_dir=self.run_dir,
            checks_path=self.checks_path,
            artifacts=self.artifacts,
            state=self.state,
            timeout_seconds=self.limits.timeout_seconds * 3,
            max_output_bytes=self.limits.max_output_bytes,
            allowed_changes=task.allowed_changes,
        )
        result = runner.verify(
            run_id=self.run_id,
            task_id=task_id,
            catalog_digest=str(config.get("catalog_digest", "unavailable")),
            microscopy_source=microscopy_source,
        )
        return {
            "stage": "verify",
            "task_id": task_id,
            "passed": result["passed"],
            "commands": {
                name: {key: item.get(key) for key in ("status", "reason", "exit_code", "log")}
                for name, item in result["commands"].items()
            },
            "superseded_verifications": result["superseded_verifications"],
            "artifact": result["artifact_path"],
        }

    def record_review(
        self, task_id: str, *, status: ReviewState, reviewer: str, rationale: str
    ) -> dict[str, object]:
        review_id = (
            f"R-{content_hash((task_id + reviewer + rationale + utc_now()).encode('utf-8'))[:16]}"
        )
        self.state.record_review(self.run_id, review_id, task_id, status, reviewer, rationale)
        self.state.event(
            self.run_id,
            "review",
            {"task_id": task_id, "status": str(status), "reviewer": reviewer},
        )
        return {"stage": "record-review", "task_id": task_id, "status": str(status)}

    def report(self) -> dict[str, object]:
        summary = report_all(
            run_id=self.run_id,
            state=self.state,
            output_dir=self.run_dir / "reports",
            inventory_path=self._required("inventory"),
            plan_path=self._required("plan"),
            assessment_path=self._required("assessment-summary"),
        )
        return {"stage": "report", "summary": summary}

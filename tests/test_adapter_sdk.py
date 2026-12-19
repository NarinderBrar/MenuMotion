"""Offline render contracts, canonical cache identity and file boundary checks."""

import base64
import json
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.adapters.harness import (
    MAX_FILE,
    RenderFailure,
    execute_chunk,
    validate_outputs,
)
from menumotion_agent.adapters.reference import ReferenceAdapter, digest
from menumotion_agent.adapters.sdk import Adapter, Chunk, cache_key, catalog_entries
from menumotion_agent.main import Stopped, run_process
from menumotion_api.planner.contracts import TemplateInfo
from menumotion_api.render_jobs import reference_spec, validate_completion
from menumotion_pipeline.queue import JobConflict
from pydantic import ValidationError

from menumotion_specs.models import RenderSpec


def test_reference_protocol_catalog_and_determinism(tmp_path: Path) -> None:
    adapter = ReferenceAdapter()
    assert isinstance(adapter, Adapter)
    entries = catalog_entries([adapter])
    assert len(entries) == 1
    info = TemplateInfo.model_validate(entries[0])
    assert info.status == "implemented" and info.allowed_labels == ("illustration",)
    spec = reference_spec()
    assert adapter.validate(spec) == []
    assert adapter.estimate(spec).pool == "cpu"
    chunk = adapter.plan(spec)[0]
    result = execute_chunk(adapter, chunk, tmp_path, tmp_path)
    again = execute_chunk(adapter, chunk, tmp_path, tmp_path)
    assert result == again
    assert all(check.passed for check in result.checks)
    assert result.logs_digest == digest(result.logs.encode())
    envelope: dict[str, Any] = {
        "result": result.model_dump(mode="json"),
        "blobs": [
            {
                "sha256": item.sha256,
                "data": base64.b64encode((tmp_path / item.path).read_bytes()).decode(),
            }
            for item in result.files
        ],
    }
    validated, _ = validate_completion(json.dumps(envelope).encode(), chunk)
    assert validated == result
    envelope["blobs"][0]["data"] = "AAAA"
    with pytest.raises(JobConflict):
        validate_completion(json.dumps(envelope).encode(), chunk)


def key(spec: RenderSpec, **updates: Any) -> str:
    changed = RenderSpec.model_validate({**spec.model_dump(), **updates})
    return cache_key(
        changed, Chunk(spec=changed, start_frame=0, end_frame=1), changed.adapter_version
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("adapter", "manim"),
        ("adapter_version", "different-exact-build"),
        ("template", "other@1"),
        ("params", {"colour": 123}),
        ("inputs", [{"name": "source", "sha256": "sha256:" + "a" * 64}]),
        ("results_ref", {"name": "results", "sha256": "sha256:" + "b" * 64}),
        ("quality", "preview"),
        ("resolution", [64, 36]),
        ("alpha", True),
        ("seed", 43),
        ("timing", {"fps": 24, "frames": 1}),
        ("timing", {"fps": 30, "frames": 2}),
    ],
)
def test_cache_fields(field: str, value: Any) -> None:
    spec = reference_spec()
    assert key(spec) != key(spec, **{field: value})


def test_cache_range_version_and_parameter_order() -> None:
    spec = reference_spec().model_copy(update={"params": {"a": 1, "b": 2}})
    assert key(spec) == key(spec, params={"b": 2, "a": 1})
    spec = key_spec = RenderSpec.model_validate(
        {**spec.model_dump(), "timing": {"fps": 30, "frames": 3}}
    )
    chunk = Chunk(spec=spec, start_frame=0, end_frame=1)
    assert cache_key(spec, chunk, "v1") != cache_key(spec, chunk, "v2")
    assert cache_key(spec, chunk, "v1") != cache_key(
        spec, chunk.model_copy(update={"end_frame": 2}), "v1"
    )
    assert cache_key(spec, chunk, "v1") != cache_key(
        spec, Chunk(spec=key_spec, start_frame=1, end_frame=2), "v1"
    )
    with pytest.raises(ValidationError):
        Chunk(spec=spec, start_frame=2, end_frame=1)


@pytest.mark.parametrize(
    "bad", ["../escape", "/absolute", "symlink", "oversize", "fifo", "checksum"]
)
def test_output_boundary(tmp_path: Path, bad: str) -> None:
    adapter = ReferenceAdapter()
    result = execute_chunk(adapter, adapter.plan(reference_spec())[0], tmp_path, tmp_path)
    item = result.files[0]
    path = tmp_path / item.path
    if bad in {"../escape", "/absolute"}:
        item.path = bad
    elif bad == "symlink":
        path.unlink()
        path.symlink_to(tmp_path / "outside")
    elif bad == "oversize":
        with path.open("wb") as target:
            target.truncate(MAX_FILE + 1)
    elif bad == "fifo":
        import os

        path.unlink()
        os.mkfifo(path)
    else:
        path.write_bytes(b"changed")
    with pytest.raises(RenderFailure) as failure:
        validate_outputs(result, tmp_path)
    assert not failure.value.check.passed


def test_adapter_errors_are_checks(tmp_path: Path) -> None:
    class Broken(ReferenceAdapter):
        def verify(self, result: Any, spec: RenderSpec) -> Any:
            raise RuntimeError("secret traceback")

    with pytest.raises(RenderFailure) as failure:
        execute_chunk(Broken(), ReferenceAdapter().plan(reference_spec())[0], tmp_path, tmp_path)
    assert failure.value.check.code == "render_failed"
    assert "secret" not in failure.value.check.message


def test_timeout_kills_process_group(tmp_path: Path) -> None:
    marker = tmp_path / "survived"
    child = "import time; from pathlib import Path; time.sleep(.6); Path('survived').touch()"
    script = (
        f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}]);"
        "time.sleep(10)"
    )
    with pytest.raises(Stopped):
        run_process(
            [sys.executable, "-c", script],
            tmp_path,
            lambda: None,
            threading.Event(),
            timeout_seconds=0.1,
            poll_seconds=0.02,
        )
    threading.Event().wait(0.7)
    assert not marker.exists()


def test_sandbox_requires_isolation_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    from menumotion_agent.ingest_runner import run_ingest

    commands: list[list[str]] = []
    attached: dict[str, Any] = {}
    inspected = {
        "HostConfig": {"Runtime": "runsc", "NetworkMode": "none", "ReadonlyRootfs": True},
        "Config": {"User": "1000:1000", "Env": ["PATH=/usr/bin"]},
    }

    def docker(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        if command[1] == "info":
            value = '{"runsc": {}}'
        elif command[1] == "inspect":
            value = json.dumps([inspected])
        else:
            value = ""
        return subprocess.CompletedProcess(command, 0, value, "")

    def attach(command: list[str], **kwargs: Any) -> Any:
        attached.update(kwargs)
        raise RuntimeError("stop before starting a real process")

    monkeypatch.setattr("menumotion_agent.ingest_runner.os.getuid", lambda: 1000)
    monkeypatch.setattr("menumotion_agent.ingest_runner.subprocess.run", docker)
    monkeypatch.setattr("menumotion_agent.ingest_runner.subprocess.Popen", attach)
    with pytest.raises(RuntimeError, match="stop before"):
        run_ingest(
            tmp_path,
            tmp_path,
            lambda: None,
            threading.Event(),
            image="menumotion-render:local",
            memory="512m",
            timeout_seconds=45,
            output_size="16m",
        )
    create = next(command for command in commands if command[1] == "create")
    for flag, value in [
        ("--runtime", "runsc"),
        ("--network", "none"),
        ("--memory", "512m"),
        ("--cpus", "2"),
        ("--pids-limit", "128"),
        ("--ulimit", "cpu=90:90"),
    ]:
        assert create[create.index(flag) + 1] == value
    assert "--read-only" in create
    assert f"type=bind,src={tmp_path.resolve()},dst=/input,readonly" in create
    assert "/output:size=16m,mode=1777,noexec,nosuid" in create
    assert attached["start_new_session"] is True
    assert set(attached["env"]) == {"PATH", "LANG"}
    assert commands[-1][1:3] == ["rm", "--force"]


def test_bounded_logs_and_failed_verification(tmp_path: Path) -> None:
    from collections.abc import Callable

    from menumotion_agent.adapters.harness import MAX_LOG
    from menumotion_agent.adapters.sdk import RenderResult

    from menumotion_specs.models import Check

    class Noisy(ReferenceAdapter):
        def render(
            self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
        ) -> RenderResult:
            print("x" * (MAX_LOG * 2))
            return super().render(chunk, inputs, out, on_progress)

    chunk = ReferenceAdapter().plan(reference_spec())[0]
    result = execute_chunk(Noisy(), chunk, tmp_path, tmp_path)
    assert len(result.logs) == MAX_LOG
    assert result.logs_digest == digest(result.logs.encode())

    class Rejected(ReferenceAdapter):
        def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]:
            return [Check(code="bad_frame", passed=False, message="Rejected frame")]

    with pytest.raises(RenderFailure) as failure:
        execute_chunk(Rejected(), chunk, tmp_path, tmp_path)
    assert failure.value.check.code == "render_verify"


@pytest.mark.parametrize("adapter_name", ["compositor", "manim"])
def test_render_worker_selects_reviewed_image(
    adapter_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from menumotion_agent.adapters.layout import tier_settings
    from menumotion_agent.adapters.manim_adapter import ManimAdapter
    from menumotion_agent.main import Client
    from menumotion_agent.render_worker import execute_render

    from menumotion_specs.models import Timing

    spec = reference_spec()
    if adapter_name == "manim":
        tier = tier_settings("still")
        spec = spec.model_copy(
            update={
                "adapter": "manim",
                "adapter_version": ManimAdapter().version,
                "template": "title_card@1",
                "params": {"title": "Fixture"},
                "timing": Timing(fps=tier.fps, frames=1),
                "resolution": list(tier.resolution),
            }
        )
    chunk = Chunk(spec=spec, start_frame=0, end_frame=1)
    reference = ReferenceAdapter()
    result = execute_chunk(reference, reference.plan(reference_spec())[0], tmp_path, tmp_path)
    calls: dict[str, Any] = {}

    class LocalClient(Client):
        def post(
            self, path: str, body: dict[str, object] | None = None, token: str | None = None
        ) -> Any:
            if path.endswith("/transfers"):
                return {"chunk": chunk.model_dump(), "upload_url": "unused", "inputs": []}
            return {}

        def upload_file(self, url: str, path: Path) -> None:
            calls["uploaded"] = json.loads(path.read_text())

    def sandbox(inputs: Path, output: Path, *args: Any, **kwargs: Any) -> Any:
        calls.update(kwargs)
        files = output / "files"
        files.mkdir()
        for item in result.files:
            (files / item.sha256[7:]).write_bytes((tmp_path / item.path).read_bytes())
        report = result.model_dump_json().encode()
        sha = digest(report)
        (files / sha[7:]).write_bytes(report)
        return {"status": "accepted", "files": [{"path": "render-report.json", "sha256": sha}]}

    monkeypatch.setattr("menumotion_agent.render_worker.run_render", sandbox)
    execute_render(LocalClient("session"), {"id": "job", "token": "token"}, threading.Event())
    assert calls["image"] == (
        "menumotion-manim:local" if adapter_name == "manim" else "menumotion-render:local"
    )
    assert calls["memory"] == ("2g" if adapter_name == "manim" else "512m")
    assert calls["timeout_seconds"] == (180 if adapter_name == "manim" else 45)
    assert "uploaded" in calls

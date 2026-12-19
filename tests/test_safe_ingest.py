"""Adversarial synthetic ZIP structures and fail-closed ingest policy."""

import io
import stat
import subprocess
import zipfile
from pathlib import Path

import pytest
from menumotion_agent import ingest
from menumotion_agent.ingest import Rejected, members, safe_path, unpack
from menumotion_api.safe_ingest import IngestManifest
from pydantic import ValidationError


@pytest.mark.parametrize(
    "name",
    [
        "../file.csv",
        "/file.csv",
        "C:/file.csv",
        "a\\file.csv",
        "a/../file.csv",
        "a//file.csv",
        "./file.csv",
        "a/\u202efile.csv",
    ],
)
def test_archive_paths_reject_ambiguity(name: str) -> None:
    with pytest.raises(Rejected, match="path_traversal"):
        safe_path(name)


@pytest.mark.parametrize(
    "mode,reason",
    [(stat.S_IFLNK, "symlink"), (stat.S_IFIFO, "special_file"), (stat.S_IFCHR, "special_file")],
)
def test_special_members_are_refused(mode: int, reason: str) -> None:
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        info = zipfile.ZipInfo("data.csv")
        info.external_attr = (mode | 0o600) << 16
        archive.writestr(info, b"outside-target")
    with (
        zipfile.ZipFile(io.BytesIO(raw.getvalue())) as archive,
        pytest.raises(Rejected, match=reason),
    ):
        members(archive)


@pytest.mark.parametrize(
    "names,reason",
    [
        (["Data.csv", "data.csv"], "duplicate_path"),
        (["a.csv", "a.csv/b.txt"], "path_collision"),
        (["nested.zip"], "nested_archive"),
    ],
)
def test_colliding_or_nested_entries_are_refused(names: list[str], reason: str) -> None:
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        for name in names:
            archive.writestr(name, b"x")
    with (
        zipfile.ZipFile(io.BytesIO(raw.getvalue())) as archive,
        pytest.raises(Rejected, match=reason),
    ):
        members(archive)


def test_high_compression_is_rejected_before_extraction() -> None:
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("bomb.csv", b"0" * 1024 * 1024)
    with (
        zipfile.ZipFile(io.BytesIO(raw.getvalue())) as archive,
        pytest.raises(Rejected, match="compression_ratio"),
    ):
        members(archive)


@pytest.mark.parametrize(
    "name,content",
    [("fake.png", b"MZ\0\0not an image"), ("hidden.csv", b"PK\x03\x04hidden archive")],
)
def test_content_mismatch_prevents_acceptance(tmp_path: Path, name: str, content: bytes) -> None:
    source = tmp_path / "input"
    source.write_bytes(content)
    with pytest.raises(Rejected):
        unpack(source, name, tmp_path / "output", tmp_path / "unused-db")


def test_python_is_stored_and_never_imported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input"
    marker = tmp_path / "executed"
    source.write_text(f'from pathlib import Path\nPath({str(marker)!r}).write_text("bad")\n')
    monkeypatch.setattr(
        ingest,
        "scanner",
        lambda *args: {
            "status": "clean",
            "engine": "unit-test stub; real AV tested by ingest-check",
        },
    )
    result = unpack(source, "model.py", tmp_path / "output", tmp_path / "unused-db")
    assert result["files"][0]["stored_only"] and result["files"][0]["path"] == "model.py"
    assert not marker.exists()
    assert (
        tmp_path / "output" / result["files"][0]["sha256"][7:]
    ).read_bytes() == source.read_bytes()


def test_single_upload_with_colon_in_title_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input"
    source.write_text("a,b\n1,2\n")
    monkeypatch.setattr(
        ingest, "scanner", lambda *args: {"status": "clean", "engine": "ClamAV unit-test stub"}
    )
    result = unpack(source, "Nano: New Features.csv", tmp_path / "output", tmp_path / "db")
    path = result["files"][0]["path"]
    assert path == "Nano- New Features.csv"
    IngestManifest.model_validate(result)
    with pytest.raises(Rejected, match="path_traversal"):
        safe_path("Nano: New Features.csv")


@pytest.mark.parametrize(
    "change",
    [
        {"code_policy": "execute"},
        {
            "files": [
                {
                    "path": "../x.py",
                    "sha256": "sha256:" + "0" * 64,
                    "size_bytes": 1,
                    "mime": "text/x-python",
                    "stored_only": True,
                }
            ]
        },
        {"scan": {"status": "clean", "engine": "fake scanner"}},
    ],
)
def test_api_refuses_unsafe_manifests(change: dict[str, object]) -> None:
    body = {
        "version": 1,
        "status": "accepted",
        "code_policy": "stored_only",
        "files": [
            {
                "path": "model.py",
                "sha256": "sha256:" + "0" * 64,
                "size_bytes": 1,
                "mime": "text/x-python",
                "stored_only": True,
            }
        ],
        "scan": {"status": "clean", "engine": "ClamAV test-version"},
        **change,
    }
    with pytest.raises(ValidationError):
        IngestManifest.model_validate(body)


def test_stale_antivirus_definitions_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        __import__("subprocess"),
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="ClamAV 1.4.6/1/Mon Jan 01 00:00:00 2001"),
    )
    with pytest.raises(Rejected, match="scanner_database_stale"):
        ingest.scanner(tmp_path, tmp_path / "database")


@pytest.mark.parametrize(
    ("stdout", "returncode", "reason"),
    [
        (
            "/output/files/paper: Heuristics.Limits.Exceeded.MaxFiles FOUND\n",
            1,
            "scanner_limit_exceeded",
        ),
        (
            "/output/files/paper: Heuristics.Limits.Exceeded.MaxScanSize FOUND\n",
            1,
            "scanner_limit_exceeded",
        ),
        ("/output/files/paper: Win.Test.EICAR_HDB-1 FOUND\n", 1, "malware"),
        (
            "/output/files/paper: Heuristics.Limits.Exceeded.MaxFiles FOUND\n"
            "/output/files/other: Win.Test.EICAR_HDB-1 FOUND\n",
            1,
            "malware",
        ),
        ("", 1, "malware"),
        ("", 2, "scanner_unavailable"),
        ("/output/files/paper: OK\n", 0, None),
    ],
)
def test_scanner_distinguishes_incomplete_scans_from_detections(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stdout: str,
    returncode: int,
    reason: str | None,
) -> None:
    from datetime import UTC, datetime
    from subprocess import CompletedProcess

    commands: list[list[str]] = []

    def run(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        commands.append(command)
        if "--version" in command:
            date = datetime.now(UTC).strftime("%a %b %d %H:%M:%S %Y")
            return CompletedProcess(command, 0, stdout=f"ClamAV 1.4.6/123/{date}", stderr="")
        return CompletedProcess(command, returncode, stdout=stdout, stderr="")

    output = tmp_path / "files"
    output.mkdir()
    monkeypatch.setattr(subprocess, "run", run)
    if reason:
        with pytest.raises(Rejected, match=f"^{reason}$"):
            ingest.scanner(output, tmp_path / "database")
    else:
        assert ingest.scanner(output, tmp_path / "database")["status"] == "clean"
    assert "--max-files=10000" in commands[-1]
    assert "--alert-exceeds-max=yes" in commands[-1]
    assert ingest.MAX_FILES == 200

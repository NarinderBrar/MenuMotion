"""Immutable, content-addressed JSON artifacts for the Phase D pipeline."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.capability_pipeline.contracts import ARTIFACT_SCHEMA, CONTRACT_VERSION


class ArtifactError(RuntimeError):
    """An artifact failed its own integrity contract."""


def canonical_json(payload: object) -> bytes:
    """Serialize deterministically so the same content always has the same hash."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def content_hash(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class ArtifactRecord:
    kind: str
    sha256: str
    path: Path
    size: int

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "sha256": self.sha256,
            "path": str(self.path),
            "bytes": self.size,
        }


class ArtifactStore:
    """Write versioned artifacts once; later writes of equal content are no-ops."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, kind: str, payload: object) -> ArtifactRecord:
        digest = content_hash(canonical_json(payload))
        envelope = {
            "schema": ARTIFACT_SCHEMA,
            "contract_version": CONTRACT_VERSION,
            "kind": kind,
            "sha256": digest,
            "payload": payload,
        }
        data = (
            json.dumps(envelope, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
            + b"\n"
        )
        directory = self.root / kind
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / (digest.removeprefix("sha256:")[:24] + ".json")
        if target.exists():
            existing = target.read_bytes()
            if existing == data:
                return ArtifactRecord(kind, digest, target, len(data))
            raise ArtifactError(f"Artifact hash collision with different content: {target}")
        fd, temporary = tempfile.mkstemp(prefix=".artifact-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return ArtifactRecord(kind, digest, target, len(data))

    def read(self, record_or_path: ArtifactRecord | Path) -> object:
        path = record_or_path.path if isinstance(record_or_path, ArtifactRecord) else record_or_path
        return read_artifact(path)

    def load(self, kind: str, digest: str) -> object | None:
        path = self.root / kind / (digest.removeprefix("sha256:")[:24] + ".json")
        if not path.exists():
            return None
        return read_artifact(path)

    def latest(self, kind: str) -> Path | None:
        directory = self.root / kind
        if not directory.is_dir():
            return None
        files = [path for path in directory.glob("*.json") if path.is_file()]
        if not files:
            return None
        return max(files, key=lambda path: path.stat().st_mtime_ns)


def read_artifact(path: Path) -> object:
    """Load an artifact and verify its schema, digest and kind agreement."""
    try:
        envelope: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ArtifactError(f"Unreadable artifact {path}: {exc}") from exc
    if not isinstance(envelope, dict):
        raise ArtifactError(f"Artifact is not an object: {path}")
    if envelope.get("schema") != ARTIFACT_SCHEMA:
        raise ArtifactError(f"Unsupported artifact schema in {path}")
    if envelope.get("contract_version") != CONTRACT_VERSION:
        raise ArtifactError(f"Unsupported contract version in {path}")
    payload = envelope.get("payload")
    expected = envelope.get("sha256")
    if not isinstance(expected, str) or content_hash(canonical_json(payload)) != expected:
        raise ArtifactError(f"Artifact digest mismatch: {path}")
    if not isinstance(envelope.get("kind"), str):
        raise ArtifactError(f"Artifact kind is missing: {path}")
    return payload


def artifact_payload(path: Path) -> dict[str, Any]:
    payload = read_artifact(path)
    if not isinstance(payload, dict):
        raise ArtifactError(f"Artifact payload is not an object: {path}")
    return payload


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()

"""Independent checks on staged offline media, including provenance and bounded PNG data."""

import base64
import hashlib
import json
import struct
import threading
import zlib
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from menumotion_agent import media_worker
from menumotion_agent.evidence_media import algorithm_hash
from menumotion_agent.main import Client
from menumotion_api.evidence.media import Selection, png_dimensions, validate_result
from pydantic import ValidationError


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png() -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\0\x12\x34\x56"))
        + chunk(b"IEND", b"")
    )


def envelope(source_hash: str = "sha256:" + "a" * 64) -> tuple[dict[str, Any], dict[str, Any]]:
    image = png()
    sha = "sha256:" + hashlib.sha256(image).hexdigest()
    selection = {"sha256": source_hash, "kind": "page", "page": 1, "box": [0.0, 0.0, 1.0, 1.0]}
    spec = {"algorithm_hash": algorithm_hash(), "selections": [selection]}
    report = {
        "version": "evidence-media-v1",
        "algorithm_hash": algorithm_hash(),
        "pillow": "test",
        "prepared": [
            {
                "source_sha256": source_hash,
                "kind": "page",
                "page": 1,
                "box": selection["box"],
                "pixel_box": [0, 0, 1, 1],
                "source_dimensions": [1, 1],
                "dimensions": [1, 1],
                "sha256": sha,
                "size_bytes": len(image),
                "path": "prepared-0.png",
            }
        ],
    }
    return {
        "report": report,
        "blobs": [{"sha256": sha, "data": base64.b64encode(image).decode()}],
    }, spec


def test_bounded_rgb_png_and_media_binding() -> None:
    result, spec = envelope()
    report, blobs = validate_result(json.dumps(result).encode(), spec)
    assert png_dimensions(png()) == [1, 1]
    assert report == result["report"] and list(blobs.values()) == [png()]


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_sha256", "sha256:" + "b" * 64),
        ("page", 2),
        ("box", [0.0, 0.0, 0.5, 1.0]),
        ("dimensions", [1281, 1]),
        ("pixel_box", [0, 0, 0, 1]),
        ("size_bytes", 10),
        ("source_dimensions", [8192, 8192]),
    ],
)
def test_modified_media_provenance_is_rejected(field: str, value: Any) -> None:
    result, spec = envelope()
    result["report"]["prepared"][0][field] = value
    with pytest.raises(ValueError):
        validate_result(json.dumps(result).encode(), spec)


def test_unexpected_blob_stale_algorithm_and_hash_mismatch_are_rejected() -> None:
    result, spec = envelope()
    result["blobs"].append(result["blobs"][0])
    with pytest.raises(ValueError):
        validate_result(json.dumps(result).encode(), spec)
    result, spec = envelope()
    result["report"]["algorithm_hash"] = "sha256:" + "b" * 64
    with pytest.raises(ValueError):
        validate_result(json.dumps(result).encode(), spec)
    result, spec = envelope()
    result["blobs"][0]["sha256"] = "sha256:" + "b" * 64
    with pytest.raises(ValueError):
        validate_result(json.dumps(result).encode(), spec)


def test_png_metadata_trailing_bytes_crc_and_inflate_excess_fail() -> None:
    valid = png()
    prefix = valid[:33]
    cases = [
        valid + b"trailing",
        valid[:-1],
        valid[:40] + b"bad" + valid[43:],
        prefix + chunk(b"eXIf", b"secret") + valid[33:],
        prefix + chunk(b"IDAT", zlib.compress(b"x" * 100000)) + chunk(b"IEND", b""),
    ]
    for raw in cases:
        with pytest.raises(ValueError):
            png_dimensions(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"box": [True, 0.0, 1.0, 1.0]},
        {"box": [0.0, 0.0, float("nan"), 1.0]},
        {"box": [0.5, 0.0, 0.1, 1.0]},
        {"page": None},
        {"kind": "figure", "page": 1},
    ],
)
def test_invalid_selection_controls(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Selection.model_validate({"source_id": uuid4(), "kind": "page", "page": 1, **change})


def test_offline_helper_receives_no_transfer_capabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, spec = envelope()
    image = png()
    sha = result["blobs"][0]["sha256"]
    seen = []

    class LocalClient(Client):
        def __init__(self) -> None:
            pass

        def post(
            self, path: str, body: dict[str, object] | None = None, token: str | None = None
        ) -> Any:
            return {
                "sources": [
                    {
                        **spec["selections"][0],
                        "source_id": "source",
                        "input_url": "sensitive-signed-get",
                        "size_bytes": 4,
                    }
                ],
                "upload_url": "sensitive-signed-put",
            }

        def download_file(self, url: str, path: Path, size: int, sha256: str) -> None:
            path.write_bytes(b"data")

        def upload_file(self, url: str, path: Path) -> None:
            assert json.loads(path.read_text())["report"] == result["report"]

    def run(source: Path, output: Path, *args: Any, **kwargs: Any) -> dict[str, Any]:
        request = json.loads((source / "request.json").read_text())
        assert request == {"selections": spec["selections"]}
        seen.append(request)
        files = output / "files"
        files.mkdir()
        report = json.dumps(result["report"]).encode()
        report_sha = "sha256:" + hashlib.sha256(report).hexdigest()
        (files / report_sha[7:]).write_bytes(report)
        (files / sha[7:]).write_bytes(image)
        return {
            "status": "accepted",
            "files": [{"path": "media-report.json", "sha256": report_sha}],
        }

    monkeypatch.setattr(media_worker, "run_ingest", run)
    media_worker.execute_media(
        LocalClient(), {"id": "job", "token": "attempt-token"}, threading.Event()
    )
    assert len(seen) == 1

"""Two offline gVisor media preparations plus invalid selection controls."""

import hashlib
import json
import shutil
import struct
import tempfile
import threading
import zlib
from pathlib import Path
from typing import Any

from menumotion_agent.ingest_runner import run_ingest

from scripts.check_local_parsing import one_page_pdf


def synthetic_png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    raw = b"".join(
        b"\0" + bytes(value for x in range(64) for value in (x * 4, y * 8, 90)) for y in range(32)
    )
    marker = b"PRIVATE-MEDIA-METADATA\0"
    exif = (
        b"II*\0\x08\0\0\0"
        + struct.pack("<H", 1)
        + struct.pack("<HHII", 0x010E, 2, len(marker), 26)
        + b"\0\0\0\0"
        + marker
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 32, 8, 2, 0, 0, 0))
        + chunk(b"eXIf", exif)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def main() -> None:
    evidence = Path(".cache/evidence/media")
    evidence.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"status": "failed"}
    with tempfile.TemporaryDirectory(prefix="menumotion-evidence-media-") as directory:
        root = Path(directory)
        source = root / "input"
        source.mkdir()
        hashes = []
        for content in (synthetic_png(), one_page_pdf()):
            digest = hashlib.sha256(content).hexdigest()
            (source / digest).write_bytes(content)
            hashes.append("sha256:" + digest)
        selections: list[dict[str, Any]] = [
            {"sha256": hashes[0], "kind": "figure", "box": [0.25, 0.25, 0.75, 0.75]},
            {"sha256": hashes[1], "kind": "page", "page": 1},
        ]
        reports = []
        for attempt in range(2):
            (source / "request.json").write_text(json.dumps({"selections": selections}))
            output = root / f"output-{attempt}"
            output.mkdir()
            result = run_ingest(
                source,
                output,
                lambda: None,
                threading.Event(),
                image="menumotion-evidence-media:local",
                memory="4g",
                timeout_seconds=190,
            )
            assert result["status"] == "accepted", result
            manifest = next(item for item in result["files"] if item["path"] == "media-report.json")
            report = json.loads((output / "files" / manifest["sha256"][7:]).read_text())
            assert report["prepared"][0]["dimensions"] == [32, 16]
            assert all(max(item["dimensions"]) <= 1280 for item in report["prepared"])
            for item in report["prepared"]:
                body = (output / "files" / item["sha256"][7:]).read_bytes()
                assert "sha256:" + hashlib.sha256(body).hexdigest() == item["sha256"]
                assert list(struct.unpack(">II", body[16:24])) == item["dimensions"]
                assert b"PRIVATE-MEDIA-METADATA" not in body
                shutil.copyfile(output / "files" / item["sha256"][7:], evidence / item["path"])
            reports.append(report)
            (evidence / f"isolation-{attempt}.json").write_text(
                (output / "isolation.json").read_text()
            )
        assert reports[0] == reports[1], "Repeated prepared images differed"
        controls: list[str] = []
        for selection in [
            {**selections[0], "box": [0, 0, 2, 1]},
            {"sha256": "../../etc/passwd", "kind": "figure"},
            {"sha256": hashes[1], "kind": "page", "page": 2},
        ]:
            (source / "request.json").write_text(json.dumps({"selections": [selection]}))
            output = root / f"reject-{len(controls)}"
            output.mkdir()
            result = run_ingest(
                source,
                output,
                lambda: None,
                threading.Event(),
                image="menumotion-evidence-media:local",
                memory="4g",
                timeout_seconds=190,
            )
            assert result["status"] == "rejected", result
            controls.append(result["error_type"])
        summary = {
            "status": "passed",
            "repeated_runs_match": True,
            "source_metadata_removed": True,
            "prepared": reports[0]["prepared"],
            "rejection_controls": controls,
            "provider_calls": False,
        }
    (evidence / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()

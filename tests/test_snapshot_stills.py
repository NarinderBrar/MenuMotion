"""Tests for snapshotting preview stills and lab thumbnails."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from scripts import snapshot_stills

PROJECT = "11111111-1111-1111-1111-111111111111"
API = "http://127.0.0.1:8000"
PNG = b"\x89PNG\r\n\x1a\n" + b"image-bytes"
LAB_CHAPTER = "22222222-2222-2222-2222-222222222222"


def _json_response(value: object) -> bytes:
    return json.dumps(value).encode()


class FakeOpener:
    def __init__(self, responses: dict[str, object]) -> None:
        self.responses = responses
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> io.BytesIO:
        self.requests.append(request)
        value = self.responses[request.full_url]
        if isinstance(value, Exception):
            raise value
        if isinstance(value, bytes):
            return io.BytesIO(value)
        raise AssertionError(f"unexpected response type for {request.full_url}")


def _previews_url() -> str:
    return f"{API}/v1/projects/{PROJECT}/previews"


def _lab_url() -> str:
    return f"{API}/v1/projects/{PROJECT}/lab-previews"


def test_saves_rendered_stills_and_thumbnails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    still_url = f"/v1/projects/{PROJECT}/previews/stills/a1"
    chapter_url = f"{_lab_url()}/{LAB_CHAPTER}/image"
    opener = FakeOpener(
        {
            _previews_url(): _json_response(
                {
                    "previews": [
                        {
                            "scene_id": "s1",
                            "content_hash": "sha256:abc",
                            "status": "rendered",
                            "artifact_url": still_url,
                        }
                    ]
                }
            ),
            f"{API}{still_url}": PNG,
            _lab_url(): _json_response(
                {
                    "chapters": [
                        {
                            "chapter_id": "l1",
                            "content_hash": "sha256:def",
                            "status": "rendered",
                            "artifact_id": LAB_CHAPTER,
                        }
                    ]
                }
            ),
            chapter_url: PNG,
        }
    )

    out = tmp_path / "stills"
    result = snapshot_stills.snapshot(API, PROJECT, out, opener)

    assert result == 0
    assert (out / "scene-s1.png").read_bytes() == PNG
    assert (out / "chapter-l1.png").read_bytes() == PNG
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["project"] == PROJECT
    assert manifest["files"]["scene-s1.png"]["content_hash"] == "sha256:abc"
    assert manifest["files"]["scene-s1.png"]["sha256"] == (
        "sha256:" + hashlib.sha256(PNG).hexdigest()
    )
    assert manifest["files"]["chapter-l1.png"]["content_hash"] == "sha256:def"
    assert manifest["skipped"] == []
    assert all(request.headers["X-menumotion-local-request"] == "1" for request in opener.requests)
    captured = capsys.readouterr()
    assert "saved scene-s1.png" in captured.out
    assert "saved 2 file(s), skipped 0" in captured.out


def test_skips_bad_items_and_reports_them(tmp_path: Path) -> None:
    oversized = PNG + b"x" * (4 * 1024 * 1024)
    opener = FakeOpener(
        {
            _previews_url(): _json_response(
                {
                    "previews": [
                        {
                            "scene_id": "pending",
                            "content_hash": "h",
                            "status": "pending",
                            "artifact_url": None,
                        },
                        {
                            "scene_id": "../escape",
                            "content_hash": "h",
                            "status": "rendered",
                            "artifact_url": "/escape",
                        },
                        {
                            "scene_id": "notpng",
                            "content_hash": "h",
                            "status": "rendered",
                            "artifact_url": "/notpng",
                        },
                        {
                            "scene_id": "huge",
                            "content_hash": "h",
                            "status": "rendered",
                            "artifact_url": "/huge",
                        },
                        {
                            "scene_id": "noartifact",
                            "content_hash": "h",
                            "status": "rendered",
                            "artifact_url": None,
                        },
                    ]
                }
            ),
            f"{API}/notpng": b"not-a-png",
            f"{API}/huge": oversized,
            _lab_url(): _json_response(
                {
                    "chapters": [
                        {
                            "chapter_id": "a/b",
                            "content_hash": "h",
                            "status": "rendered",
                            "artifact_id": LAB_CHAPTER,
                        }
                    ]
                }
            ),
        }
    )

    out = tmp_path / "stills"
    result = snapshot_stills.snapshot(API, PROJECT, out, opener)

    assert result == 1
    assert not (out / "scene-notpng.png").exists()
    assert not (out / "scene-huge.png").exists()
    assert not any(child.is_dir() for child in out.iterdir())
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["files"] == {}
    reasons = "\n".join(manifest["skipped"])
    assert "status 'pending'" in reasons
    assert "unsafe id" in reasons
    assert "not a PNG" in reasons
    assert "larger than" in reasons
    assert "missing artifact" in reasons


def test_refuses_non_empty_folder_without_force(tmp_path: Path) -> None:
    out = tmp_path / "stills"
    out.mkdir()
    keep = out / "keep.txt"
    keep.write_text("keep")
    opener = FakeOpener({})

    result = snapshot_stills.snapshot(API, PROJECT, out, opener)

    assert result == 2
    assert keep.read_text() == "keep"
    assert not (out / "manifest.json").exists()
    assert opener.requests == []


def test_force_writes_into_non_empty_folder(tmp_path: Path) -> None:
    out = tmp_path / "stills"
    out.mkdir()
    (out / "keep.txt").write_text("keep")
    opener = FakeOpener(
        {
            _previews_url(): _json_response({"previews": []}),
            _lab_url(): _json_response({"chapters": []}),
        }
    )

    result = snapshot_stills.snapshot(API, PROJECT, out, opener, force=True)

    assert result == 1
    assert (out / "keep.txt").read_text() == "keep"
    assert (out / "manifest.json").exists()


def test_lab_404_skips_thumbnails(tmp_path: Path) -> None:
    still_url = f"/v1/projects/{PROJECT}/previews/stills/a1"
    not_found = urllib.error.HTTPError(_lab_url(), 404, "Not Found", Message(), io.BytesIO(b""))
    opener = FakeOpener(
        {
            _previews_url(): _json_response(
                {
                    "previews": [
                        {
                            "scene_id": "s1",
                            "content_hash": "sha256:abc",
                            "status": "rendered",
                            "artifact_url": still_url,
                        }
                    ]
                }
            ),
            f"{API}{still_url}": PNG,
            _lab_url(): not_found,
        }
    )

    out = tmp_path / "stills"
    result = snapshot_stills.snapshot(API, PROJECT, out, opener)

    assert result == 0
    assert (out / "scene-s1.png").exists()
    assert not list(out.glob("chapter-*.png"))


def test_empty_project_returns_one_and_writes_manifest(tmp_path: Path) -> None:
    opener = FakeOpener(
        {
            _previews_url(): _json_response({"previews": []}),
            _lab_url(): _json_response({"chapters": []}),
        }
    )

    out = tmp_path / "stills"
    result = snapshot_stills.snapshot(API, PROJECT, out, opener)

    assert result == 1
    manifest: Any = json.loads((out / "manifest.json").read_text())
    assert manifest["files"] == {}
    assert manifest["skipped"] == []


def test_project_and_api_validation() -> None:
    assert snapshot_stills.project_uuid(PROJECT) == PROJECT
    with pytest.raises(argparse.ArgumentTypeError):
        snapshot_stills.project_uuid("not-a-uuid")

    assert snapshot_stills.api_url("http://localhost:9000/") == "http://localhost:9000"
    for bad in ("https://127.0.0.1:8000", "http://example.com:8000", "http://localhost"):
        with pytest.raises(argparse.ArgumentTypeError):
            snapshot_stills.api_url(bad)


def test_parse_args_requires_project_and_out() -> None:
    args = snapshot_stills.parse_args(["--project", PROJECT, "--out", "/tmp/stills"])
    assert args.project == PROJECT
    assert args.out == Path("/tmp/stills")
    assert args.force is False
    with pytest.raises(SystemExit):
        snapshot_stills.parse_args(["--project", PROJECT])

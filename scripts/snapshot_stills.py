"""Snapshot a project's current preview stills and lab thumbnails as a baseline."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

DEFAULT_API = "http://127.0.0.1:8000"
LOCAL_HEADERS = {"X-MenuMotion-Local-Request": "1"}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_PNG_BYTES = 4 * 1024 * 1024
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


def project_uuid(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError as error:
        raise argparse.ArgumentTypeError("--project must be a UUID") from error


def api_url(value: str) -> str:
    try:
        parsed = urllib.parse.urlparse(value)
        port = parsed.port
    except ValueError as error:
        raise argparse.ArgumentTypeError("--api must be a local HTTP URL") from error
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise argparse.ArgumentTypeError(
            "--api must be http://127.0.0.1:<port> or http://localhost:<port>"
        )
    if parsed.username is not None or parsed.password is not None:
        raise argparse.ArgumentTypeError("--api must not include credentials")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise argparse.ArgumentTypeError("--api must not include a path, query, or fragment")
    if port is None:
        raise argparse.ArgumentTypeError("--api must include a port")
    return f"http://{parsed.hostname}:{port}"


def safe_id(value: object) -> str | None:
    if isinstance(value, str) and ID_PATTERN.fullmatch(value):
        return value
    return None


def _request(url: str, opener: Callable[..., Any]) -> bytes:
    request = urllib.request.Request(url, headers=LOCAL_HEADERS, method="GET")
    with opener(request, timeout=30) as response:
        data: bytes = response.read()
    return data


def _json_request(url: str, opener: Callable[..., Any]) -> Any:
    return json.loads(_request(url, opener))


def _items(payload: Any, key: str) -> list[Any]:
    if isinstance(payload, dict):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    return []


def _content_hash(item: dict[str, Any]) -> str:
    value = item.get("content_hash")
    return value if isinstance(value, str) else ""


def _png_problem(data: bytes) -> str | None:
    if len(data) > MAX_PNG_BYTES:
        return f"larger than {MAX_PNG_BYTES} bytes"
    if not data.startswith(PNG_SIGNATURE):
        return "not a PNG"
    return None


def _save(
    out: Path,
    filename: str,
    data: bytes,
    content_hash: str,
    files: dict[str, dict[str, str]],
) -> None:
    (out / filename).write_bytes(data)
    files[filename] = {
        "content_hash": content_hash,
        "sha256": f"sha256:{hashlib.sha256(data).hexdigest()}",
    }
    print(f"saved {filename} ({len(data)} bytes)")


def _download(
    out: Path,
    filename: str,
    url: str,
    content_hash: str,
    opener: Callable[..., Any],
    files: dict[str, dict[str, str]],
    skipped: list[str],
) -> None:
    try:
        data = _request(url, opener)
    except OSError as error:
        skipped.append(f"{filename}: download failed ({type(error).__name__})")
        return
    problem = _png_problem(data)
    if problem is not None:
        skipped.append(f"{filename}: {problem}")
        return
    _save(out, filename, data, content_hash, files)


def _snapshot_stills(
    api: str,
    project: str,
    out: Path,
    opener: Callable[..., Any],
    files: dict[str, dict[str, str]],
    skipped: list[str],
) -> None:
    payload = _json_request(f"{api}/v1/projects/{project}/previews", opener)
    for item in _items(payload, "previews"):
        if not isinstance(item, dict):
            skipped.append("preview: not an object")
            continue
        scene = safe_id(item.get("scene_id"))
        if scene is None:
            skipped.append(f"scene: unsafe id {item.get('scene_id')!r}")
            continue
        filename = f"scene-{scene}.png"
        status = item.get("status")
        if status != "rendered":
            skipped.append(f"{filename}: status {status!r}")
            continue
        artifact = item.get("artifact_url")
        if (
            not isinstance(artifact, str)
            or not artifact.startswith("/")
            or artifact.startswith("//")
        ):
            skipped.append(f"{filename}: missing artifact")
            continue
        _download(
            out,
            filename,
            f"{api}{artifact}",
            _content_hash(item),
            opener,
            files,
            skipped,
        )


def _snapshot_chapters(
    api: str,
    project: str,
    out: Path,
    opener: Callable[..., Any],
    files: dict[str, dict[str, str]],
    skipped: list[str],
) -> None:
    try:
        payload = _json_request(f"{api}/v1/projects/{project}/lab-previews", opener)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return
        raise
    for item in _items(payload, "chapters"):
        if not isinstance(item, dict):
            skipped.append("chapter: not an object")
            continue
        chapter = safe_id(item.get("chapter_id"))
        if chapter is None:
            skipped.append(f"chapter: unsafe id {item.get('chapter_id')!r}")
            continue
        filename = f"chapter-{chapter}.png"
        status = item.get("status")
        if status != "rendered":
            skipped.append(f"{filename}: status {status!r}")
            continue
        artifact = safe_id(item.get("artifact_id"))
        if artifact is None:
            skipped.append(f"{filename}: missing artifact")
            continue
        url = f"{api}/v1/projects/{project}/lab-previews/{artifact}/image"
        _download(out, filename, url, _content_hash(item), opener, files, skipped)


def snapshot(
    api: str,
    project: str,
    out: Path,
    opener: Callable[..., Any] = urllib.request.urlopen,
    *,
    force: bool = False,
) -> int:
    if out.exists() and not out.is_dir():
        print(f"{out} is not a folder", file=sys.stderr)
        return 2
    if out.exists() and not force and any(out.iterdir()):
        print(f"{out} is not empty; pass --force to overwrite", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)

    files: dict[str, dict[str, str]] = {}
    skipped: list[str] = []
    _snapshot_stills(api, project, out, opener, files, skipped)
    _snapshot_chapters(api, project, out, opener, files, skipped)

    manifest = {"project": project, "files": files, "skipped": skipped}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for reason in skipped:
        print(f"skipped {reason}", file=sys.stderr)
    print(f"saved {len(files)} file(s), skipped {len(skipped)}")
    return 0 if files else 1


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Snapshot a project's preview stills and lab thumbnails."
    )
    parser.add_argument("--project", required=True, type=project_uuid)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--api", type=api_url, default=DEFAULT_API)
    parser.add_argument("--force", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return snapshot(args.api, args.project, args.out, force=args.force)
    except OSError as error:
        print(f"snapshot failed: {type(error).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

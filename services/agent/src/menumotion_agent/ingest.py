"""Bounded archive handling inside the ingest sandbox. Uploaded code is only data."""

import hashlib
import json
import stat
import subprocess
import time
import unicodedata
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

MAX_ARCHIVE = 250 * 1024 * 1024
MAX_EXPANDED = 1024 * 1024 * 1024
MAX_FILES = 200
# ClamAV counts embedded document objects too, separately from uploaded files.
MAX_SCAN_OBJECTS = 10_000
MAX_RATIO = 100
TEXT_TYPES = {
    ".csv": "text/csv",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".py": "text/x-python",
}
BINARY_TYPES = {
    ".pdf": {"application/pdf"},
    ".png": {"image/png"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".wav": {"audio/x-wav", "audio/vnd.wave", "audio/wav"},
}


class Rejected(Exception):
    pass


def safe_path(name: str) -> str:
    normalized = unicodedata.normalize("NFC", name)
    path = PurePosixPath(normalized)
    if (
        not normalized
        or len(normalized) > 500
        or "\\" in normalized
        or ":" in normalized
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in normalized.rstrip("/").split("/"))
        or any(unicodedata.category(char).startswith("C") for char in normalized)
    ):
        raise Rejected("path_traversal")
    return normalized.rstrip("/")


def single_name(filename: str) -> str:
    """A single upload's display name, which the API already limited to a plain filename.

    Colons are normal in paper titles ("Nanotechnology: The New Features.pdf") but
    `safe_path` refuses them, so they become hyphens here. Archive members keep the
    strict rule. Files are stored by hash, so the name is only a label.
    """
    return filename.replace(":", "-")


def members(archive: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, str]]:
    infos = archive.infolist()
    if len(infos) > MAX_FILES * 2:
        raise Rejected("file_count")
    names: set[str] = set()
    result: list[tuple[zipfile.ZipInfo, str]] = []
    expanded = 0
    for entry in infos:
        name = safe_path(entry.filename)
        folded = name.casefold()
        if folded in names:
            raise Rejected("duplicate_path")
        names.add(folded)
        mode = entry.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise Rejected("symlink")
        if stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}:
            raise Rejected("special_file")
        if entry.flag_bits & 1:
            raise Rejected("encrypted_entry")
        if entry.is_dir():
            if entry.file_size != 0:
                raise Rejected("invalid_archive")
            continue
        if entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
            raise Rejected("unsupported_compression")
        if PurePosixPath(name).suffix.lower() in {
            ".zip",
            ".tar",
            ".gz",
            ".bz2",
            ".xz",
            ".7z",
            ".rar",
        }:
            raise Rejected("nested_archive")
        if (
            entry.file_size > MAX_ARCHIVE
            or entry.file_size / max(1, entry.compress_size) > MAX_RATIO
        ):
            raise Rejected("compression_ratio")
        expanded += entry.file_size
        if expanded > MAX_EXPANDED or len(result) >= MAX_FILES:
            raise Rejected("expanded_limit")
        result.append((entry, name))
    files = {name.casefold() for _, name in result}
    for name in names:
        if any(
            str(parent) in files for parent in PurePosixPath(name).parents if str(parent) != "."
        ):
            raise Rejected("path_collision")
    if not result:
        raise Rejected("empty_archive")
    return result


def classify(path: Path, name: str) -> str:
    extension = PurePosixPath(name).suffix.lower()
    with path.open("rb") as source:
        prefix = source.read(16)
    if prefix.startswith((b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b", b"Rar!", b"7z\xbc\xaf")):
        raise Rejected("nested_archive")
    mime = subprocess.run(
        ["file", "--brief", "--mime-type", "--", str(path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    ).stdout.strip()
    if extension in TEXT_TYPES:
        if mime not in {
            "text/plain",
            "text/x-script.python",
            "text/x-python",
            "text/csv",
            "inode/x-empty",
        }:
            raise Rejected("signature_mismatch")
        try:
            with path.open(encoding="utf-8-sig") as source:
                while chunk := source.read(65536):
                    if "\x00" in chunk:
                        raise Rejected("signature_mismatch")
        except UnicodeError as exc:
            raise Rejected("invalid_text") from exc
        if extension == ".csv" and path.stat().st_size > 50 * 1024 * 1024:
            raise Rejected("csv_limit")
        return TEXT_TYPES[extension]
    if mime not in BINARY_TYPES.get(extension, set()):
        raise Rejected("signature_mismatch")
    if extension == ".pdf":
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=10)
        pages = next(
            (
                line.partition(":")[2].strip()
                for line in info.stdout.splitlines()
                if line.startswith("Pages:")
            ),
            None,
        )
        if info.returncode != 0 or pages is None or not pages.isdecimal():
            raise Rejected("invalid_pdf")
        if int(pages) > 100:
            raise Rejected("pdf_page_limit")
    return mime


def scanner(output: Path, database: Path) -> dict[str, str]:
    version = subprocess.run(
        ["clamscan", "--database=" + str(database), "--version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout.strip()
    try:
        updated = datetime.strptime(version.rsplit("/", 1)[1], "%a %b %d %H:%M:%S %Y").replace(
            tzinfo=UTC
        )
        age = datetime.now(UTC) - updated
        if age > timedelta(days=7) or age < -timedelta(days=1):
            raise Rejected("scanner_database_stale")
    except (ValueError, IndexError) as exc:
        raise Rejected("scanner_database_unknown") from exc
    result = subprocess.run(
        [
            "clamscan",
            "--database=" + str(database),
            "--recursive",
            "--no-summary",
            "--alert-exceeds-max=yes",
            f"--max-files={MAX_SCAN_OBJECTS}",
            "--max-filesize=250M",
            "--max-scansize=1024M",
            "--max-recursion=16",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    (output.parent / "scan-status.json").write_text(
        json.dumps(
            {
                "returncode": result.returncode,
                "stdout": result.stdout[-4096:],
                "stderr": result.stderr[-1000:],
            }
        )
    )
    if result.returncode == 1:
        findings = [
            line.rpartition(": ")[2].removesuffix(" FOUND")
            for line in result.stdout.splitlines()
            if line.endswith(" FOUND")
        ]
        if findings and all(name.startswith("Heuristics.Limits.Exceeded.") for name in findings):
            raise Rejected("scanner_limit_exceeded")
        raise Rejected("malware")
    if result.returncode != 0:
        raise Rejected("scanner_unavailable")
    return {"engine": version, "status": "clean"}


def unpack(source: Path, filename: str, output: Path, database: Path) -> dict[str, Any]:
    output.mkdir(exist_ok=False)
    if source.stat().st_size > MAX_ARCHIVE:
        raise Rejected("archive_limit")
    files: list[dict[str, Any]] = []
    total = 0

    def copy_file(stream: Any, name: str, declared: int) -> None:
        nonlocal total
        temporary = output / f"part-{len(files)}"
        digest, size = hashlib.sha256(), 0
        with temporary.open("xb") as target:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                total += len(chunk)
                if size > declared or total > MAX_EXPANDED:
                    raise Rejected("expanded_limit")
                digest.update(chunk)
                target.write(chunk)
        if size != declared:
            raise Rejected("size_mismatch")
        mime = classify(temporary, name)
        sha = digest.hexdigest()
        destination = output / sha
        if destination.exists():
            temporary.unlink()
        else:
            temporary.rename(destination)
        files.append(
            {
                "path": name,
                "sha256": "sha256:" + sha,
                "size_bytes": size,
                "mime": mime,
                "stored_only": PurePosixPath(name).suffix.lower() == ".py",
            }
        )

    try:
        if PurePosixPath(filename).suffix.lower() == ".zip":
            with zipfile.ZipFile(source) as archive:
                for entry, name in members(archive):
                    with archive.open(entry) as stream:
                        copy_file(stream, name, entry.file_size)
        else:
            with source.open("rb") as stream:
                copy_file(stream, safe_path(single_name(filename)), source.stat().st_size)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise Rejected("invalid_archive") from exc
    scan = scanner(output, database)
    return {
        "version": 1,
        "status": "accepted",
        "files": files,
        "scan": scan,
        "code_policy": "stored_only",
    }


def main() -> None:
    # Exactly one trusted request file supplies the original display filename.
    request = json.loads(Path("/input/request.json").read_text())
    result_path = Path("/output/result.json")
    try:
        result = unpack(
            Path("/input/payload"), request["filename"], Path("/output/files"), Path("/opt/clamdb")
        )
    except Rejected as exc:
        result = {"version": 1, "status": "rejected", "reason": str(exc)}
    except Exception:
        result = {"version": 1, "status": "rejected", "reason": "ingest_failed"}
    result_path.write_text(json.dumps(result, sort_keys=True))
    print(json.dumps({"status": result["status"], "reason": result.get("reason")}), flush=True)
    # Keep tmpfs output alive until the trusted host copies its bounded files.
    deadline = time.monotonic() + 30
    while not Path("/output/host_ack").exists() and time.monotonic() < deadline:
        time.sleep(0.1)


if __name__ == "__main__":
    main()

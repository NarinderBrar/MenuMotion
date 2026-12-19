"""Golden-fixture packaging boundary; production safe ingest is a separate task."""

import hashlib
import json
import stat
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = {"manuscript.pdf", "instructions.md", "references.md"}


def validate_name(name):
    path = PurePosixPath(name)
    forbidden = ("expected", "storyboard", "voiceover", "manifest", "claims", "reference_values")
    if path.stem.lower().startswith(forbidden):
        raise ValueError(f"Unsupported or answer-bearing upload path: {name}")
    valid = name in ROOT_FILES or (
        len(path.parts) == 2
        and ((path.parts[0] == "data" and path.suffix == ".csv")
             or (path.parts[0] == "figures" and path.suffix in {".png", ".jpg", ".jpeg"}))
    )
    if not valid or path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ValueError(f"Unsupported or answer-bearing upload path: {name}")


def package_files(root=ROOT):
    package = root / "package"
    files = sorted(path for path in package.rglob("*") if path.is_file() or path.is_symlink())
    for path in files:
        if path.is_symlink():
            raise ValueError("Symlinks are not allowed in the golden package")
        validate_name(path.relative_to(package).as_posix())
    names = {path.relative_to(package).as_posix() for path in files}
    if not ROOT_FILES <= names:
        raise ValueError("Golden package requires one PDF, instructions and references")
    return files


def build_upload(root=ROOT):
    package = root / "package"
    files = package_files(root)
    hashes = {path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in files}
    (root / "manifest.json").write_text(
        json.dumps({"algorithm": "sha256", "files": hashes}, indent=2) + "\n"
    )
    with zipfile.ZipFile(root / "janus-feedback-upload.zip", "w") as archive:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(package).as_posix(), (2026, 11, 9, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes(), compresslevel=9)
    verify_upload(root)


def verify_upload(root=ROOT):
    package = root / "package"
    files = package_files(root)
    expected = {path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in files}
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest != {"algorithm": "sha256", "files": expected}:
        raise ValueError("Golden package manifest is stale")
    with zipfile.ZipFile(root / "janus-feedback-upload.zip") as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != set(expected):
            raise ValueError("ZIP membership differs from the golden package")
        for info in archive.infolist():
            validate_name(info.filename)
            if stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1:
                raise ValueError("ZIP must contain regular, unencrypted files")
            if hashlib.sha256(archive.read(info)).hexdigest() != expected[info.filename]:
                raise ValueError(f"ZIP payload differs from the manifest: {info.filename}")


def build_complete(root=ROOT):
    with zipfile.ZipFile(root / "janus-feedback-complete.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix != ".zip" and "__pycache__" not in path.parts:
                archive.write(path, path.relative_to(root))


if __name__ == "__main__":
    build_upload()
    print("Golden upload rebuilt without editorial answers or unsupported file types.")

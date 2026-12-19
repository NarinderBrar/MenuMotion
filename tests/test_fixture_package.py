import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

FIXTURE = Path("evals/fixtures/janus-feedback")


@pytest.fixture
def packaging() -> ModuleType:
    specification = importlib.util.spec_from_file_location(
        "fixture_packaging", FIXTURE / "src/package_fixture.py"
    )
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def minimal_package(root: Path) -> None:
    package = root / "package"
    package.mkdir()
    (package / "manuscript.pdf").write_bytes(b"%PDF-1.4\npackaging-test")
    (package / "instructions.md").write_text("# Video instructions\n\n# Lab instructions\n")
    (package / "references.md").write_text("# Background references\n")


def test_committed_golden_zip_excludes_editorial_answers(packaging: ModuleType) -> None:
    packaging.verify_upload()
    with zipfile.ZipFile(FIXTURE / "janus-feedback-upload.zip") as archive:
        names = archive.namelist()
    assert len(names) == 20
    assert sum(name.endswith(".pdf") for name in names) == 1
    assert not any(
        name.endswith(".json") or "voiceover" in name or "storyboard" in name for name in names
    )
    assert (FIXTURE / "editorial/storyboard.json").is_file()
    assert (FIXTURE / "src/manuscript.md").is_file()
    instructions = (FIXTURE / "package/instructions.md").read_text()
    assert "## Video instructions" in instructions and "## Lab instructions" in instructions


@pytest.mark.parametrize(
    "name",
    [
        "storyboard.json",
        "voiceover_script.md",
        "manifest.json",
        "manuscript.md",
        "truth/claims.json",
        "data/expected_storyboard.csv",
        "../escape.csv",
        "second.pdf",
    ],
)
def test_answer_bearing_or_unsupported_file_is_rejected(
    packaging: ModuleType, tmp_path: Path, name: str
) -> None:
    minimal_package(tmp_path)
    target = tmp_path / "package" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("not an input")
    if ".." in name:
        with pytest.raises(ValueError, match="Unsupported"):
            packaging.validate_name(name)
    else:
        with pytest.raises(ValueError, match="Unsupported"):
            packaging.build_upload(tmp_path)


def test_zip_payload_change_is_rejected(packaging: ModuleType, tmp_path: Path) -> None:
    minimal_package(tmp_path)
    packaging.build_upload(tmp_path)
    path = tmp_path / "janus-feedback-upload.zip"
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    files["instructions.md"] = b"changed after manifest creation"
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    with pytest.raises(ValueError, match="payload differs"):
        packaging.verify_upload(tmp_path)


def test_package_changed_without_rebuilding_is_rejected(
    packaging: ModuleType, tmp_path: Path
) -> None:
    minimal_package(tmp_path)
    packaging.build_upload(tmp_path)
    (tmp_path / "package/instructions.md").write_text("changed after packaging")
    with pytest.raises(ValueError, match="manifest is stale"):
        packaging.verify_upload(tmp_path)


def test_upload_zip_is_reproducible(packaging: ModuleType, tmp_path: Path) -> None:
    minimal_package(tmp_path)
    packaging.build_upload(tmp_path)
    path = tmp_path / "janus-feedback-upload.zip"
    initial = hashlib.sha256(path.read_bytes()).hexdigest()
    packaging.build_upload(tmp_path)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == initial


def test_symlink_is_rejected(packaging: ModuleType, tmp_path: Path) -> None:
    minimal_package(tmp_path)
    (tmp_path / "package/alias.pdf").symlink_to("manuscript.pdf")
    with pytest.raises(ValueError, match="Symlinks"):
        packaging.build_upload(tmp_path)


def test_contract_pdf_anchor_matches_actual_fixture() -> None:
    project = json.loads(Path("packages/spec-types/fixtures/project-v1.json").read_text())
    expected = (
        "sha256:" + hashlib.sha256((FIXTURE / "package/manuscript.pdf").read_bytes()).hexdigest()
    )
    assert project["evidence"]["items"][0]["source"]["artifact_hash"] == expected

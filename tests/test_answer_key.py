import importlib.util
import json
import shutil
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

FIXTURE = Path("evals/fixtures/janus-feedback")


@pytest.fixture
def answer_key() -> ModuleType:
    specification = importlib.util.spec_from_file_location(
        "fixture_answer_key", FIXTURE / "src/answer_key.py"
    )
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


@pytest.fixture
def key_copy(tmp_path: Path) -> Path:
    for name in ["package", "truth", "src"]:
        shutil.copytree(FIXTURE / name, tmp_path / name)
    shutil.copyfile(FIXTURE / "manifest.json", tmp_path / "manifest.json")
    return tmp_path


def test_golden_key_reports_recorded_domain_review_status(answer_key: ModuleType) -> None:
    review = json.loads((FIXTURE / "truth/review.json").read_text())
    assert answer_key.verify_key() == review["status"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("page", 2), ("quote", "This quotation is invented."), ("expected_label", "recorded_data")],
)
def test_false_claim_anchor_or_label_is_rejected(
    answer_key: ModuleType, key_copy: Path, field: str, value: Any
) -> None:
    path = key_copy / "truth/claims.json"
    claims = json.loads(path.read_text())
    claims[0][field] = value
    path.write_text(json.dumps(claims))
    with pytest.raises(AssertionError, match="c01"):
        answer_key.verify_key(key_copy)


def test_numeric_reference_drift_is_rejected(answer_key: ModuleType, key_copy: Path) -> None:
    path = key_copy / "truth/reference_values.json"
    values = json.loads(path.read_text())
    values["msd_at_tau_R_um2"] = 500
    path.write_text(json.dumps(values))
    with pytest.raises(AssertionError, match="c02"):
        answer_key.verify_key(key_copy)


def test_csv_result_drift_is_rejected(answer_key: ModuleType, key_copy: Path) -> None:
    path = key_copy / "truth/claims.json"
    claims = json.loads(path.read_text())
    claims[2]["csv_checks"][0]["expected"] = 0.5
    path.write_text(json.dumps(claims))
    with pytest.raises(AssertionError, match="c03"):
        answer_key.verify_key(key_copy)


def test_unit_drift_is_rejected(answer_key: ModuleType, key_copy: Path) -> None:
    path = key_copy / "truth/expected_intake.json"
    intake = json.loads(path.read_text())
    intake["datasets"]["data/msd.csv"]["columns"]["msd_um2"]["unit"] = "μm"
    path.write_text(json.dumps(intake))
    with pytest.raises(AssertionError, match="profiles changed"):
        answer_key.verify_key(key_copy)


def test_approval_cannot_survive_changes(answer_key: ModuleType, key_copy: Path) -> None:
    path = key_copy / "truth/review.json"
    review = json.loads(path.read_text())
    review.update(
        status="approved", reviewer="Test reviewer", reviewed_at="2026-11-09", notes="Test"
    )
    path.write_text(json.dumps(review))
    assert answer_key.verify_key(key_copy) == "approved"
    source = key_copy / "src/answer_key.py"
    source.write_text(source.read_text() + "\n# Modified after approval\n")
    with pytest.raises(AssertionError, match="renew domain review"):
        answer_key.verify_key(key_copy)


def test_unapproved_simulation_mode_is_rejected(answer_key: ModuleType, key_copy: Path) -> None:
    path = key_copy / "truth/expected_storyboard.json"
    storyboard = json.loads(path.read_text())
    storyboard["lab_mode"] = "reviewed_simulation"
    path.write_text(json.dumps(storyboard))
    with pytest.raises(AssertionError):
        answer_key.verify_key(key_copy)

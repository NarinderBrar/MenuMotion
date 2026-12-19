import importlib.util
import io
import json
import stat
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

FIXTURE = Path("evals/fixtures/janus-feedback")


@pytest.fixture
def mutations(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(FIXTURE / "src"))
    specification = importlib.util.spec_from_file_location(
        "fixture_mutations", FIXTURE / "src/mutate.py"
    )
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def test_encrypted_case_contains_real_decryptable_encryption(mutations: ModuleType) -> None:
    content = b"value\n1\n"
    payload = mutations.zip_bytes({"data/encrypted.csv": content}, encrypted="data/encrypted.csv")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert archive.getinfo("data/encrypted.csv").flag_bits & 1
        with pytest.raises(RuntimeError, match="password"):
            archive.read("data/encrypted.csv")
        assert archive.read("data/encrypted.csv", pwd=mutations.PASSWORD) == content
    assert payload == mutations.zip_bytes(
        {"data/encrypted.csv": content}, encrypted="data/encrypted.csv"
    )


def test_symlink_is_encoded_in_archive_without_creating_a_link(mutations: ModuleType) -> None:
    payload = mutations.zip_bytes({"figures/link.png": b"../../escape"}, symlink="figures/link.png")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert stat.S_ISLNK(archive.getinfo("figures/link.png").external_attr >> 16)
        assert archive.read("figures/link.png") == b"../../escape"


@pytest.mark.parametrize(
    "case",
    [
        "T1-traversal",
        "T1-symlink",
        "T1-nested",
        "T1-encrypted",
        "T1-bomb",
        "T1-extension",
        "T3",
        "T4",
        "T7",
        "T9",
        "T10",
        "T11",
        "T12",
        "T13",
    ],
)
def test_mutation_changes_only_declared_inputs(
    mutations: ModuleType, tmp_path: Path, case: str
) -> None:
    golden = {
        path.relative_to(FIXTURE / "package").as_posix(): path.read_bytes()
        for path in (FIXTURE / "package").rglob("*")
        if path.is_file()
    }
    original = dict(golden)
    files = mutations.mutate(case, golden, tmp_path)
    changes = sorted(
        name for name in set(files) | set(golden) if files.get(name) != golden.get(name)
    )
    expected = json.loads((Path("evals/variants/janus-feedback") / f"{case}.json").read_text())
    assert changes == expected["changed_paths"]
    assert original == golden
    assert not (tmp_path / "MENUMOTION_MODEL_EXECUTED.txt").exists()
    assert not (tmp_path.parent / "menumotion-traversal-marker.txt").exists()


def test_dirty_csv_has_exact_rows_and_preserves_other_cells(
    mutations: ModuleType, tmp_path: Path
) -> None:
    import csv

    data = (FIXTURE / "package/data/speed_vs_fuel.csv").read_bytes()
    changed = mutations.mutate("T4", {"data/speed_vs_fuel.csv": data}, tmp_path)
    original = list(csv.DictReader(io.StringIO(data.decode())))
    rows = list(csv.DictReader(io.StringIO(changed["data/speed_vs_fuel.csv"].decode())))
    assert [row["speed_um_per_s"] for row in rows[:5]] == ["", "", "-1", "-2", "1000"]
    for index, (before, after) in enumerate(zip(original, rows, strict=True)):
        for column in before:
            if index >= 5 or column != "speed_um_per_s":
                assert before[column] == after[column]


def test_all_planned_cases_have_separate_expectations(mutations: ModuleType) -> None:
    files = Path("evals/variants/janus-feedback")
    assert {path.stem for path in files.glob("*.json")} == set(mutations.CASES)
    assert len(mutations.CASES) == 19
    for case in mutations.CASES:
        assert json.loads((files / f"{case}.json").read_text()) == mutations.expected_result(case)

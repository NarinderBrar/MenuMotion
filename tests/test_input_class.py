"""Which projects the local MVP may process: synthetic fixtures and published papers."""

from types import SimpleNamespace

import pytest
from menumotion_api.projects import local_input_allowed


@pytest.mark.parametrize(
    ("fixture", "published", "allowed"),
    [(True, False, True), (False, True, True), (False, False, False)],
)
def test_only_synthetic_or_published_inputs_are_allowed(
    fixture: bool, published: bool, allowed: bool
) -> None:
    row = {"is_fixture": fixture, "is_published": published}
    assert local_input_allowed(row) is allowed
    assert local_input_allowed(SimpleNamespace(**row)) is allowed


def test_rows_from_before_migration_026_still_work() -> None:
    assert local_input_allowed({"is_fixture": True}) is True
    assert local_input_allowed({"is_fixture": False}) is False


def test_change_checks_read_the_project_type_from_the_sealed_head() -> None:
    from menumotion_api.change_rules import synthetic_head

    assert synthetic_head({"page": {"status": "synthetic_fixture"}}) is True
    assert synthetic_head({"page": {"status": "unreviewed"}}) is False

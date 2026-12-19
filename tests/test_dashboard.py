"""Cursor validation and resume destinations for the implemented local stages."""

import pytest
from fastapi import HTTPException
from menumotion_api.dashboard import cursor_value, resume_link


@pytest.mark.parametrize("value", ["-1", "1.5", "01", "1\n", "", "9" * 20, "9223372036854775808"])
def test_malformed_event_cursor_cannot_skip_or_inject_frames(value: str) -> None:
    with pytest.raises(HTTPException) as error:
        cursor_value(value)
    assert error.value.status_code == 400


def test_cursor_retains_full_postgresql_integer_precision() -> None:
    assert cursor_value("9007199254740993") == 9007199254740993
    assert cursor_value("0") == 0


def test_resume_links_do_not_claim_the_pending_planner_exists() -> None:
    row = {"id": "project", "status": "created", "is_fixture": True, "intake_status": None}
    assert resume_link(row) == {"href": "/upload?project=project", "label": "Resume upload"}
    row.update(status="needs_input", intake_status="needs_input")
    assert resume_link(row) == {"href": "/projects/project/check", "label": "Continue"}
    row.update(status="planning", intake_status="frozen")
    assert resume_link(row) == {"href": "/projects/project/storyboard", "label": "View progress"}
    row.update(status="storyboard_review")
    assert resume_link(row) == {"href": "/projects/project/storyboard", "label": "Open storyboard"}
    row.update(status="final_review")
    assert resume_link(row) == {"href": "/projects/project/review", "label": "Review the video"}
    row.update(status="deleting")
    assert resume_link(row)["label"] == "View cleanup status"


def test_active_render_resumes_on_the_render_page() -> None:
    assert resume_link({"id": "project", "status": "generating", "intake_status": "frozen"}) == {
        "href": "/projects/project/render",
        "label": "View render progress",
    }

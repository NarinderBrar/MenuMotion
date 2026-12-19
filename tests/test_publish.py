"""Local publishing: public pages escape everything and serve only listed public files."""

import pytest
from menumotion_api.projects import ProjectNotFound
from menumotion_api.publish import file, render, slugify

MANIFEST = {
    "version": 2,
    "title": "Microbots <script>alert(1)</script>",
    "authors": ["A. Author"],
    "sections": [{"title": "Abstract", "text": "Speed <b>rises</b> & falls."}],
    "evidence_labels": ["illustration", "recorded_data"],
    "files": {"video.mp4": {"artifact_id": "x", "sha256": "y"}},
}


def test_slug_is_readable_and_safe() -> None:
    assert slugify("Magnetic Control of Tubular Catalytic Microbots!") == (
        "magnetic-control-of-tubular-catalytic-microbots"
    )
    assert slugify("***") == "project"


def test_page_escapes_title_and_text_and_names_the_labels() -> None:
    page = render(MANIFEST, "/r/microbots")
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "<b>" not in page and "&lt;b&gt;rises" in page
    assert 'src="/r/microbots/video.mp4"' in page
    assert "recorded data" in page and "version 2" in page
    assert "<track" not in page  # no captions file in this release


def test_private_files_can_never_be_requested() -> None:
    for name in ("composition.json", "manifest.json", "../video.mp4"):
        with pytest.raises(ProjectNotFound):
            file(None, "microbots", None, name)  # type: ignore[arg-type]

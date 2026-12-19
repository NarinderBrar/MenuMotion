"""API destinations match the Studio router, including redo-scene view state."""

from menumotion_api.studio_routes import storyboard_url


def test_canonical_storyboard_destination_encodes_project_and_scene() -> None:
    assert storyboard_url("a/b") == "/projects/a%2Fb/storyboard"
    assert (
        storyboard_url("project", "scene & 2") == "/projects/project/storyboard?scene=scene+%26+2"
    )

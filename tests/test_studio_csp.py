"""Security policy per Studio path after the move to one React app (front-end step 2)."""

import pytest
from menumotion_api.access import (
    APP_CSP,
    RELEASE_CSP,
    REVIEW_CSP,
    STUDIO_CSP,
    studio_csp,
)


@pytest.mark.parametrize("path", ["/", "/projects", "/upload", "/projects/x/check", "/assets/a.js"])
def test_app_paths_get_the_app_policy(path: str) -> None:
    assert studio_csp(path) == APP_CSP


def test_only_the_app_may_reach_local_object_storage() -> None:
    assert "connect-src 'self' http://127.0.0.1:9000;" in APP_CSP
    assert "127.0.0.1:9000" not in STUDIO_CSP
    assert "frame-src http://127.0.0.1:8001" in APP_CSP
    assert "unsafe" not in APP_CSP


@pytest.mark.parametrize("path", ["/intake.html", "/intake.js", "/studio.css"])
def test_legacy_intake_keeps_the_strict_policy(path: str) -> None:
    assert studio_csp(path) == STUDIO_CSP


@pytest.mark.parametrize(
    "path",
    ["/projects/x/check", "/projects/x/storyboard", "/projects/x/render", "/projects/x/review"],
)
def test_spa_entry_points_share_storage_and_isolated_lab_permissions(path: str) -> None:
    assert studio_csp(path) == APP_CSP


@pytest.mark.parametrize(
    "path", ["/v1/profile", "/internal/x", "/health/live", "/docs", "/openapi.json"]
)
def test_api_and_docs_paths_get_no_studio_policy(path: str) -> None:
    assert studio_csp(path) is None


def test_media_plays_from_the_studio_itself_only() -> None:
    for policy in (STUDIO_CSP, APP_CSP, REVIEW_CSP):
        assert "media-src 'self'" in policy


def test_review_uses_the_same_policy_as_the_rest_of_the_spa() -> None:
    assert studio_csp("/projects/abc/review") == REVIEW_CSP
    assert "frame-src http://127.0.0.1:8001" in REVIEW_CSP
    assert "frame-src http://127.0.0.1:8001" in APP_CSP


@pytest.mark.parametrize("path", ["/r/microbots", "/r/microbots/v/2", "/r/microbots/video.mp4"])
def test_published_pages_run_no_scripts(path: str) -> None:
    assert studio_csp(path) == RELEASE_CSP
    assert "script-src" not in RELEASE_CSP and "media-src 'self'" in RELEASE_CSP


@pytest.mark.parametrize(
    "path", ["/workspace", "/workspace/", "/workspace/?project=x", "/workspace/assets/x.js"]
)
def test_retired_workspace_paths_are_404_without_redirect(path: str) -> None:
    from fastapi import FastAPI
    from menumotion_api.access import LocalAccessMiddleware
    from starlette.testclient import TestClient

    app = FastAPI()
    app.add_middleware(LocalAccessMiddleware)

    @app.get("/{rest:path}")
    def fallback(rest: str) -> dict[str, str]:
        return {"unexpected": "SPA fallback"}

    client = TestClient(app, base_url="http://127.0.0.1:8000")
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 404
    assert "location" not in response.headers

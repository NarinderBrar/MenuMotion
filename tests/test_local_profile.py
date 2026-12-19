"""Profile validation and request rejection before any persistence side effect."""

from collections.abc import Iterator
from unittest.mock import MagicMock, create_autospec

import psycopg
import pytest
from fastapi.testclient import TestClient
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, ProfileStore, profile_store
from starlette.websockets import WebSocketDisconnect

LOCAL_HEADERS = {"X-MenuMotion-Local-Request": "1"}


@pytest.fixture
def profile_client() -> Iterator[tuple[TestClient, MagicMock]]:
    store = create_autospec(ProfileStore, instance=True)
    store.load.return_value = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Local reviewer")
    store.save.return_value = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Dr. José Rao")
    app = create_app(lambda: None)
    app.dependency_overrides[profile_store] = lambda: store
    with TestClient(app, base_url="http://localhost:8000") as client:
        yield client, store


def test_get_profile_returns_fixed_identity_without_caching(
    profile_client: tuple[TestClient, MagicMock],
) -> None:
    client, store = profile_client
    response = client.get("/v1/profile")
    assert response.json() == {"user_id": str(LOCAL_USER_ID), "reviewer_name": "Local reviewer"}
    assert response.headers["cache-control"] == "no-store"
    store.load.assert_called_once_with()


def test_profile_update_normalizes_name_and_returns_same_identity(
    profile_client: tuple[TestClient, MagicMock],
) -> None:
    client, store = profile_client
    response = client.put(
        "/v1/profile", headers=LOCAL_HEADERS, json={"reviewer_name": "  Dr. José Rao  "}
    )
    assert response.status_code == 200
    assert response.json() == {"user_id": str(LOCAL_USER_ID), "reviewer_name": "Dr. José Rao"}
    assert store.save.call_args.args[0].reviewer_name == "Dr. José Rao"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"reviewer_name": ""},
        {"reviewer_name": "   "},
        {"reviewer_name": "x" * 121},
        {"reviewer_name": "A\nB"},
        {"reviewer_name": "A\tB"},
        {"reviewer_name": "A\x85B"},
        {"reviewer_name": 42},
        {"reviewer_name": None},
        {"reviewer_name": "Alice", "user_id": "00000000-0000-4000-8000-000000000099"},
        {"reviewer_name": "Alice", "owner_id": str(LOCAL_USER_ID)},
    ],
)
def test_invalid_profile_cannot_reach_storage(
    profile_client: tuple[TestClient, MagicMock],
    payload: object,
) -> None:
    client, store = profile_client
    assert client.put("/v1/profile", headers=LOCAL_HEADERS, json=payload).status_code == 422
    store.save.assert_not_called()


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "http://localhost:8000"},
        {"X-MenuMotion-Local-Request": "0"},
        {"Origin": "https://attacker.example", **LOCAL_HEADERS},
        {"Origin": "null", **LOCAL_HEADERS},
        {"Origin": "http://localhost:9999", **LOCAL_HEADERS},
        {"Host": "localhost:9000", **LOCAL_HEADERS},
        {"Host": "localhost.attacker.example", **LOCAL_HEADERS},
        {"Sec-Fetch-Site": "cross-site", **LOCAL_HEADERS},
        {"Sec-Fetch-Site": "same-site", **LOCAL_HEADERS},
    ],
)
def test_forbidden_mutation_never_accesses_profile(
    profile_client: tuple[TestClient, MagicMock],
    headers: dict[str, str],
) -> None:
    client, store = profile_client
    response = client.put("/v1/profile", headers=headers, json={"reviewer_name": "Attacker"})
    assert response.status_code in (400, 403)
    store.load.assert_not_called()
    store.save.assert_not_called()
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_plain_foreign_form_request_is_refused_before_routing(
    profile_client: tuple[TestClient, MagicMock],
    method: str,
) -> None:
    client, store = profile_client
    response = client.request(
        method,
        "/v1/profile",
        headers={"Origin": "http://foreign.example"},
        data={"reviewer_name": "Attacker"},
    )
    assert response.status_code == 403
    store.save.assert_not_called()


@pytest.mark.parametrize(
    "header", ["Host", "Origin", "X-MenuMotion-Local-Request", "Sec-Fetch-Site"]
)
def test_duplicate_boundary_headers_are_rejected(
    profile_client: tuple[TestClient, MagicMock],
    header: str,
) -> None:
    client, store = profile_client
    value = {
        "Host": "localhost:8000",
        "Origin": "http://localhost:8000",
        "X-MenuMotion-Local-Request": "1",
        "Sec-Fetch-Site": "same-origin",
    }[header]
    headers = [(header, value), (header, value)]
    if header != "X-MenuMotion-Local-Request":
        headers.append(("X-MenuMotion-Local-Request", "1"))
    response = client.put("/v1/profile", headers=headers, json={"reviewer_name": "Attacker"})
    assert response.status_code in (400, 403)
    store.save.assert_not_called()


def test_trusted_studio_preflight_and_mutation(
    profile_client: tuple[TestClient, MagicMock],
) -> None:
    client, _store = profile_client
    preflight = client.options(
        "/v1/profile",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "Content-Type,X-MenuMotion-Local-Request",
        },
    )
    assert preflight.status_code == 200
    response = client.put(
        "/v1/profile",
        headers={
            "Origin": "http://localhost:5173",
            "Sec-Fetch-Site": "same-site",
            **LOCAL_HEADERS,
        },
        json={"reviewer_name": "Dr. José Rao"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize("operation", ["load", "save"])
def test_profile_failure_does_not_leak_connection_details(
    profile_client: tuple[TestClient, MagicMock],
    operation: str,
) -> None:
    client, store = profile_client
    getattr(store, operation).side_effect = psycopg.OperationalError("private database details")
    response = (
        client.get("/v1/profile")
        if operation == "load"
        else client.put("/v1/profile", headers=LOCAL_HEADERS, json={"reviewer_name": "Alice"})
    )
    assert response.status_code == 503
    assert response.json() == {"detail": "Local profile is unavailable"}
    assert "private database details" not in response.text


def test_studio_assets_use_local_scripts_and_policy(
    profile_client: tuple[TestClient, MagicMock],
) -> None:
    client, _store = profile_client
    response = client.get("/")
    assert response.status_code == 200
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "unsafe-inline" not in response.headers["content-security-policy"]
    # Front-end step 2: once the React app is built it replaces the plain pages.
    app_built = '<div id="root">' in response.text
    assets = ("/studio.css", "/intake.js") if app_built else ("/studio.js", "/studio.css")
    if not app_built:
        assert 'id="reviewer-name"' in response.text
    for asset in assets:
        result = client.get(asset)
        assert result.status_code == 200
        assert result.headers["x-content-type-options"] == "nosniff"
    assert client.get("/v1/does-not-exist").status_code == 404


def test_react_app_serves_its_routes_and_drops_old_addresses(
    profile_client: tuple[TestClient, MagicMock],
) -> None:
    client, _store = profile_client
    if '<div id="root">' not in client.get("/").text:
        pytest.skip("apps/studio/dist/app is not built")
    navigate = {"Accept": "text/html"}
    for path in ("/projects", "/upload?project=x", "/no-such-page"):
        page = client.get(path, headers=navigate)
        assert page.status_code == 200
        assert '<div id="root">' in page.text
        assert "127.0.0.1:9000" in page.headers["content-security-policy"]
    intake = client.get("/intake.html")
    assert intake.status_code == 200
    assert "127.0.0.1:9000" not in intake.headers["content-security-policy"]
    # Old addresses are not redirected (owner decision 2026-11-12): the app shows its
    # not-found page, never the old file.
    old = client.get("/upload.html", headers=navigate)
    assert "upload-form" not in old.text
    assert client.get("/upload.js").status_code == 404


@pytest.mark.parametrize("site", ["same-site", "cross-site", "invalid"])
def test_foreign_navigation_without_origin_is_rejected(
    profile_client: tuple[TestClient, MagicMock],
    site: str,
) -> None:
    client, store = profile_client
    assert client.get("/", headers={"Sec-Fetch-Site": site}).status_code == 403
    assert client.get("/v1/profile", headers={"Sec-Fetch-Site": site}).status_code == 403
    store.load.assert_not_called()


@pytest.mark.parametrize("headers", [{}, {"Host": "attacker.example"}, {"Origin": "null"}])
def test_unsupported_websocket_connections_are_refused(
    profile_client: tuple[TestClient, MagicMock],
    headers: dict[str, str],
) -> None:
    client, store = profile_client
    with (
        pytest.raises(WebSocketDisconnect) as error,
        client.websocket_connect("/v1/profile", headers=headers),
    ):
        pytest.fail("A WebSocket connection was accepted")
    assert error.value.code == 1008
    store.load.assert_not_called()
    store.save.assert_not_called()

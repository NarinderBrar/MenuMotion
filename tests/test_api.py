from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from menumotion_api.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(lambda: None), base_url="http://localhost") as client:
        yield client


def test_health(client: TestClient) -> None:
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").status_code == 200


@pytest.mark.parametrize("host", ["attacker.example", "localhost.attacker.example"])
def test_foreign_host_is_rejected(client: TestClient, host: str) -> None:
    assert client.get("/health/live", headers={"host": host}).status_code == 400


@pytest.mark.parametrize("origin", ["https://attacker.example", "null", "http://localhost:9999"])
def test_foreign_origin_is_rejected(client: TestClient, origin: str) -> None:
    assert client.get("/health/live", headers={"origin": origin}).status_code == 403


def test_local_studio_origin_is_accepted(client: TestClient) -> None:
    response = client.get("/health/live", headers={"origin": "http://localhost:5173"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_readiness_failure_is_unavailable_without_leaking_details() -> None:
    def unavailable() -> None:
        raise RuntimeError("private connection details")

    with TestClient(create_app(unavailable), base_url="http://localhost") as client:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert "private connection details" not in response.text


def test_studio_preflight_is_accepted(client: TestClient) -> None:
    response = client.options(
        "/health/live",
        headers={
            "origin": "http://localhost:5173",
            "access-control-request-method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"

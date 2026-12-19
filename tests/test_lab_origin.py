"""The lab origin serves only the static bundle, with the reviewed lab headers."""

from pathlib import Path

from menumotion_api.lab_origin import GENERATED_CSP, LAB_CSP, create_lab_app
from starlette.testclient import TestClient


def client(tmp_path: Path) -> TestClient:
    (tmp_path / "index.html").write_text("<!doctype html><title>lab</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "worker.js").write_text("self.onmessage = () => {}")
    (tmp_path / "generated.html").write_text("<!doctype html><title>generated</title>")
    return TestClient(create_lab_app(tmp_path), base_url="http://127.0.0.1:8001")


def test_lab_bundle_served_with_strict_headers(tmp_path: Path) -> None:
    with client(tmp_path) as http:
        for path in ("/", "/assets/app.js", "/worker.js"):
            response = http.get(path)
            assert response.status_code == 200
            assert response.headers["content-security-policy"] == LAB_CSP
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.headers["cache-control"] == "no-store"
            assert "set-cookie" not in response.headers
    assert "connect-src 'none'" in LAB_CSP
    assert "frame-ancestors http://127.0.0.1:8000 http://localhost:8000" in LAB_CSP
    assert "unsafe" not in LAB_CSP


def test_generated_frame_has_blob_script_policy(tmp_path: Path) -> None:
    with client(tmp_path) as http:
        generated = http.get("/generated.html")
        assert generated.status_code == 200
        assert generated.headers["content-security-policy"] == GENERATED_CSP
        assert "script-src 'self' blob:" in GENERATED_CSP
        assert "frame-ancestors 'self' http://127.0.0.1:8000 http://localhost:8000" in (
            GENERATED_CSP
        )
        assert "frame-src 'self'" in LAB_CSP
        assert "worker-src 'none'" in GENERATED_CSP
        assert "connect-src 'none'" in GENERATED_CSP
        root = http.get("/")
        assert root.headers["content-security-policy"] == LAB_CSP
        assert "script-src 'self' blob:" not in root.headers["content-security-policy"]


def test_lab_origin_refuses_other_hosts_methods_and_paths(tmp_path: Path) -> None:
    with client(tmp_path) as http:
        assert http.post("/").status_code == 405
        assert http.get("/", headers={"host": "evil.example"}).status_code == 400
        assert http.get("/", headers={"host": "127.0.0.1:8000"}).status_code == 400
        missing = http.get("/../../etc/passwd")
        assert missing.status_code == 404
        assert missing.headers["content-security-policy"] == LAB_CSP
        assert http.get("/v1/projects").status_code == 404


def test_studio_spa_may_frame_only_the_isolated_lab_origin() -> None:
    from menumotion_api.access import APP_CSP, STUDIO_CSP

    assert "frame-src http://127.0.0.1:8001" in APP_CSP
    assert "frame-src" not in STUDIO_CSP
    assert "frame-src http://127.0.0.1:8001" in APP_CSP


def test_assets_are_readable_from_the_opaque_generated_frame(tmp_path: Path) -> None:
    # generated.html runs sandboxed with origin "null"; its module scripts need CORS.
    with client(tmp_path) as http:
        asset = http.get("/assets/app.js")
        assert asset.headers["access-control-allow-origin"] == "*"
        assert asset.headers["cross-origin-resource-policy"] == "cross-origin"
        assert "set-cookie" not in asset.headers
        page = http.get("/generated.html")
        assert "access-control-allow-origin" not in page.headers
        assert page.headers["cross-origin-resource-policy"] == "same-origin"

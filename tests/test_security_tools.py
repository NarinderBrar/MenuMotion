import hashlib
import io
import json
import platform
import tarfile
from pathlib import Path

import pytest
from scripts import security_scan


def configure_tool_cache(
    monkeypatch: pytest.MonkeyPatch, root: Path, archive: bytes, checksum: str
) -> Path:
    cache = root / ".cache/security"
    cache.mkdir(parents=True)
    (root / "infra").mkdir()
    (root / "infra/security-tools.json").write_text(
        json.dumps(
            {
                "gitleaks": {
                    "version": "test",
                    "url": "https://example.invalid/tool.tar.gz",
                    "sha256": checksum,
                }
            }
        )
    )
    path = cache / "gitleaks-test.tar.gz"
    path.write_bytes(archive)
    monkeypatch.setattr(security_scan, "ROOT", root)
    monkeypatch.setattr(security_scan, "CACHE", cache)
    monkeypatch.setattr(security_scan, "BIN", cache / "bin")
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    return path


def test_tool_installer_rejects_tampered_archive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = configure_tool_cache(monkeypatch, tmp_path, b"tampered", "0" * 64)
    with pytest.raises(SystemExit, match="Checksum mismatch"):
        security_scan.setup()
    assert not path.exists()
    assert not (security_scan.BIN / "gitleaks").exists()


def test_tool_installer_rejects_archive_symlink(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        member = tarfile.TarInfo("gitleaks")
        member.type = tarfile.SYMTYPE
        member.linkname = "../../escape"
        archive.addfile(member)
    content = output.getvalue()
    configure_tool_cache(monkeypatch, tmp_path, content, hashlib.sha256(content).hexdigest())
    with pytest.raises(SystemExit, match="Unexpected archive member"):
        security_scan.setup()
    assert not (tmp_path / "escape").exists()

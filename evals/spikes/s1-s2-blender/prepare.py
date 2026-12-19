"""Download the checksum-pinned official Blender archive and build a local image."""

import hashlib
import json
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
pins = json.loads((ROOT / "pins.json").read_text())
cache = REPO / ".cache" / "blender"
cache.mkdir(parents=True, exist_ok=True)
archive = cache / pins["archive"]
if not archive.exists():
    temporary = archive.with_suffix(".download")
    urllib.request.urlretrieve(pins["url"], temporary)
    temporary.rename(archive)
with archive.open("rb") as stream:
    actual = hashlib.file_digest(stream, "sha256").hexdigest()
if actual != pins["sha256"]:
    raise SystemExit("Blender archive SHA-256 mismatch; refusing build")
print(f"Verified Blender {pins['blender_version']}: {actual}", flush=True)
subprocess.run(
    [
        "docker",
        "build",
        "--tag",
        "menumotion-blender-s1-s2:local",
        "--file",
        str(ROOT / "Dockerfile"),
        str(cache),
    ],
    check=True,
)

"""Fixed synthetic adapter. Accepts local paths only, with no network or credentials."""

import hashlib
import json
import time
from pathlib import Path


def main() -> None:
    root = Path.cwd()
    spec = json.loads((root / "spec.json").read_text())
    delay = float(spec["delay_seconds"])
    if not 0 <= delay <= 20 or not isinstance(spec["text"], str) or len(spec["text"]) > 1000:
        raise ValueError("Invalid probe parameters")
    time.sleep(delay)
    source = root / "input.bin"
    input_hash = hashlib.sha256(source.read_bytes()).hexdigest() if source.exists() else None
    (root / "output.json").write_bytes(
        json.dumps({"text": spec["text"], "input_sha256": input_hash}, sort_keys=True).encode()
    )


if __name__ == "__main__":
    main()

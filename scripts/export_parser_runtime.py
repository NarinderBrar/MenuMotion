"""Export public parser model/dependency/algorithm hashes from the built image."""

import json
import subprocess
from pathlib import Path
from uuid import uuid4


def main() -> None:
    name = "menumotion-parser-descriptor-" + uuid4().hex
    subprocess.run(
        [
            "docker",
            "create",
            "--name",
            name,
            "--pull=never",
            "--entrypoint",
            "/bin/true",
            "menumotion-parser:local",
        ],
        check=True,
        capture_output=True,
    )
    try:
        target = Path("infra/parsing/runtime.json")
        subprocess.run(["docker", "cp", name + ":/models/runtime.json", str(target)], check=True)
        descriptor = json.loads(target.read_text())
        print("Exported parser runtime", descriptor["runtime_version"])
    finally:
        subprocess.run(["docker", "rm", name], check=True, capture_output=True)


if __name__ == "__main__":
    main()

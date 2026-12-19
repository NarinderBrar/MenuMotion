"""Warm local parser builds from public packages/models; fresh clones need no cache image."""

import subprocess


def main() -> None:
    available = (
        subprocess.run(
            ["docker", "image", "inspect", "menumotion-parser:local"], capture_output=True
        ).returncode
        == 0
    )
    command = [
        "docker",
        "build",
        "-t",
        "menumotion-parser:local",
        "-f",
        "infra/docker/parsing.Dockerfile",
    ]
    if available:
        command.extend(["--build-arg", "PARSER_CACHE_IMAGE=menumotion-parser:local"])
    subprocess.run([*command, "."], check=True)


if __name__ == "__main__":
    main()

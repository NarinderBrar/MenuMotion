"""Rebuild bundles, images and the stack in the required order (`make rebuild`).

Order: lab and workspace bundles -> menumotion-services (via `make stack-up`, which also
recreates the stack) -> adapter/sandbox images built FROM services -> migrations.
Adapter versions hash source, so stale images are refused; this keeps them current.
One line per step; each image build is retried once (transient snapshot/network errors).

    make rebuild                  # everything
    make rebuild IMAGES="render compose"
"""

import argparse
import shutil
import sys
from pathlib import Path

from scripts.devtools import ROOT, Outcome, Summarizer, run, tail

IMAGES = ("render", "compose", "manim", "matplotlib", "blender", "labshot")
DATABASE_URL = "postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion"


def quiet(ok_text: str) -> Summarizer:
    def summarize(output: str, code: int) -> tuple[str, list[str]]:
        return (ok_text if code == 0 else "failed"), ([] if code == 0 else tail(output, 10))

    return summarize


def image(name: str, *, refresh_sources: bool = False) -> Outcome:
    argv = [
        "docker",
        "build",
        "-q",
        "-f",
        "infra/docker/refresh-sandbox.Dockerfile"
        if refresh_sources
        else f"infra/docker/{name}.Dockerfile",
        "-t",
        f"menumotion-{name}:local",
    ]
    if refresh_sources:
        argv.extend(("--build-arg", f"SANDBOX_IMAGE=menumotion-{name}:local"))
    argv.append(".")
    outcome = run(f"image {name}", argv, quiet("built"), timeout=1800)
    if not outcome.ok and not outcome.timed_out:
        retry = run(f"image {name}", argv, quiet("built on retry"), timeout=1800)
        retry.seconds += outcome.seconds
        return retry
    return outcome


def migrate() -> Outcome:
    code = (
        "from pathlib import Path\n"
        "from menumotion_api.bootstrap import migrate\n"
        f"migrate({DATABASE_URL!r}, Path('infra/migrations'))\n"
    )
    argv = ["uv", "run", "--locked", "--all-packages", "python", "-c", code]
    return run("migrations", argv, quiet("applied"), timeout=300)


def disk() -> str:
    usage = shutil.disk_usage(ROOT)
    return f"disk {usage.used * 100 // usage.total}% used, {usage.free // 2**30} GB free"


def main() -> int:
    if configure := getattr(sys.stdout, "reconfigure", None):
        configure(line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", default=" ".join(IMAGES))
    parser.add_argument("--skip-stack", action="store_true", help="only build the named images")
    parser.add_argument(
        "--refresh-sources",
        action="store_true",
        help="reuse existing native runtimes; refuses dependency-lock changes",
    )
    args = parser.parse_args()
    names = [name for name in args.images.split() if name]
    if "services" in names:
        # services.Dockerfile has several stages; building it without --target tags the
        # last (CPU smoke) stage as menumotion-services:local and the API then exits on start.
        print("menumotion-services is always rebuilt by stack-up (target: services); drop it")
        return 2
    unknown = [n for n in names if not (Path(ROOT) / "infra/docker" / f"{n}.Dockerfile").is_file()]
    if unknown:
        print(f"Unknown image(s): {', '.join(unknown)}")
        return 2
    print(disk())
    steps: list[Outcome] = []
    if not args.skip_stack:
        # Builds both bundles and menumotion-services, then recreates the stack.
        steps.append(
            run(
                "stack-up",
                ["make", "-s", "refresh-stack" if args.refresh_sources else "stack-up"],
                quiet("services built, stack healthy"),
                timeout=1800,
            )
        )
        print(steps[-1].line())
        if not steps[-1].ok:
            for detail in steps[-1].details:
                print(f"        {detail}")
            return 1
    for name in names:
        steps.append(image(name, refresh_sources=args.refresh_sources))
        print(steps[-1].line())
        for detail in steps[-1].details:
            print(f"        {detail}")
    if not args.skip_stack:
        steps.append(migrate())
        print(steps[-1].line())
    print(disk())
    failed = [s.name for s in steps if not s.ok]
    print("ALL DONE" if not failed else f"FAILED: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

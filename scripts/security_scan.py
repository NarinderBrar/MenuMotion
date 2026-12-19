"""Pinned local/CI security tools and fail-closed scan commands."""

import argparse
import hashlib
import json
import os
import platform
import secrets
import shutil
import string
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache/security"
BIN = CACHE / "bin"
REPORTS = CACHE / "reports"


def setup() -> None:
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "AMD64"}:
        raise SystemExit("Pinned security tools currently support Linux x86_64 only")
    tools = json.loads((ROOT / "infra/security-tools.json").read_text())
    BIN.mkdir(parents=True, exist_ok=True)
    for name, metadata in tools.items():
        archive = CACHE / f"{name}-{metadata['version']}.tar.gz"
        if not archive.exists():
            partial = archive.with_suffix(".partial")
            try:
                with urlopen(metadata["url"], timeout=60) as response, partial.open("wb") as output:
                    shutil.copyfileobj(response, output)
                partial.replace(archive)
            finally:
                partial.unlink(missing_ok=True)
        with archive.open("rb") as content:
            digest = hashlib.file_digest(content, "sha256").hexdigest()
        if digest != metadata["sha256"]:
            archive.unlink()
            raise SystemExit(f"Checksum mismatch for {name}; installation refused")
        with tarfile.open(archive, "r:gz") as source:
            member = source.getmember(name)
            if not member.isfile():
                raise SystemExit(f"Unexpected archive member for {name}")
            stream = source.extractfile(member)
            assert stream is not None
            temporary_binary = BIN / f"{name}.new"
            with stream, temporary_binary.open("wb") as output:
                shutil.copyfileobj(stream, output)
        temporary_binary.chmod(0o755)
        temporary_binary.replace(BIN / name)
        print(f"Installed {name} {metadata['version']} (verified SHA-256)", flush=True)


def tool(name: str) -> str:
    path = BIN / name
    if not path.exists():
        raise SystemExit("Security tools are missing: run make security-setup")
    return str(path)


def trivy_command(report: Path) -> list[str]:
    return [
        tool("trivy"),
        "--config",
        str(ROOT / "trivy.yaml"),
        "--cache-dir",
        str(ROOT / ".cache/trivy"),
        "--timeout",
        "15m",
        "--format",
        "json",
        "--output",
        str(report),
    ]


def show_vulnerabilities(report: Path) -> None:
    if not report.exists():
        return
    data = json.loads(report.read_text())
    findings = [
        item for result in data.get("Results", []) for item in result.get("Vulnerabilities", [])
    ]
    print(f"{len(findings)} HIGH/CRITICAL vulnerabilities; report: {report}", flush=True)
    for item in findings:
        print(
            f"{item['Severity']} {item['VulnerabilityID']} {item['PkgName']} "
            f"{item['InstalledVersion']} -> {item.get('FixedVersion') or 'no fix listed'}"
        )


def dependencies() -> None:
    report = REPORTS / "dependencies.json"
    command = trivy_command(report)
    command.insert(1, "fs")
    command += ["--pkg-types", "library", "--include-dev-deps", str(ROOT)]
    result = subprocess.run(command, cwd=ROOT, check=False)
    show_vulnerabilities(report)
    raise SystemExit(result.returncode)


def scan_image(image: str) -> None:
    report = REPORTS / f"image-{hashlib.sha256(image.encode()).hexdigest()[:12]}.json"
    command = trivy_command(report)
    command.insert(1, "image")
    # Preserve all findings; gate separately on patches the project can apply.
    result = subprocess.run([*command, "--exit-code", "0", image], cwd=ROOT, check=False)
    show_vulnerabilities(report)
    if result.returncode:
        raise SystemExit(result.returncode)
    blocking_report = report.with_suffix(".blocking.json")
    command = trivy_command(blocking_report)
    command.insert(1, "image")
    result = subprocess.run([*command, "--ignore-unfixed", image], cwd=ROOT, check=False)
    print("Fixable image findings:", flush=True)
    show_vulnerabilities(blocking_report)
    raise SystemExit(result.returncode)


def scan_secrets() -> None:
    result = subprocess.run(
        [
            tool("gitleaks"),
            "git",
            str(ROOT),
            "--log-opts=--all",
            "--no-banner",
            "--redact=100",
            "--config",
            str(ROOT / ".gitleaks.toml"),
            "--report-format",
            "json",
            "--report-path",
            str(REPORTS / "secrets.json"),
        ],
        cwd=ROOT,
        check=False,
    )
    raise SystemExit(result.returncode)


def self_test() -> None:
    with tempfile.TemporaryDirectory(prefix="menumotion-security-") as directory:
        temporary = Path(directory)
        repo = temporary / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
        # Generated and unusable; never write a token literal into repository history.
        token = "ghp_" + "".join(
            secrets.choice(string.ascii_letters + string.digits) for _ in range(36)
        )
        (repo / "canary.env").write_text(f'github_token="{token}"\n')
        subprocess.run(["git", "-C", str(repo), "add", "canary.env"], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "user.name=Scanner test",
                "-c",
                "user.email=scanner@example.invalid",
                "commit",
                "--quiet",
                "-m",
                "Add disposable test token",
            ],
            check=True,
        )
        secret_report = temporary / "secrets.json"
        result = subprocess.run(
            [
                tool("gitleaks"),
                "git",
                str(repo),
                "--no-banner",
                "--redact=100",
                "--config",
                str(ROOT / ".gitleaks.toml"),
                "--report-format",
                "json",
                "--report-path",
                str(secret_report),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 1 or not secret_report.exists():
            raise SystemExit("Secret scanner failed to reject the committed canary")
        if not any(
            item["RuleID"] == "github-pat" for item in json.loads(secret_report.read_text())
        ):
            raise SystemExit("Committed token was not detected by the GitHub token rule")
        if token in secret_report.read_text():
            raise SystemExit("The secret canary was not redacted in its report")
        print("Committed secret canary correctly rejected (redacted).", flush=True)
        vulnerable = temporary / "dependency"
        vulnerable.mkdir()
        (vulnerable / "package-lock.json").write_text(
            json.dumps(
                {
                    "name": "scanner-canary",
                    "version": "1.0.0",
                    "lockfileVersion": 3,
                    "packages": {
                        "": {"dependencies": {"lodash": "4.17.20"}},
                        "node_modules/lodash": {"version": "4.17.20"},
                    },
                }
            )
        )
        report = temporary / "vulnerabilities.json"
        command = trivy_command(report)
        command.insert(1, "fs")
        result = subprocess.run([*command, str(vulnerable)], check=False, text=True)
        findings = json.loads(report.read_text()).get("Results", []) if report.exists() else []
        detected = any(
            item["PkgName"] == "lodash"
            for target in findings
            for item in target.get("Vulnerabilities", [])
        )
        if result.returncode != 1 or not detected:
            raise SystemExit("Dependency scanner failed to reject the vulnerable canary")
        print("Vulnerable dependency canary correctly rejected.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command", choices=["setup", "dependencies", "secrets", "image", "self-test"]
    )
    parser.add_argument("--image")
    args = parser.parse_args()
    os.chdir(ROOT)
    REPORTS.mkdir(parents=True, exist_ok=True)
    if args.command == "setup":
        setup()
    elif args.command == "dependencies":
        dependencies()
    elif args.command == "secrets":
        scan_secrets()
    elif args.command == "image":
        if not args.image:
            parser.error("image scan requires --image")
        scan_image(args.image)
    else:
        self_test()


if __name__ == "__main__":
    main()

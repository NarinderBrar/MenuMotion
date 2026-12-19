"""Reproducible isolated baselines from a dirty working tree.

The user's checkout is never committed, cleaned, or modified. A baseline is built
from HEAD plus the exact tracked diff and an explicit allowlist of untracked source
files, so uncommitted Phase D work is not silently omitted.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from scripts.capability_pipeline.artifacts import canonical_json, content_hash


class BaselineError(RuntimeError):
    """An isolated baseline could not be reproduced."""


@dataclass(frozen=True)
class BaselineInfo:
    revision: str
    tracked_diff_sha256: str
    baseline_hash: str
    path: Path
    untracked_hashes: tuple[str, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "revision": self.revision,
            "tracked_diff_sha256": self.tracked_diff_sha256,
            "baseline_hash": self.baseline_hash,
            "path": str(self.path),
            "untracked_hashes": list(self.untracked_hashes),
        }


def _git(repo_root: Path, *args: str, input: bytes | None = None) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        input=input,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise BaselineError(
            f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', errors='replace')[:400]}"
        )
    return result.stdout


UNTRACKED_PREFIXES = ("scripts/", "services/", "packages/", "tests/", "docs/", "infra/")
MAX_UNTRACKED_BYTES = 5 * 1024 * 1024


def untracked_sources(
    repo_root: Path, prefixes: tuple[str, ...] = UNTRACKED_PREFIXES
) -> tuple[str, ...]:
    """Untracked, non-ignored source files under known source roots.

    A worktree from HEAD would silently omit uncommitted Phase D work, so these are
    copied into the baseline. Ignored files (.env, caches, build output) never are.
    """
    raw = _git(repo_root, "ls-files", "--others", "--exclude-standard", "-z")
    result: list[str] = []
    for item in raw.decode("utf-8", errors="replace").split("\0"):
        if not item or not item.startswith(prefixes):
            continue
        path = repo_root / item
        if path.is_symlink() or not path.is_file():
            continue
        if path.stat().st_size > MAX_UNTRACKED_BYTES:
            continue
        result.append(item)
    return tuple(sorted(result))


def capture_baseline(
    *,
    repo_root: Path,
    destination: Path,
    untracked_paths: tuple[str, ...] = (),
) -> BaselineInfo:
    """Create a temporary git repository containing HEAD + tracked diff + allowlisted files."""
    if not (repo_root / ".git").exists():
        raise BaselineError(f"Not a git repository: {repo_root}")
    revision = _git(repo_root, "rev-parse", "HEAD").decode("utf-8").strip()
    tracked_diff = _git(repo_root, "diff", "HEAD", "--binary")
    diff_hash = content_hash(tracked_diff)

    copied: list[tuple[str, str]] = []
    for relative in sorted(set(untracked_paths)):
        if ".." in Path(relative).parts or Path(relative).is_absolute():
            raise BaselineError(f"Unsafe untracked source path: {relative}")
        path = repo_root / relative
        if not path.is_file():
            raise BaselineError(f"Untracked source file is unavailable: {relative}")
        copied.append((relative, content_hash(path.read_bytes())))
    baseline_hash = content_hash(
        canonical_json(
            {
                "revision": revision,
                "tracked_diff": diff_hash,
                "untracked": copied,
            }
        )
    )

    if destination.exists():
        raise BaselineError(f"Baseline destination already exists: {destination}")
    destination.mkdir(parents=True)
    archive = _git(repo_root, "archive", "--format=tar", "HEAD")
    unpack = subprocess.run(
        ["tar", "-x", "-C", str(destination)], input=archive, capture_output=True, check=False
    )
    if unpack.returncode != 0:
        raise BaselineError("Could not unpack the HEAD archive")
    if tracked_diff:
        patch_file = destination.parent / (destination.name + ".patch")
        patch_file.write_bytes(tracked_diff)
        apply = subprocess.run(
            ["git", "apply", "--binary", "--whitespace=nowarn", str(patch_file)],
            cwd=destination,
            capture_output=True,
            check=False,
        )
        patch_file.unlink(missing_ok=True)
        if apply.returncode != 0:
            raise BaselineError(
                "Tracked diff does not apply to HEAD: "
                + apply.stderr.decode("utf-8", errors="replace")[:400]
            )
    for relative, _ in copied:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / relative, target)

    _git(destination, "init", "-q")
    _git(destination, "add", "-A")
    _git(
        destination,
        "-c",
        "user.name=Phase D Pipeline",
        "-c",
        "user.email=phase-d-pipeline@localhost",
        "commit",
        "-q",
        "-m",
        "isolated baseline",
    )
    return BaselineInfo(
        revision=revision,
        tracked_diff_sha256=diff_hash,
        baseline_hash=baseline_hash,
        path=destination,
        untracked_hashes=tuple(digest for _, digest in copied),
    )


def checkout_diff(checkout: Path) -> bytes:
    """The isolated checkout's full change set relative to its baseline commit."""
    _git(checkout, "add", "-N", ".")
    return _git(checkout, "diff", "HEAD", "--binary")


def result_diff(checkout: Path, patch_path: Path) -> str:
    """Hash and persist the agent's reviewable patch from the isolated checkout."""
    diff = checkout_diff(checkout)
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    patch_path.write_bytes(diff)
    return content_hash(diff)


def changed_paths(checkout: Path) -> tuple[str, ...]:
    """Repository-relative paths the isolated checkout changed, added or deleted."""
    _git(checkout, "add", "-N", ".")
    raw = _git(checkout, "diff", "HEAD", "--name-only", "-z")
    return tuple(sorted(item for item in raw.decode("utf-8").split("\0") if item))


def disallowed_paths(paths: tuple[str, ...], allowed: tuple[str, ...]) -> list[str]:
    """Paths matching none of the allowlist globs (``**`` spans directories)."""
    return [path for path in paths if not any(fnmatchcase(path, glob) for glob in allowed)]

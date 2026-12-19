"""One line per agent worktree (`make lanes`): branch, commits ahead, dirty files,
whether an agent process is running there, and the last line of its report.

    make lanes                       # base = current branch of the main checkout
    States: running (agent active), dirty (uncommitted work), done (commits to review),
    merged (nothing ahead of the base: merged or never started).
    make lanes BASE=feat/wave6 LOGS=/path/to/briefs   # LOGS: <lane>.log reports
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

from scripts.devtools import ROOT

AGENTS = re.compile(r"\b(codex exec|agy|opencode run)\b")


def git(path: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(path), *args], capture_output=True, text=True, check=False
    )
    return completed.stdout.strip()


def worktrees() -> list[Path]:
    """Linked worktrees only; the first entry git lists is the main checkout."""
    listed = [
        Path(line.removeprefix("worktree "))
        for line in git(ROOT, "worktree", "list", "--porcelain").splitlines()
        if line.startswith("worktree ")
    ]
    return listed[1:]


def running_in() -> set[str]:
    """Worktree paths that appear in a running agent's command line or working directory."""
    found: set[str] = set()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            command = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            if not AGENTS.search(command):
                continue
            cwd = str((proc / "cwd").resolve())
        except OSError:
            continue
        found.add(cwd)
        found.update(part for part in command.split() if part.startswith("/"))
    return found


def last_report_line(log: Path) -> str:
    if not log.is_file():
        return ""
    lines = [line.strip() for line in log.read_text(errors="replace").splitlines() if line.strip()]
    useful = [
        line
        for line in lines
        if not line.startswith(("tokens used", "20")) and "ERROR codex" not in line
    ]
    return useful[-1][:110] if useful else ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=git(ROOT, "branch", "--show-current") or "HEAD")
    parser.add_argument("--logs", type=Path, default=None, help="directory with <lane>.log reports")
    args = parser.parse_args()
    active = running_in()
    rows = []
    for path in worktrees():
        branch = git(path, "branch", "--show-current") or "(detached)"
        ahead = git(path, "rev-list", "--count", f"{args.base}..HEAD") or "?"
        dirty = len([line for line in git(path, "status", "--porcelain").splitlines() if line])
        is_running = any(item == str(path) or item.startswith(str(path) + "/") for item in active)
        if is_running:
            state = "running"
        elif dirty:
            state = "dirty"
        elif ahead not in ("0", "?"):
            state = "done"
        else:
            state = "merged"  # nothing ahead of the base: merged or never started
        report = last_report_line(args.logs / f"{path.name}.log") if args.logs else ""
        rows.append((path.name, branch, ahead, dirty, state, report))
    if not rows:
        print("No agent worktrees.")
        return 0
    width = max(len(row[0]) for row in rows)
    print(f"{'lane':<{width}}  state    ahead dirty  branch")
    for name, branch, ahead, dirty, state, report in rows:
        print(f"{name:<{width}}  {state:<8} {ahead:>5} {dirty:>5}  {branch}")
        if report:
            print(f"{'':<{width}}  └ {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

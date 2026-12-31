"""Subprocess calls pinned to a repo root, immune to git's location variables.

Every shell-out in this package is *about* one repository: the one whose plans are
being written. Passing ``cwd=root`` is not enough to say so. Git's location
variables — ``GIT_DIR`` and friends — outrank ``cwd``, so an inherited one silently
redirects the command to a different repository: detection describes a repo it
never looked at, and a commit lands in someone else's history while the files the
user was looking at stay uncommitted.

That is a reachable state, not a hypothetical. Git exports ``GIT_DIR`` to every
hook it runs, so anything invoking ``planners`` from a hook, a wrapper script, or a
shell where an earlier command left the variable set inherits it. Nothing warns.

**An ambient ``GIT_DIR`` is never honored here, deliberately.** Someone could in
principle set it to aim a commit at another repo, but that was never coherent:
plan files are written relative to the working directory, so honoring ``GIT_DIR``
puts the files in one repo and the commit in another — precisely the bug this
module exists to prevent. The target repository is named by ``root``, and only by
``root``.

:func:`run` also fronts the ``uv``/``pre-commit`` shell-outs, which invoke git
internally and so inherit the same hazard one level down.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
from collections.abc import Sequence
from pathlib import Path

__all__ = [
    "LOCATION_ENV",
    "git_out",
    "pinned_env",
    "ref_exists",
    "run",
    "run_bounded",
    "upstream",
    "worktrees",
]

# The variables that relocate git's idea of "the repository". Stripped for the
# duration of every call so ``root`` is the only thing that selects a repo.
# ``GIT_CONFIG_*`` and ``GIT_CEILING_DIRECTORIES`` are deliberately *not* here:
# they change what git reads, not which repository it acts on, and the test suite
# relies on setting them.
LOCATION_ENV = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
)


def pinned_env() -> dict[str, str]:
    """The current environment minus :data:`LOCATION_ENV`."""
    return {k: v for k, v in os.environ.items() if k not in LOCATION_ENV}


def run(
    root: Path,
    argv: Sequence[str],
    *,
    capture_output: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run ``argv`` in ``root`` with the git location variables stripped.

    Never ``shell=True`` and never ``check=True``: callers decide what a non-zero
    exit means (for the ``rev-parse --verify -q`` forms it just means "no such
    ref"), and they translate the raising failures — a missing binary — into their
    own idiom. Output goes to the caller's terminal unless ``capture_output``.
    """
    return subprocess.run(
        list(argv),
        cwd=root,
        capture_output=capture_output,
        text=True,
        env=pinned_env(),
    )


def _kill_group(process: subprocess.Popen[str]) -> None:
    """Kill ``process`` and what it started, then collect it."""
    if os.name == "posix":
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    else:
        process.kill()
    process.wait()


def run_bounded(
    root: Path, argv: Sequence[str], timeout: float
) -> subprocess.CompletedProcess[str]:
    """:func:`run`, unattended: output captured, stdin closed, and a time limit.

    A command that asks a question reads end-of-file and does not wait. Past
    ``timeout`` seconds it raises :class:`subprocess.TimeoutExpired`. The command
    gets a process group of its own, killed whole on POSIX, since a launcher such as
    ``uvx`` runs the real command as a child that would outlive it. Elsewhere only the
    command itself is killed.
    """
    with subprocess.Popen(
        list(argv),
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        env=pinned_env(),
        start_new_session=True,
    ) as process:
        try:
            out, err = process.communicate(timeout=timeout)
        except BaseException:
            # Ctrl-C too: a group of its own does not get the terminal's signal.
            _kill_group(process)
            raise
    return subprocess.CompletedProcess(list(argv), process.returncode, out, err)


def git_out(root: Path, args: Sequence[str]) -> str | None:
    """Stdout of a read-only git command in ``root``, or ``None`` on any failure."""
    try:
        result = run(root, ["git", *args], capture_output=True)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def ref_exists(root: Path, ref: str) -> bool:
    """True when ``ref`` names something in the repo at ``root``."""
    return git_out(root, ["rev-parse", "--verify", "-q", ref]) is not None


def upstream(root: Path) -> str | None:
    """HEAD's upstream as ``origin/<branch>``, or ``None`` when it has none."""
    out = git_out(
        root, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"]
    )
    return (out or "").strip() or None


def worktrees(root: Path) -> list[tuple[Path, str | None]]:
    """``(path, branch)`` for each worktree of the repo at ``root``, main first.

    Parsed from ``git worktree list --porcelain``, which lists the main checkout
    first. ``branch`` is the short name, or ``None`` for a detached or bare entry.
    Empty when git cannot list them.
    """
    found: list[tuple[Path, str | None]] = []
    for block in (git_out(root, ["worktree", "list", "--porcelain"]) or "").split(
        "\n\n"
    ):
        path: str | None = None
        branch: str | None = None
        for line in block.splitlines():
            if line.startswith("worktree "):
                path = line[len("worktree ") :]
            elif line.startswith("branch refs/heads/"):
                branch = line[len("branch refs/heads/") :]
        if path is not None:
            found.append((Path(path), branch))
    return found

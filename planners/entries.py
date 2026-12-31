"""The standard Log entries the lifecycle commands write, and reading them back.

``activate``, ``set-pr``, and ``implemented`` each append a dated entry to a
plan's ``## Log``, so every plan records where its work lives and when it moved
in the same words: activated, PR opened, implemented. The entries are generated
here rather than hand-written, which is what keeps their fields the same from
plan to plan, and what lets a later command read one back. ``log`` writes the
free-form entries the same way, so their stamp comes from the clock as well.

Everything here is a pure transform of strings: no filesystem, no git, no clock.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath, PureWindowsPath

from planners.body import fenced_lines, section_span

__all__ = [
    "NO_WORKTREE",
    "WORKTREES_DIR",
    "activation_entry",
    "default_worktree",
    "ends_with_entry",
    "implemented_entry",
    "local_paths",
    "log_entry",
    "pr_entry",
    "reactivation_entry",
    "recorded_base",
    "recorded_worktree",
    "worktree_error",
]

# What the Worktree field says when the work happens in the main checkout.
NO_WORKTREE = "none (main checkout)"

# The directory a default worktree lives under.
WORKTREES_DIR = ".worktrees"

# The base branch as the activation entry records it: "- Base: `dev` at `abc1234`".
_BASE_RE = re.compile(r"^\s*-\s+Base:\s+`([^`]+)`")

# The worktree as the same entry records it: a path in backticks, or NO_WORKTREE.
_WORKTREE_RE = re.compile(r"^\s*-\s+Worktree:\s+(.+?)\s*$")

# A path that names one machine: absolute POSIX with at least two segments
# (`/tmp/x`, not a bare `/planners`), home-relative (`~/x`), or a Windows drive
# (`C:\x`). The lookbehinds keep a URL's path (`host/a/b`, `https://`) and a
# word with a slash (`and/or`, `feature/x`) out.
_LOCAL_PATH_RE = re.compile(
    r"(?<![\w.~:/\\-])/[\w.@+-]+/[^\s`'\"()<>\[\]]*"
    r"|(?<![\w/])~/[^\s`'\"()<>\[\]]+"
    r"|(?<![\w])[A-Za-z]:[\\/][^\s`'\"()<>\[\]]*"
)


# What :func:`_stamp` puts ahead of an entry's sentence.
_STAMP_RE = re.compile(r"^- \*\*[^*]+\*\* — ")


def _stamp(when: str, sentence: str) -> str:
    return f"- **{when}** — {sentence}"


def default_worktree(prefix: str, slug: str) -> str:
    """The worktree the implement skill creates for a plan.

    ``.worktrees/<NNN>-<slug>``, the plan's directory name, so plan 026's
    ``dependency-apply`` works in ``.worktrees/026-dependency-apply`` whatever
    its branch is called, and the worktree names the plan it belongs to.
    """
    return f"{WORKTREES_DIR}/{prefix}-{slug}"


def worktree_error(path: str) -> str | None:
    """Why ``path`` cannot be recorded as a worktree, or ``None`` when it can.

    A plan is a shared record, so the path must be repo-relative. An absolute
    path, in either POSIX or Windows form, or one under a home directory, names
    a single machine and is refused.
    """
    if not path.strip():
        return "the worktree path is empty"
    if (
        PurePosixPath(path).is_absolute()
        or PureWindowsPath(path).is_absolute()
        or path.startswith("~")
    ):
        return (
            f"worktree {path!r} is not repo-relative; record a path from the "
            "repo root, such as .worktrees/<name>"
        )
    return None


def activation_entry(
    when: str,
    *,
    branch: str,
    base: str | None,
    sha: str | None,
    worktree: str,
    pr: str | None,
) -> str:
    """The entry ``activate`` writes: where the work will happen.

    ``base`` is the branch the activation is committed on and ``sha`` the commit
    it sits on, HEAD before the activation commit. Either can be unknown: a
    detached HEAD has no branch, and an unborn one has no commit.
    """
    if base is None:
        where = "a detached HEAD"
    else:
        where = f"`{base}`"
    where += f" at `{sha}`" if sha else " (no commits yet)"
    return "\n".join(
        [
            _stamp(when, "Activated."),
            f"  - Branch: `{branch}`",
            f"  - Base: {where}",
            f"  - Worktree: {worktree if worktree == NO_WORKTREE else f'`{worktree}`'}",
            f"  - PR: {pr or 'pending'}",
        ]
    )


def reactivation_entry(when: str, after: str = "review") -> str:
    """The entry ``activate`` writes when a plan goes back to work on its branch.

    ``after`` names what it is coming back from: ``review``, or ``a block``.
    """
    return _stamp(when, f"Reactivated: back to active after {after}.")


def pr_entry(when: str, url: str) -> str:
    """The entry ``set-pr`` writes."""
    return _stamp(when, f"PR opened: {url}")


def implemented_entry(when: str, ahead: int | None, base: str | None) -> str:
    """The entry ``implemented`` writes, with how far the work runs past its base.

    The count is left out when it cannot be measured (no base recorded or found,
    or the base branch is not in this clone), rather than guessed.
    """
    if ahead is None or base is None:
        return _stamp(when, "Implemented.")
    noun = "commit" if ahead == 1 else "commits"
    return _stamp(when, f"Implemented: {ahead} {noun} ahead of `{base}`.")


def log_entry(when: str, note: str) -> str:
    """The entry ``log`` writes: ``note``, stamped with ``when``.

    The note's first line is the entry's sentence. Each later line is indented
    two spaces under it and otherwise kept as written, so a ``- `` line nests as
    a sub-bullet and a deeper indent nests further. Blank lines at either end are
    dropped, and trailing whitespace on every line.

    Raises ``ValueError`` when the note has no text.
    """
    lines = [line.rstrip() for line in note.strip().splitlines()]
    if not lines:
        raise ValueError("the note is empty")
    first, *rest = lines
    return "\n".join(
        [_stamp(when, first.strip()), *(f"  {line}" if line else "" for line in rest)]
    )


def ends_with_entry(log: str, entry: str) -> bool:
    """True when the last entry of the Log text ``log`` is ``entry``, stamps aside.

    An entry written again gets a new stamp, so only what follows it is compared.
    """
    wanted = entry.splitlines()
    found = log.rstrip().splitlines()[-len(wanted) :]
    stamps = [_STAMP_RE.match(lines[0]) for lines in (wanted, found) if lines]
    if len(stamps) < 2 or not all(stamps):
        return False
    wanted[0], found[0] = (_STAMP_RE.sub("", lines[0]) for lines in (wanted, found))
    return wanted == found


def local_paths(note: str) -> list[str]:
    """The machine-specific paths ``note`` names, in order, each once.

    The same rule :func:`worktree_error` applies to one path, run over free text:
    a plan is a shared record, so an absolute or home-directory path in it names
    a single machine.
    """
    # A path at the end of a clause takes its punctuation along; drop it, so the
    # same path is not reported once per spelling.
    found = (match.rstrip(".,;:!?") for match in _LOCAL_PATH_RE.findall(note))
    return list(dict.fromkeys(found))


def _recorded(text: str, pattern: re.Pattern[str]) -> str | None:
    """The first group of ``pattern``'s last match in ``text``'s Log.

    Only the ``## Log`` section is read, and nothing inside a code fence, so a
    spec that shows an example entry is not taken for the record. The last entry
    wins, so a plan activated twice (a draft reopened after it was set aside)
    reports what its current work came from. ``None`` when there is no entry.
    """
    span = section_span(text, "Log")
    if span is None:
        return None
    lines = text.splitlines()[span[0] : span[1]]
    found: str | None = None
    for line, fenced in zip(lines, fenced_lines(lines), strict=True):
        match = None if fenced else pattern.match(line)
        if match:
            found = match.group(1)
    return found


def recorded_base(text: str) -> str | None:
    """The base branch the last activation entry in ``text``'s Log recorded."""
    return _recorded(text, _BASE_RE)


def recorded_worktree(text: str) -> str | None:
    """The worktree the last activation entry in ``text``'s Log recorded.

    A repo-relative path, or :data:`NO_WORKTREE` for the main checkout.
    """
    value = _recorded(text, _WORKTREE_RE)
    return None if value is None else value.strip("`")

"""The symlinks a repo records in ``.symlinks.toml``, made in a new worktree.

``git worktree add`` carries tracked files only, so a gitignored symlink to data
kept outside git is missing from every new worktree. A repo that has recorded its
symlinks gets them made while ``planners start`` sets the worktree up.

**Another tool does the work.** The record is ``repotemplates``'s, and finding a
synced folder on a machine is that tool's job, so it is run and not imported, and
it is not a dependency of this package. ``uvx`` uses the installed one, or fetches
it. Three things about it are relied on here: the record's file name, the command,
and the fields of its JSON that :func:`_read_report` reads.

**No failure stops the run.** A dropped mount, or a question about where a drive is,
is for the user to deal with, and the branch is worth having without the symlink.
Everything that can go wrong ends in a note with the command to run by hand, output
that is not the expected JSON included.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from planners import proc

__all__ = ["COMMAND", "RECORD", "TIMEOUT", "Links", "make_links"]

RECORD = ".symlinks.toml"
COMMAND = ("uvx", "repotemplates", "symlink", "create")

# In seconds. The command reads through each symlink, and a read from a stalled
# mount can hang for many minutes. A healthy run takes under a second, and the rest
# leaves time for `uvx` to fetch the tool once.
TIMEOUT = 60.0

# How much of an unreadable answer a note quotes.
_QUOTE_LIMIT = 300

# What the tool draws around an error, whose last line is a border and no text.
_BOX = "─│╭╮╰╯"


@dataclass(frozen=True)
class Links:
    """What making the recorded symlinks came to.

    ``made`` says so in a few words, and is empty when none was. ``paths`` are the
    symlinks a note already covers.
    """

    made: str = ""
    notes: tuple[str, ...] = ()
    paths: frozenset[str] = frozenset()


@dataclass(frozen=True)
class _Row:
    """One recorded symlink, as the command reports it."""

    path: str
    state: str
    ok: bool
    required: bool
    detail: str


def _strings(value: object) -> list[str]:
    """``value`` as a list of strings; a :class:`ValueError` when it is not one."""
    if not isinstance(value, list):
        raise ValueError("not a list")
    items = [item for item in value if isinstance(item, str)]
    if len(items) != len(value):
        raise ValueError("not a list of strings")
    return items


def _read_row(value: object) -> _Row:
    if not isinstance(value, dict):
        raise ValueError("a symlink is not a table")
    path, state = value.get("path"), value.get("state")
    ok, required = value.get("ok"), value.get("required")
    if not (
        isinstance(path, str)
        and isinstance(state, str)
        and isinstance(ok, bool)
        and isinstance(required, bool)
    ):
        raise ValueError("a symlink lacks a field")
    return _Row(path, state, ok, required, "; ".join(_strings(value.get("detail"))))


def _read_report(text: str) -> tuple[list[str], list[_Row]]:
    """The record's problems and its symlinks, from the command's JSON.

    Raises :class:`ValueError` for anything else, ``json``'s own error among them.
    """
    data: object = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    rows = data.get("symlinks")
    if not isinstance(rows, list):
        raise ValueError("no list of symlinks")
    return _strings(data.get("problems")), [_read_row(row) for row in rows]


def _last_line(*texts: str) -> str:
    """The last line of the first text that has one, cut to a note's length."""
    for text in texts:
        lines = [line.strip().strip(_BOX).strip() for line in text.splitlines()]
        if lines := [line for line in lines if line]:
            return lines[-1][:_QUOTE_LIMIT]
    return "it printed nothing"


def _is_there(worktree: Path, row: _Row) -> bool:
    # Not `Path.is_symlink`, which raises before Python 3.14 when a folder on the way
    # cannot be read.
    return os.path.islink(worktree / row.path)


def _made(worktree: Path, rows: list[_Row]) -> str:
    """What was made, from the worktree: a symlink that failed its check counts."""
    there = [_is_there(worktree, row) for row in rows]
    if not any(there):
        return ""
    return f"made {'the' if all(there) else 'some of the'} recorded symlinks"


def _row_note(worktree: Path, row: _Row) -> str:
    # The command also fails for a symlink it made whose folder it cannot read, and
    # calling that one missing would send someone to make it again.
    there = _is_there(worktree, row)
    found = "is there and failed its check" if there else "was not made"
    # A symlink that reads can still fail, for being tracked in git.
    state = "" if row.state == "ok" else f" ({row.state})"
    detail = f": {row.detail}" if row.detail else ""
    return f"the recorded symlink {row.path} {found}{state}{detail}"


def make_links(worktree: Path, shown: str) -> Links:
    """Make the symlinks ``worktree``'s record names; nothing when it has no record.

    ``shown`` is the worktree as a command run from the main checkout names it.
    """
    if not (worktree / RECORD).is_file():
        return Links()
    by_hand = f"run `{shlex.join([*COMMAND, shown])}`"

    def unknown(why: str) -> Links:
        return Links(
            notes=(
                f"the symlinks {RECORD} records were not made, or not checked: "
                f"{why}; {by_hand}",
            )
        )

    try:
        result = proc.run_bounded(worktree, [*COMMAND, "--json"], TIMEOUT)
    except subprocess.TimeoutExpired:
        return unknown(
            f"no answer in {TIMEOUT:g} seconds, which a stalled mount can cause"
        )
    except OSError as exc:
        return unknown(f"cannot run {COMMAND[0]}: {exc}")

    try:
        problems, rows = _read_report(result.stdout)
    except ValueError:
        if result.returncode == 0:
            return Links(made="made the recorded symlinks")
        return unknown(_last_line(result.stderr, result.stdout))
    made = _made(worktree, rows)
    if result.returncode == 0:
        return Links(made=made)
    failed = [row for row in rows if row.required and not row.ok]
    if problems:
        return unknown("; ".join(problems))
    if not failed:
        return unknown(f"it exited {result.returncode} and named no symlink")
    return Links(
        made=made,
        notes=(
            *(_row_note(worktree, row) for row in failed),
            f"once the recorded symlinks can be made, {by_hand}",
        ),
        paths=frozenset(row.path for row in failed),
    )

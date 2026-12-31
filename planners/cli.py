"""planners CLI — the documented entry point for the plan-file lifecycle.

Commands: ``add``, ``finalize``, ``start``, ``activate``, ``set-pr``,
``implemented``, ``finish``, ``retire``, ``block``, ``log``, ``handoff``,
``conclude``, ``subplans``, ``review``, ``base``, ``remote``, ``index``, ``list``,
``schema``, and ``validate``, plus ``skill``, ``rule``, ``doc``, ``install``,
``uninstall``, and ``permissions``, which :func:`pkgskills.register` mounts from
:data:`planners.host.HOST`. Writing plan files is confined to this
module; the schema, index, body, and Log-entry transforms stay pure. Every shell-out,
here and in the modules that run git or gh for a command (``base``, ``ahead``,
``remote``, ``start``, ``finish``, ``review``), goes through :mod:`planners.proc`,
which pins it to an explicit repo root.
"""

import json
import os
import re
import secrets
import shlex
import shutil
import sys
import textwrap
import time
from collections.abc import Sequence
from dataclasses import asdict
from importlib import metadata
from pathlib import Path
from typing import Any, NamedTuple

import typer
from pkgskills import register
from typer.core import TyperGroup

from planners import aftermerge, entries, proc
from planners import ahead as ahead_mod
from planners import base as base_mod
from planners import finish as finish_mod
from planners import remote as remote_mod
from planners import review as review_mod
from planners import start as start_mod
from planners import subplans as subplans_mod
from planners.body import append_to_section, section_span, set_frontmatter_key
from planners.host import HOST
from planners.index import (
    INDEX_PATH,
    render_index,
    render_plans_table,
    sort_plans,
    tracked_cols,
)
from planners.metadata import (
    CLOSED_STATUSES,
    DIRNAME_RE,
    PLAN_FILENAME,
    PlanError,
    PlanMetadata,
    Status,
    is_plan_dirname,
    next_number,
    next_sub,
)
from planners.subplans import SUBPLANS_DIRNAME, SubplanError, SubplanMetadata
from planners.utils import (
    is_safe_slug,
    parse_frontmatter,
    parse_instant,
    pr_number,
    split_frontmatter,
)

# Commands the group lets through. `skill`, `doc`, `rule`, and `schema` only print,
# `validate` only reads the paths it is given, and `permissions` manages Claude Code
# settings rather than a repository. `index`, `list`, `base`, and `remote` name their
# repository with an argument, and check that path themselves.
_NOT_GUARDED = frozenset(
    {
        "skill",
        "doc",
        "rule",
        "schema",
        "validate",
        "permissions",
        "index",
        "list",
        "base",
        "remote",
    }
)


def _require_repository(path: Path) -> None:
    """Exit 1 unless git counts ``path`` as inside a repository's working tree.

    Asks git rather than looking for ``.git``: a stray empty ``.git`` directory
    passes a look at the filesystem, and every commit a command goes on to make
    then fails. Through :mod:`planners.proc`, so an ambient ``GIT_DIR`` cannot
    answer for a repository the user is not in. Git's own words go in the message,
    because it refuses a real repository too, for one it does not trust.
    """
    if not path.is_dir():
        reason = "it is not a directory"
    else:
        try:
            done = proc.run(
                path, ["git", "rev-parse", "--show-toplevel"], capture_output=True
            )
        except OSError:
            _err("planners needs git, which could not be run, so it changed nothing.")
            raise typer.Exit(1) from None
        if done.returncode == 0:
            return
        reason = f"git says: {done.stderr.strip()}"
    _err(
        f"planners needs a git repository and cannot use {path.resolve()}, so it "
        f"changed nothing ({reason}). There is nothing to repair here: run this from "
        "a repository, or run `git init` first."
    )
    raise typer.Exit(1)


class _RepositoryGroup(TyperGroup):
    """Refuses a command outside a git repository, once its arguments are parsed.

    By then a request for help has exited, so ``add --help`` works anywhere and a
    title that happens to read ``--help`` does not count as one. The app callback
    runs too early for that, before the subcommand's arguments are read. It is not
    in each command because ``install`` is mounted by :func:`pkgskills.register`, and
    so that a new command is covered by default.
    """

    # `typing.override` needs Python 3.12, and this package supports 3.11.
    def resolve_command(  # pyrefly: ignore[missing-override-decorator]
        self, ctx: Any, args: list[str]
    ) -> tuple[str | None, Any, list[str]]:
        name, command, rest = super().resolve_command(ctx, args)
        if command is not None and name not in _NOT_GUARDED:
            _guard(command)
        return name, command, rest


def _guard(command: Any) -> None:
    """Make ``command`` check for a repository just before it runs."""
    run = command.invoke

    def invoke(ctx: Any) -> Any:
        _require_repository(Path.cwd())
        return run(ctx)

    command.invoke = invoke


app = typer.Typer(
    cls=_RepositoryGroup,
    help="Own a repo's plan-file lifecycle: schema, CLI, and skillstub.",
    no_args_is_help=True,
)

PLANS_DIR = Path(".planners/plans")
# Deferred-numbering staging area for collision-safe batch creation: `add --defer`
# writes unnumbered plans here (no shared state), and `finalize` is the single
# serialized writer that numbers, materializes, and commits them.
STAGING_DIR = Path(".planners/staging")
INDEX_TITLE = "Plans"
# Every column set `index` can write, and therefore every rendering a tracked
# index may legitimately be in. Spelled once so the `--cols` validation and the
# staleness comparison can never drift apart — a set the check did not know
# about would make `validate` fail a correctly generated index.
INDEX_COLS = ("curated", "all")
# The widest status name, for the listings that print statuses in a column.
_STATUS_WIDTH = max(len(status.value) for status in Status)


def _version() -> str:
    try:
        return metadata.version("planners")
    except metadata.PackageNotFoundError:
        return "0+unknown"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"planners {_version()}")
        raise typer.Exit()


@app.callback()
def main_callback(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show the installed planners version and exit.",
    ),
) -> None:
    """Own a repo's plan-file lifecycle: schema, CLI, and skillstub."""


# skill, rule, doc, install, uninstall, and permissions: the shared pkgskills
# command grammar.
register(app, HOST)


def _err(message: str) -> None:
    typer.echo(message, err=True)


def _warn(message: str) -> None:
    """A non-fatal note to stderr — unlike :func:`_err`, no exit follows it."""
    typer.echo(message, err=True)


def _shown(path: Path, root: Path) -> Path:
    """``path`` relative to ``root`` when it is under it, else as given."""
    try:
        return path.relative_to(root)
    except ValueError:
        return path


def _plan_files(plans_dir: Path) -> list[Path]:
    """The ``plan.md`` of each plan dir (``NNN-slug/plan.md``), sorted by dir name.

    Each plan is a directory; iterating the plan-shaped subdirectories that
    contain a ``plan.md`` keeps stray files (the generated ``README.md`` index,
    notes) and non-plan directories out of indexing and validation.
    """
    if not plans_dir.is_dir():
        return []
    plans: list[Path] = []
    for child in sorted(plans_dir.iterdir()):
        if child.is_dir() and is_plan_dirname(child.name):
            plan = child / PLAN_FILENAME
            if plan.is_file():
                plans.append(plan)
    return plans


def _resolve_dir_plans(directory: Path) -> list[Path]:
    """The plan files a *directory* argument contributes, by resolution priority.

    1. a plan directory named directly (it holds a ``plan.md``) -> that one file;
    2. a repo root (it holds a ``.planners/plans`` tree) -> every plan under it;
    3. otherwise a container of plan dirs -> its plan-shaped subdirs, swept.

    The repo-root case (2) is what makes ``validate .`` from a checkout discover
    the plans instead of sweeping the root for top-level ``NNN-slug`` dirs (of
    which there are none) and silently matching zero files — the vacuous-pass bug.
    """
    own = directory / PLAN_FILENAME
    if own.is_file():
        return [own]
    nested = directory / PLANS_DIR
    if nested.is_dir():
        return _plan_files(nested)
    return _plan_files(directory)


class _Ref(NamedTuple):
    """What a plan reference resolved to.

    ``plan`` is the ``plan.md`` the reference names, or the umbrella's when it
    names a nested subplan, which is then ``nested``. ``label`` is the reference
    in its canonical ``NNN[x]`` form.
    """

    plan: Path
    nested: Path | None
    label: str


def _parse_ref(ref: str) -> tuple[int, str]:
    """Split a plan reference into its number and optional letter, or exit."""
    match = re.fullmatch(r"(\d+)([a-z]?)", ref.strip())
    if match is None:
        _err(f"not a plan reference: {ref!r}; use a number like 005 (or 005a).")
        raise typer.Exit(1)
    return int(match.group(1)), match.group(2)


def _find_plan(plans_dir: Path, want_id: int, want_sub: str) -> Path | None:
    """The ``plan.md`` of the plan directory numbered ``want_id`` + ``want_sub``."""
    for plan in _plan_files(plans_dir):
        parts = DIRNAME_RE.match(plan.parent.name)
        if parts is None:  # unreachable: _plan_files filters on the same pattern
            continue
        if int(parts.group(1)) == want_id and parts.group(2) == want_sub:
            return plan
    return None


def _subplan_files(plan_dir: Path) -> list[Path]:
    """The ``<letter>-<step>.md`` files under ``plan_dir``'s ``subplans/``, sorted.

    Anything else in that directory is left out, so a plan can keep notes or
    free-form files beside its subplans.
    """
    directory = plan_dir / SUBPLANS_DIRNAME
    if not directory.is_dir():
        return []
    return [
        child
        for child in sorted(directory.iterdir())
        if child.is_file() and subplans_mod.is_subplan_filename(child.name)
    ]


def _subplan_by_letter(plan_dir: Path, letter: str) -> Path | None:
    """The nested subplan ``letter`` under ``plan_dir``, or ``None``."""
    for path in _subplan_files(plan_dir):
        if path.name.startswith(f"{letter}-"):
            return path
    return None


def _resolve_ref(plans_dir: Path, ref: str) -> _Ref:
    """Resolve a reference (``5``, ``005``, ``005a``) to a plan or a nested subplan.

    The reference names a number and an optional letter; the slug is not part of
    it, so a retitled or re-slugged plan stays addressable by the number that
    identifies it. Matching is on the parsed ``(number, letter)`` pair rather than
    a string prefix, so ``5`` and ``005`` are the same plan while ``5`` never
    matches ``050-...``.

    A lettered sibling plan wins over a nested subplan with the same letter, since
    it is the one with an identity of its own.

    Exits with a CLI error when the reference is malformed or matches nothing.
    """
    want_id, want_sub = _parse_ref(ref)
    label = f"{want_id:03d}{want_sub}"
    plan = _find_plan(plans_dir, want_id, want_sub)
    if plan is not None:
        return _Ref(plan, None, label)
    if want_sub:
        umbrella = _find_plan(plans_dir, want_id, "")
        if umbrella is not None:
            nested = _subplan_by_letter(umbrella.parent, want_sub)
            if nested is not None:
                return _Ref(umbrella, nested, label)
    _err(f"no plan {label} found under {plans_dir}.")
    raise typer.Exit(1)


def _resolve_plan(plans_dir: Path, ref: str) -> Path:
    """Resolve a reference to a plan's ``plan.md``, refusing a nested subplan.

    For the commands that act on a plan as a whole. A nested subplan has no
    directory, no index row, and no activation of its own, so they have nothing
    to act on.
    """
    found = _resolve_ref(plans_dir, ref)
    if found.nested is not None:
        number, letter = found.label[:-1], found.label[-1]
        _err(
            f"{found.label} is a nested subplan of plan {number}, not a plan of "
            f"its own. `planners subplans {number} --start {letter}` and `--finish "
            f"{letter}` take it through its work, and `planners subplans {number} "
            f"--set {letter}=<status>` makes any other change of status."
        )
        raise typer.Exit(1)
    return found.plan


def _load_subplans(
    plan: Path, planned: dict[Path, str] | None = None
) -> tuple[list[SubplanMetadata], list[str]]:
    """Parse an umbrella's nested subplans: the readable ones, and the errors.

    An unreadable file is reported and left out rather than raised, so one bad
    subplan does not hide the state of the rest.

    ``planned`` holds texts that are about to be written, keyed by path. Each is
    read in place of what is on disk, a file that does not exist yet included, so
    a command can see the state it is about to create before it creates any of it.
    """
    planned = planned or {}
    paths = {*_subplan_files(plan.parent), *planned}
    metas: list[SubplanMetadata] = []
    errors: list[str] = []
    for path in sorted(paths, key=lambda found: found.name):
        try:
            text = planned.get(path)
            if text is None:
                text = path.read_text(encoding="utf-8")
            metas.append(SubplanMetadata.from_text(text, path.name))
        except (SubplanError, OSError, UnicodeDecodeError) as exc:
            errors.append(f"{path.name}: {exc}")
    return metas, errors


def _sync_subplans(
    root: Path, plan: Path, planned: dict[Path, str], *, warn: bool = True
) -> None:
    """Write ``planned`` subplan texts and the umbrella's table, as one step.

    Everything that can refuse is settled before anything is written: each
    planned text must read as a subplan, and the table must be one this command
    may write. A refusal therefore leaves every file as it was, where writing
    first would leave a subplan changed, the table stale, and no commit.
    """
    for path, text in planned.items():
        try:
            SubplanMetadata.from_text(text, path.name)
        except SubplanError as exc:
            _err(f"{_shown(path, root)}: {exc}")
            raise typer.Exit(1) from None

    metas, errors = _load_subplans(plan, planned)
    if warn:
        for error in errors:
            _warn(f"warning: {error}")

    current = plan.read_text(encoding="utf-8")
    try:
        updated = subplans_mod.write_table(current, metas)
    except ValueError as exc:
        _err(f"{_shown(plan, root)}: {exc}")
        raise typer.Exit(1) from None

    for path, text in planned.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if updated != current:
        plan.write_text(updated, encoding="utf-8")
        typer.echo(f"updated the subplan table in {_shown(plan, root)}")


def _read_plan(root: Path, path: Path) -> PlanMetadata:
    """Read plan metadata, reporting a parse failure in the CLI's usual form."""
    try:
        return PlanMetadata.from_file(path)
    except PlanError as exc:
        _err(f"cannot read {_shown(path, root)}: {exc}")
        raise typer.Exit(1) from None


def _taken(plans_dir: Path) -> list[tuple[int, str]]:
    """Every plan ``(number, letter)`` in use, read from the directory names.

    Read from names rather than frontmatter, so a plan whose frontmatter does not
    parse (skipped with a warning by :func:`_collect_metas`) still holds its
    number and letter, and the next ``add`` does not hand either out again.
    """
    if not plans_dir.is_dir():
        return []
    return [
        (int(match.group(1)), match.group(2))
        for child in plans_dir.iterdir()
        if child.is_dir() and (match := DIRNAME_RE.match(child.name))
    ]


def _umbrella(plans_dir: Path, parent: int) -> Path:
    """The ``plan.md`` of umbrella ``parent``, or exit: a subplan needs one."""
    umbrella = _find_plan(plans_dir, parent, "")
    if umbrella is None:
        _err(
            f"no umbrella plan {parent:03d} found under {PLANS_DIR}; "
            "create it first with `planners add`."
        )
        raise typer.Exit(1)
    return umbrella


def _collect_metas(plans_dir: Path) -> list[PlanMetadata]:
    """Parse every ``NNN-slug/plan.md``, skipping an unparseable file with a warning."""
    metas: list[PlanMetadata] = []
    for path in _plan_files(plans_dir):
        try:
            metas.append(PlanMetadata.from_file(path))
        except PlanError as exc:
            _err(f"warning: skipping {path}: {exc}")
    return metas


def _series(names: Sequence[str], conjunction: str) -> str:
    """The names as prose: ``a``, ``a or b``, ``a, b, or c``."""
    if len(names) < 3:
        return f" {conjunction} ".join(names)
    return f"{', '.join(names[:-1])}, {conjunction} {names[-1]}"


def _status_help(verb: str) -> str:
    """Help for a ``--status`` option that :func:`_statuses` reads."""
    accepted = _series(["all", *Status], "or")
    default = _series(review_mod.DEFAULT_STATUSES, "and")
    return f"Statuses to {verb} (repeatable): {accepted}. Default: {default}."


def _statuses(values: list[str] | None) -> tuple[Status, ...]:
    """The statuses a ``--status`` option names, or exit: open ones when none given.

    ``all`` stands alone and means every status; a repeat counts once.
    """
    if not values:
        return review_mod.DEFAULT_STATUSES
    names = [value.strip() for value in values]
    if "all" in names:
        if len(names) > 1:
            _err("--status all cannot be combined with other statuses.")
            raise typer.Exit(1)
        return tuple(Status)
    try:
        return tuple(dict.fromkeys(Status(name) for name in names))
    except ValueError:
        allowed = ", ".join(["all", *(s.value for s in Status)])
        _err(f"invalid --status {values!r}; use one of: {allowed}.")
        raise typer.Exit(1) from None


def _git(root: Path, args: list[str], *, rerun: bool = False) -> None:
    """Run a git command in ``root``, with arguments as a list (never shell=True).

    ``root`` is explicit rather than inherited from the process directory, and
    :func:`planners.proc.run` strips the git location variables — an ambient
    ``GIT_DIR`` would otherwise redirect the commit into a *different* repository
    while the plan files stayed uncommitted here. The guard in
    :func:`_guard_base_branch` already describes ``root`` and nothing else, so
    pinning the commit the same way keeps the two talking about one repo.

    Converts the usual failure modes — git missing, an unusable ``root``, or a
    non-zero exit (e.g. not a git worktree, or no commit identity configured) —
    into a clear CLI error instead of a traceback.

    Pinning to ``root`` is what makes that last case possible: ``cwd=root`` fails
    in its own right if the directory has gone away or become unreadable, and a
    missing directory raises the *same* ``FileNotFoundError`` as a missing git
    binary. ``root.is_dir()`` separates the two, so the message names the real
    cause instead of sending the user to install a git they already have.

    ``rerun`` is for a command that has no ``--no-commit`` and finishes a failed
    commit when it is run again, so the message says that in its place.
    """
    try:
        result = proc.run(root, ["git", *args])
    except FileNotFoundError:
        if root.is_dir():
            instead = "" if rerun else " or re-run with --no-commit"
            _err(f"git not found on PATH; install git{instead}.")
        else:
            _err(f"cannot run git: {root} is no longer a directory.")
        raise typer.Exit(1) from None
    except OSError as exc:
        _err(f"cannot run git in {root}: {exc}")
        raise typer.Exit(1) from None
    if result.returncode != 0:
        joined = " ".join(args)
        then = (
            "the change is still in the plan files. Fix what stopped the commit, "
            "then run the same command again."
            if rerun
            else "the plan file was written — commit it manually or use --no-commit."
        )
        _err(f"`git {joined}` failed (exit {result.returncode}); {then}")
        raise typer.Exit(1)


def _commit(
    root: Path, message: str, paths: Sequence[Path], *, rerun: bool = False
) -> None:
    """Stage ``paths`` (under ``root``) and commit them, and only them.

    The pathspec keeps anything else the user had already staged out of the
    plan's commit; it stays staged, as it was. ``rerun`` is :func:`_git`'s.
    """
    specs = [str(path.relative_to(root)) for path in paths]
    _git(root, ["add", *specs], rerun=rerun)
    _git(root, ["commit", "-m", message, "--", *specs], rerun=rerun)


def _guard_base_branch(
    root: Path,
    action: str,
    *,
    allow_branch: bool,
    mainline: base_mod.Mainline | None = None,
) -> None:
    """Refuse to commit ``action`` when HEAD is off the repo's mainline.

    The plan-file convention is that ``add``/``activate`` commits land on the
    mainline *before* a feature branch exists, so the plan is recorded there even
    if the branch never merges. That ordering used to live only in the implement
    skill's prose, which a session can ignore — and did, leaving both commits
    reachable only from the branch. This is the enforcement.

    Deliberately quiet in every ambiguous case: :func:`base.guard_message`
    returns ``None`` for an unresolvable repo, a repo with no commits, or a HEAD
    already on the mainline, so the guard only speaks when the failure is
    demonstrable. ``--allow-branch`` is the escape hatch for a repo whose mainline
    genuinely is not detectable by name. ``mainline`` is a detection the caller
    made, with nothing since that moved HEAD; without one, the guard detects.
    """
    if allow_branch:
        return
    if mainline is None:
        mainline = base_mod.detect(root)
    message = base_mod.guard_message(mainline, action)
    if message is None:
        return
    _err(f"error: {message}")
    raise typer.Exit(1)


def _index_document(
    metas: list[PlanMetadata], cols: str, slug: str | None = None
) -> str:
    """Assemble the index document from already-parsed plan metadata.

    The one place that assembly happens: :func:`_refresh_index` writes it, and
    :func:`_index_is_stale` compares the tracked file against it in each column
    set, parsing the plans once rather than once per rendering. ``slug`` is
    :func:`planners.remote.github_slug` for the repo, read once by the caller,
    so the write and the comparison link the same branches.
    """
    return render_index(INDEX_TITLE, render_plans_table(metas, cols=cols, slug=slug))


def _index_is_stale(repo_root: Path) -> bool:
    """True when the tracked index disagrees with a fresh render (or is absent).

    What "stale" catches, in order of how often it happens: a plan edited without
    reindexing, and a local merge — the index carries ``merge=union`` (see
    :data:`planners.host.INDEX_ATTR`), which resolves rather than conflicting and
    never loses a row, but can leave a row duplicated when both sides rewrote the
    same one. Union's repair is a regeneration, and this is what notices one is
    due.

    Compared against **every** column set ``index`` can write, not just the
    default: ``--cols all`` is a first-class option, so a wide index is a
    legitimate tracked state. Checking only the curated rendering would report
    such a repo stale on every commit, with no edit able to fix it — a gate that
    fires on correct input is worse than no gate.
    """
    index = repo_root / INDEX_PATH
    if not index.is_file():
        return True
    try:
        current = index.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return True
    metas = _collect_metas(repo_root / PLANS_DIR)
    slug = remote_mod.github_slug(repo_root)
    return all(current != _index_document(metas, cols, slug) for cols in INDEX_COLS)


def _repo_root_of(plan: Path) -> Path | None:
    """The repo root owning ``plan``, from its ``.planners/plans/<dir>/plan.md`` shape.

    Lets ``validate`` check the index even when it is handed individual plan
    files — which is exactly how the pre-commit hook calls it (``files:`` matches
    plan paths, and pre-commit passes the matched filenames, never a root).
    Returns ``None`` for anything not in that layout, so a plan file elsewhere
    is not checked against an index it was never rendered into.
    """
    # The path as given first, so a root that was spelled relatively is reported
    # that way. Resolved second: `validate .` from inside `.planners/plans/` names
    # a plan by a path too short to show the layout it sits in.
    for parents in (plan.parents, plan.resolve().parents):
        if (
            len(parents) >= 4
            and parents[1].name == PLANS_DIR.name
            and parents[2].name == PLANS_DIR.parent.name
        ):
            return parents[3]
    return None


def _refresh_index(repo_root: Path, cols: str | None = None) -> Path:
    """Regenerate ``.planners/README.md`` (title + plans table) from frontmatter.

    ``cols`` names the column set to write, which is ``index --cols``'s to say.
    Left out, the index keeps the set it is already in, ``curated`` for a new
    one: a wide index is a tracked state ``validate`` accepts, so a lifecycle
    command that refreshes one must not narrow it on the way.
    """
    index = repo_root / INDEX_PATH
    if cols is None:
        try:
            cols = tracked_cols(index.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            cols = "curated"
    metas = _collect_metas(repo_root / PLANS_DIR)
    index.parent.mkdir(parents=True, exist_ok=True)
    slug = remote_mod.github_slug(repo_root)
    index.write_text(_index_document(metas, cols, slug), encoding="utf-8")
    return index


def _append_log(text: str, entry: str) -> str:
    """``text`` with ``entry`` appended to its ``## Log``.

    A plan with no Log gets one ahead of ``## Handoff`` and ``## Retrospective``,
    the two sections that close a plan, so the Log reads in the order it was
    written whichever command writes the first entry.
    """
    return append_to_section(text, "Log", entry, before=("Handoff", "Retrospective"))


def _now() -> str:
    """Current local time as an ISO-8601 string (keeps the clock out of import)."""
    from datetime import datetime

    return datetime.now().astimezone().isoformat(timespec="seconds")


def _render_staged_plan(slug: str, title: str, branch: str) -> str:
    """A deferred plan's text: conformant frontmatter with the ``id`` left blank.

    Identical to a normal plan except ``id:`` is empty — the number is assigned by
    :func:`finalize`, the single serialized writer, so concurrent ``add --defer``
    creators share no state and cannot race on numbering. The body (the title
    heading, and any ``## Plan`` the creator appends before finalize) is preserved
    verbatim when the plan is materialized.
    """
    branch_line = f"branch: {branch}" if branch else "branch:"
    return (
        "---\n"
        "id:\n"
        f"slug: {slug}\n"
        "status: draft\n"
        f"{branch_line}\n"
        f"created: {_now()}\n"
        "concluded:\n"
        "pr:\n"
        "---\n"
        "\n"
        f"# {title}\n"
    )


def _created_key(value: str | None) -> tuple[int, float]:
    """Sort key for a staged plan's ``created``: present-and-parseable first.

    Returns ``(0, instant)`` for a parseable timestamp (older instant sorts first,
    so it takes the lower number) and ``(1, 0.0)`` for a missing or malformed one,
    which sorts last. Comparing the parsed instant — not the raw string — keeps
    ordering correct across plans written under different UTC offsets.
    """
    instant = parse_instant(value)
    return (0, instant) if instant is not None else (1, 0.0)


def _collect_staged(staging: Path) -> list[tuple[Path, dict[str, str | None], str]]:
    """Read staged (deferred) plans, ordered by ``created`` then directory name.

    Each staged plan directory contributes ``(dir, frontmatter, body)``. Ordering
    by ``created`` reproduces the numbering a sequence of foreground ``add`` calls
    would have produced, independent of the filesystem's iteration order. The
    directory name breaks a tie within one second: ``add --defer`` leads it with
    the staging time in nanoseconds, so the tie follows the order of staging.
    """
    if not staging.is_dir():
        return []
    staged: list[tuple[Path, dict[str, str | None], str]] = []
    for child in sorted(staging.iterdir()):
        if not child.is_dir():
            continue
        plan = child / PLAN_FILENAME
        if not plan.is_file():
            continue
        try:
            text = plan.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            _err(f"cannot read staged plan {child.name!r}: {exc}")
            raise typer.Exit(1) from None
        fm, body = split_frontmatter(text)
        data = parse_frontmatter(fm) if fm is not None else {}
        staged.append((child, data, body))
    staged.sort(key=lambda item: (_created_key(item[1].get("created")), item[0].name))
    return staged


def _git_status_porcelain(root: Path, *paths: Path) -> str | None:
    """``git status --porcelain`` for ``root`` (empty = clean), or ``None`` on error.

    Goes through :func:`planners.proc.run` so the location variables are stripped:
    the self-check must report on the repo ``finalize`` just committed to, not on
    whatever an ambient ``GIT_DIR`` points at.

    ``paths`` narrows the report to those pathspecs, which is what lets a caller ask
    whether *one* file is committed without caring about the rest of the tree.
    """
    args = ["status", "--porcelain"]
    if paths:
        args += ["--", *(str(p) for p in paths)]
    out = proc.git_out(root, args)
    # Only the end is stripped: a leading space is the first line's status column.
    return None if out is None else out.rstrip()


def _is_unmodified(root: Path, path: Path) -> bool:
    """True when ``path`` has no staged or unstaged changes against ``HEAD``.

    Distinguishes "already done and committed" from "written by an earlier run that
    then failed to commit" — the two states that frontmatter alone cannot tell apart.
    An unreadable git state (no repo, no git binary) reports unmodified: the caller's
    next step surfaces that failure with a better message than this check could.
    """
    try:
        spec = path.relative_to(root)
    except ValueError:
        spec = path
    return not _git_status_porcelain(root, spec)


def _frontmatter_at_head(root: Path, path: Path) -> dict[str, str | None]:
    """A plan or subplan file's frontmatter as ``HEAD`` has it; empty if unreadable.

    Tells a run that wrote a field and failed to commit, where ``HEAD`` still has
    the old value, from a later edit to a file ``HEAD`` already has that value in.
    """
    # `./` reads the path from `root`. Bare, git reads it from the top of the
    # repository, and finds nothing when `root` is a directory below that.
    text = proc.git_out(root, ["show", f"HEAD:./{path.relative_to(root).as_posix()}"])
    if text is None:
        return {}
    frontmatter, _ = split_frontmatter(text)
    return parse_frontmatter(frontmatter) if frontmatter is not None else {}


def _activation_committed(root: Path, plan: Path, branch: str | None) -> bool:
    """True when ``HEAD`` already has ``plan`` active on ``branch``."""
    head = _frontmatter_at_head(root, plan)
    return head.get("status") == Status.active.value and head.get("branch") == branch


def _resuming(
    root: Path, path: Path, status: Status, want: Status, *, no_commit: bool
) -> bool:
    """True when an earlier run wrote ``want`` to ``path`` and then failed to commit.

    A rejecting hook or a missing commit identity leaves the file reading ``want``
    with its change uncommitted. The command that wrote it finishes that commit on
    a re-run rather than refusing a status it set itself. A file ``HEAD`` already
    has as ``want`` is not that run, and an edit to it is not a change to commit.
    """
    return (
        status == want
        and not no_commit
        and not _is_unmodified(root, path)
        and _frontmatter_at_head(root, path).get("status") != want.value
    )


def _finalize_self_check(
    root: Path,
    finalized: list[tuple[int, str, Path]],
    start_id: int,
    *,
    committed: bool,
) -> None:
    """Verify a finalize run landed cleanly; report and exit non-zero if not.

    The sole serialized writer self-checks the invariants the batch flow promises,
    so a batch never silently leaves a half-finished or mis-numbered state: every
    new plan validates, the numbers are sequential from ``start_id`` with no gaps
    or reuse, the staging area is drained, the index matches a fresh render, and —
    in commit mode — the git tree is clean.
    """
    problems: list[str] = []

    expected = list(range(start_id, start_id + len(finalized)))
    actual = [plan_id for plan_id, _, _ in finalized]
    if actual != expected:
        problems.append(f"numbers not sequential: expected {expected}, got {actual}")

    for _, _, plan_dir in finalized:
        plan = plan_dir / PLAN_FILENAME
        if not plan.is_file():
            problems.append(f"missing materialized plan: {plan_dir}")
            continue
        try:
            errs = PlanMetadata.from_file(plan).validate()
        except PlanError as exc:
            problems.append(f"{plan}: {exc}")
            continue
        problems.extend(f"{plan}: {err}" for err in errs)

    staging = root / STAGING_DIR
    leftover: list[str] = (
        [p.name for p in staging.iterdir()] if staging.is_dir() else []
    )
    if leftover:
        problems.append(f"staging not drained: {sorted(leftover)}")

    if _index_is_stale(root):
        problems.append("index is stale (does not match a fresh render)")

    if committed:
        dirty = _git_status_porcelain(root)
        if dirty is None:
            problems.append("could not check git status")
        elif dirty:
            # Scope "clean" to the plan files finalize manages: a stray untracked
            # file elsewhere in the repo is not this command's concern, only an
            # uncommitted staging leftover or plan/index change would be.
            plan_dirty = [line for line in dirty.splitlines() if ".planners" in line]
            if plan_dirty:
                joined = "\n".join(plan_dirty)
                problems.append(f"uncommitted plan changes after commit:\n{joined}")

    if problems:
        _err("self-check FAILED:")
        for problem in problems:
            _err(f"  - {problem}")
        raise typer.Exit(1)
    typer.echo("self-check OK")


def _add_nested(
    root: Path,
    slug: str,
    parent: int,
    *,
    title: str,
    branch: str,
    letter: str | None,
    needs: Sequence[str] = (),
    allow_branch: bool,
    no_commit: bool,
) -> None:
    """Scaffold ``subplans/<letter>-<slug>.md`` under umbrella ``parent``.

    The subplan gets its minimal frontmatter and a back-link, and the umbrella's
    table gets its row, in the same step. The index is not touched: a nested
    subplan has no row there.

    The commit follows the umbrella. One that is not yet ``active`` lives on the
    mainline, so the guard applies as it does to ``add``. An ``active`` one has a
    branch where its work is, and a subplan added during that work belongs there.
    """
    umbrella = _umbrella(root / PLANS_DIR, parent)
    meta = _read_plan(root, umbrella)
    if meta.status in CLOSED_STATUSES:
        _err(f"plan {meta.prefix} is {meta.status}; it is closed.")
        raise typer.Exit(1)

    taken = {path.name[0]: path.name for path in _subplan_files(umbrella.parent)}
    if letter is None:
        try:
            letter = next_sub(list(taken))
        except ValueError as exc:
            _err(str(exc))
            raise typer.Exit(1) from None
    elif not re.fullmatch(r"[a-z]", letter):
        _err(f"--letter must be a single letter a-z, got {letter!r}.")
        raise typer.Exit(1)
    elif letter in taken:
        # Letters are fixed once assigned, so a taken one is never handed out
        # again, and nothing is renamed to make room.
        _err(f"letter {letter!r} is already taken by {taken[letter]}.")
        raise typer.Exit(1)

    # The letters as given, not as parsed back from the rendered line, where a
    # value holding a comma would read as two entries and pass.
    problems = SubplanMetadata(
        letter=letter, step=slug, status=Status.draft, needs=tuple(needs)
    ).validate()
    if problems:
        for problem in problems:
            _err(f"--needs: {problem}.")
        raise typer.Exit(1)

    if not no_commit and meta.status != Status.active:
        _guard_base_branch(root, "plan [add]", allow_branch=allow_branch)

    path = umbrella.parent / SUBPLANS_DIRNAME / f"{letter}-{slug}.md"
    text = subplans_mod.render_subplan(title, meta.title, branch, needs)
    if needs:
        try:
            subplans_mod.phases(_load_subplans(umbrella, {path: text})[0])
        except ValueError as exc:
            _err(f"--needs: {exc}.")
            raise typer.Exit(1) from None
    _sync_subplans(root, umbrella, {path: text})
    typer.echo(f"wrote {path.relative_to(root)}")
    # A later subplan can be named before it exists, so this is not a refusal,
    # but `planners subplans` fails until it does.
    for need in needs:
        if need not in taken:
            _warn(f"warning: --needs {need}: no subplan has that letter yet.")

    if no_commit:
        return

    _commit(
        root,
        f"plan [add]: {meta.prefix}{letter} - {slug}",
        [path, umbrella],
    )


@app.command()
def add(
    slug: str = typer.Argument(..., help="kebab-case plan slug."),
    title: str | None = typer.Option(None, "--title", help="Fill the # Title heading."),
    branch: str | None = typer.Option(
        None, "--branch", help="Fill the branch: field at creation."
    ),
    parent: int | None = typer.Option(
        None,
        "--parent",
        help="Umbrella plan number. With --nested, scaffold a nested subplan file "
        "under it; without, a lettered sibling plan (e.g. 010a).",
    ),
    nested: bool = typer.Option(
        False,
        "--nested",
        help="With --parent: write subplans/<letter>-<slug>.md inside the umbrella's "
        "directory and add its row to the umbrella's table.",
    ),
    letter: str | None = typer.Option(
        None,
        "--letter",
        help="With --nested: the letter to take (default: the next free one, "
        "starting at a).",
    ),
    needs: list[str] | None = typer.Option(
        None,
        "--needs",
        help="With --nested: a letter this subplan depends on, written to its needs: "
        "line. Repeatable.",
    ),
    defer: bool = typer.Option(
        False,
        "--defer",
        help="Stage an unnumbered plan under .planners/staging for collision-safe "
        "batch creation; number it later with `planners finalize`.",
    ),
    allow_branch: bool = typer.Option(
        False,
        "--allow-branch",
        help="Commit the plan even though HEAD is off the repo's mainline "
        "(dev/default branch), which normally refuses.",
    ),
    no_commit: bool = typer.Option(
        False, "--no-commit", help="Write only — no index refresh, no commit."
    ),
) -> None:
    """Scaffold a conformant plan file; by default refresh the index and commit."""
    if not is_safe_slug(slug):
        _err(f"unsafe slug: {slug!r}; use kebab-case with no '/', '..', or null bytes.")
        raise typer.Exit(1)

    root = Path.cwd()

    if nested and parent is None:
        _err("--nested needs --parent <NNN>: a nested subplan lives in its umbrella.")
        raise typer.Exit(1)
    if letter is not None and not nested:
        _err("--letter applies to --nested subplans only.")
        raise typer.Exit(1)
    if needs and not nested:
        _err("--needs applies to --nested subplans only.")
        raise typer.Exit(1)
    if nested and defer:
        _err(
            "--defer cannot be combined with --nested: a nested subplan takes a "
            "letter from its umbrella, not a number from `finalize`."
        )
        raise typer.Exit(1)
    if nested and parent is not None:
        _add_nested(
            root,
            slug,
            parent,
            title=title or "",
            branch=branch or "",
            letter=letter,
            needs=needs or (),
            allow_branch=allow_branch,
            no_commit=no_commit,
        )
        return

    # Guard before writing anything, so a refusal leaves no half-scaffolded plan
    # directory behind — the same ordering the unsafe-slug check above relies on.
    # Only the committing paths are guarded: --no-commit and --defer write no
    # commit, so there is nothing for a branch to strand.
    if not no_commit and not defer:
        _guard_base_branch(root, "plan [add]", allow_branch=allow_branch)

    if defer:
        # Deferred creation: write an unnumbered plan into a per-creator staging
        # directory with no commit and no shared state, so any number of concurrent
        # `add --defer` creators can run in parallel. `finalize` is the single
        # serialized writer that orders, numbers, and commits the batch.
        if parent is not None:
            _err(
                "--defer cannot be combined with --parent: a subplan is numbered "
                "against its umbrella, which `finalize` does not assign."
            )
            raise typer.Exit(1)
        staging = root / STAGING_DIR
        staging.mkdir(parents=True, exist_ok=True)
        # The directory name leads with the staging time in nanoseconds,
        # zero-padded, so sorting by name follows the order of staging: finalize
        # breaks a tie on `created`, which has whole-second precision, by name.
        # A random token after it keeps two creators picking the same slug from
        # colliding on the directory name (the number, and any slug clash, are
        # resolved at finalize, the sole writer).
        staged_dir = staging / f"{time.time_ns():019d}-{secrets.token_hex(4)}-{slug}"
        if staged_dir.exists():
            _err(f"staging collision at {staged_dir.relative_to(root)}; retry.")
            raise typer.Exit(1)
        staged_dir.mkdir(parents=True)
        staged_path = staged_dir / PLAN_FILENAME
        staged_path.write_text(
            _render_staged_plan(slug, title or "", branch or ""), encoding="utf-8"
        )
        typer.echo(
            f"staged {staged_path.relative_to(root)} "
            "(assign its number with `planners finalize`)"
        )
        return

    plans_dir = root / PLANS_DIR
    taken = _taken(plans_dir)
    if parent is None:
        # Top-level plan: next free number, no subplan letter.
        plan_id, sub = next_number([number for number, _ in taken]), ""
    else:
        # Subplan: share the umbrella's number and take the next free letter. The
        # umbrella must already exist — a subplan with no umbrella is invalid.
        _umbrella(plans_dir, parent)
        plan_id = parent
        try:
            sub = next_sub([letter for number, letter in taken if number == parent])
        except ValueError as exc:
            _err(str(exc))
            raise typer.Exit(1) from None

    prefix = f"{plan_id:03d}{sub}"
    plan_dir = plans_dir / f"{prefix}-{slug}"
    if plan_dir.exists():
        _err(f"refusing to overwrite existing plan: {plan_dir.relative_to(root)}")
        raise typer.Exit(1)
    plan_dir.mkdir(parents=True)
    path = plan_dir / PLAN_FILENAME

    meta = PlanMetadata(
        id=plan_id,
        slug=slug,
        sub=sub,
        status=Status.draft,
        branch=branch or "",
        created=_now(),
        concluded="",
        pr="",
        title=title or "",
    )
    path.write_text(meta.render(), encoding="utf-8")
    typer.echo(f"wrote {path.relative_to(root)}")

    if no_commit:
        return

    readme = _refresh_index(root)
    _commit(root, f"plan [add]: {prefix} - {slug}", [path, readme])


@app.command()
def finalize(
    allow_branch: bool = typer.Option(
        False,
        "--allow-branch",
        help="Commit the batch even though HEAD is off the repo's mainline "
        "(dev/default branch), which normally refuses.",
    ),
    no_commit: bool = typer.Option(
        False,
        "--no-commit",
        help="Materialize and refresh the index, but don't commit.",
    ),
) -> None:
    """Number, materialize, and commit staged (deferred) plans in ``created`` order.

    The single serialized writer behind ``add --defer``: it orders the staged
    plans by ``created``, assigns the next sequential numbers, moves each into
    ``.planners/plans/<NNN>-<slug>/`` (sidecar files included), refreshes the
    index, commits the batch in one commit, and then runs a self-check. Being
    the sole writer, it cannot race on numbering or the commit.
    """
    root = Path.cwd()

    # Guard before materializing: a refusal must leave the batch staged and
    # recoverable, not half-moved out of staging with no commit to show for it.
    if not no_commit:
        _guard_base_branch(root, "plan [add]", allow_branch=allow_branch)

    staging = root / STAGING_DIR
    staged = _collect_staged(staging)
    if not staged:
        _err(f"no staged plans under {STAGING_DIR}; nothing to finalize.")
        raise typer.Exit(1)

    plans_dir = root / PLANS_DIR
    start_id = next_number([number for number, _ in _taken(plans_dir)])

    # Pass 1 — validate and resolve every staged plan WITHOUT touching the
    # filesystem. A bad entry aborts the batch before any plan is moved out of
    # staging, so a later failure can't strand earlier plans materialized-but-
    # uncommitted (the partial-batch hazard the single commit avoids, one step
    # earlier). Constructing the meta is pure, so it belongs in this pass too.
    resolved: list[tuple[PlanMetadata, str, Path, Path]] = []
    seen_slugs: set[str] = set()
    for offset, (src_dir, data, body) in enumerate(staged):
        slug = data.get("slug") or ""
        if not is_safe_slug(slug):
            _err(
                f"staged plan {src_dir.name!r} has an unsafe or missing slug "
                f"{slug!r}; fix it under {STAGING_DIR} and re-run."
            )
            raise typer.Exit(1)
        created = data.get("created") or ""
        if not created:
            _err(
                f"staged plan {src_dir.name!r} has no created timestamp; it cannot "
                "be ordered. Fix it and re-run."
            )
            raise typer.Exit(1)
        raw_status = data.get("status") or "draft"
        try:
            status = Status(raw_status)
        except ValueError:
            _err(f"staged plan {src_dir.name!r} has invalid status {raw_status!r}.")
            raise typer.Exit(1) from None

        plan_id = start_id + offset
        plan_dir = plans_dir / f"{plan_id:03d}-{slug}"
        if plan_dir.exists():
            _err(f"refusing to overwrite existing plan: {plan_dir.relative_to(root)}")
            raise typer.Exit(1)
        if slug in seen_slugs:
            # Numbering keeps them distinct, but two same-slug dirs is worth a heads-up.
            _warn(
                f"note: duplicate slug {slug!r} in this batch (kept distinct by number)"
            )
        seen_slugs.add(slug)

        meta = PlanMetadata(
            id=plan_id,
            slug=slug,
            status=status,
            branch=data.get("branch", "") or "",
            created=created,
            concluded=data.get("concluded", "") or "",
            pr=data.get("pr", "") or "",
        )
        # Validate the exact text pass 2 will write, so a value the self-check
        # would reject (an unparseable `created`, say) stops the batch here,
        # while every plan is still in staging and a re-run can find it.
        try:
            problems = PlanMetadata.from_text(
                meta.render_frontmatter() + body, dirname=plan_dir.name
            ).validate()
        except PlanError as exc:
            problems = [str(exc)]
        if problems:
            _err(
                f"staged plan {src_dir.name!r} is not valid: {'; '.join(problems)}. "
                "Fix it and re-run."
            )
            raise typer.Exit(1)
        resolved.append((meta, body, src_dir, plan_dir))

    # Pass 2 — materialize: every entry is validated, so this only moves files.
    finalized: list[tuple[int, str, Path]] = []
    for meta, body, src_dir, plan_dir in resolved:
        plan_dir.mkdir(parents=True)
        # Preserve the creator's body (title + any drafted ## Plan) verbatim; only
        # the frontmatter is re-rendered, now that the id is known.
        (plan_dir / PLAN_FILENAME).write_text(
            meta.render_frontmatter() + body, encoding="utf-8"
        )
        for child in sorted(src_dir.iterdir()):
            if child.name != PLAN_FILENAME:
                shutil.move(str(child), str(plan_dir / child.name))
        (src_dir / PLAN_FILENAME).unlink()
        src_dir.rmdir()
        finalized.append((meta.id, meta.slug, plan_dir))
        typer.echo(f"numbered {src_dir.name} -> {plan_dir.relative_to(root)}")

    # Drop the staging root once drained (leave it if anything unexpected remains).
    if staging.is_dir() and not any(staging.iterdir()):
        staging.rmdir()

    readme = _refresh_index(root)

    if no_commit:
        typer.echo(f"finalized {len(finalized)} plan(s) (no commit)")
        _finalize_self_check(root, finalized, start_id, committed=False)
        return

    # One commit for the whole batch: atomic at the commit boundary. A mid-batch
    # per-plan commit loop could land some plans and strand the rest materialized
    # but uncommitted with no diagnostic; a single commit instead either lands the
    # whole batch or leaves every plan in the same recoverable "written, not yet
    # committed" state (the documented `add` trade-off, applied uniformly).
    paths = [*(plan_dir for _, _, plan_dir in finalized), readme]
    first, last = finalized[0][0], finalized[-1][0]
    message = (
        f"plan [add]: {first:03d} - {finalized[0][1]}"
        if len(finalized) == 1
        else f"plan [add]: {first:03d}-{last:03d} ({len(finalized)} plans)"
    )
    _commit(root, message, paths)
    typer.echo(f"finalized and committed {len(finalized)} plan(s)")
    _finalize_self_check(root, finalized, start_id, committed=True)


@app.command()
def activate(
    ref: str = typer.Argument(
        ..., help="Plan number, e.g. 005 (or 005a for a subplan)."
    ),
    branch: str | None = typer.Option(
        None,
        "--branch",
        help="Branch name to record; defaults to feature/<NNN>-<slug>. An "
        "already-filled branch: field is left alone, with a warning.",
    ),
    worktree: str | None = typer.Option(
        None,
        "--worktree",
        help="Repo-relative worktree path to record in the Log entry; defaults to "
        ".worktrees/<NNN>-<slug>.",
    ),
    no_worktree: bool = typer.Option(
        False,
        "--no-worktree",
        help="Record that the work happens in the main checkout, not a worktree.",
    ),
    allow_branch: bool = typer.Option(
        False,
        "--allow-branch",
        help="Commit the activation even though HEAD is off the repo's mainline "
        "(dev/default branch), which normally refuses.",
    ),
    no_commit: bool = typer.Option(
        False, "--no-commit", help="Write only — no index refresh, no commit."
    ),
) -> None:
    """Flip a plan to active, fill its branch, log where the work is, and commit.

    The activation commit belongs on the mainline, *before* the feature branch
    exists, so the plan is recorded there even if the branch never lands. That
    ordering was previously prose in two skills instructing a hand-edit of the
    frontmatter — which is why the ``plan [activate]`` subjects in this repo's own
    history disagree with each other, and why no guard could cover the step. Both
    problems are the same problem: there was no code to put them in.

    The activation appends a standard entry to the plan's Log naming the branch,
    the base and the commit it starts from, the worktree, and the PR, so the plan
    file says where its work lives without anyone rebuilding it from git.

    A plan in ``implemented`` that review sends back is reactivated the same way,
    on its feature branch: that return is not guarded, and it logs a short
    ``Reactivated`` entry instead. So is a plan blocked after an earlier activation,
    when this runs on the branch it records.
    """
    _activate(
        Path.cwd(),
        ref,
        branch=branch,
        worktree=worktree,
        no_worktree=no_worktree,
        allow_branch=allow_branch,
        no_commit=no_commit,
    )


def _back_from_block(root: Path, meta: PlanMetadata, plan: Path) -> bool:
    """True for a blocked plan, activated before, on the feature branch it records.

    Its work is on that branch, so the return belongs there. Coming back on the
    mainline instead would add an activation entry the branch's Log conflicts with
    at merge. A plan never activated has no such branch yet, and stays guarded.
    """
    if meta.status != Status.blocked or not meta.branch:
        return False
    mainline = base_mod.detect(root)
    if mainline.on_mainline or mainline.current != meta.branch:
        return False
    return entries.recorded_base(plan.read_text(encoding="utf-8")) is not None


def _activate(
    root: Path,
    ref: str,
    *,
    branch: str | None = None,
    worktree: str | None = None,
    no_worktree: bool = False,
    allow_branch: bool = False,
    no_commit: bool = False,
) -> None:
    """The work of ``activate``, on the plan under ``root``; ``start`` calls it too."""
    if worktree is not None and no_worktree:
        _err("--worktree and --no-worktree cannot be combined.")
        raise typer.Exit(1)
    if worktree is not None:
        problem = entries.worktree_error(worktree)
        if problem is not None:
            _err(f"error: {problem}.")
            raise typer.Exit(1)

    # Resolve and validate before the branch guard, the ordering `add` uses for its
    # slug check. A closed plan is closed on every branch, so leading with the branch
    # would send the user to switch branches and only then learn the real blocker.
    path = _resolve_plan(root / PLANS_DIR, ref)
    meta = _read_plan(root, path)

    if meta.status in CLOSED_STATUSES:
        _err(
            f"plan {meta.prefix} is {meta.status}; it is closed. Reopen it by setting "
            "status: draft (or inactive) if the work is genuinely resuming."
        )
        raise typer.Exit(1)

    # An empty branch: is pending, so fill it; a populated one is the user's answer
    # and is never overwritten (--branch on an already-filled plan is a no-op, said
    # aloud so it is not taken for a change). The default carries the plan number,
    # so the branch's suffix is the worktree's name, .worktrees/<NNN>-<slug>.
    if branch is not None and meta.branch and branch != meta.branch:
        _warn(
            f"warning: plan {meta.prefix} already records branch {meta.branch}; "
            f"--branch {branch} is ignored. To change it, edit the branch: field and "
            "run the index before committing."
        )
    new_branch = meta.branch or branch or f"feature/{meta.prefix}-{meta.slug}"
    unchanged = meta.status == Status.active and new_branch == meta.branch
    # A plan going back to work on its feature branch, where review or a block left
    # it. That return is not guarded, and it writes no second activation entry.
    from_block = _back_from_block(root, meta, path)
    from_review = meta.status == Status.implemented
    returning = from_review or from_block

    # The worktree is recorded only in the first activation's entry, so the flags
    # mean nothing to a plan that is already active or is coming back from review.
    if (worktree is not None or no_worktree) and (
        meta.status == Status.active or returning
    ):
        _warn(
            f"warning: plan {meta.prefix} is {meta.status}, so no activation entry "
            "is written; --worktree and --no-worktree are not recorded."
        )

    # Idempotent rather than an error: re-running activate destroys nothing (unlike
    # `add`, which refuses in order to protect a body), and a no-op keeps the command
    # safe inside a pipeline that may retry it. But *already active* is not the same
    # as *already committed* — an earlier run can have written and staged the plan and
    # then failed at the commit (a rejecting hook, no commit identity). Deciding from
    # the frontmatter alone would report that failure as success and strand the
    # activation staged forever, so HEAD must also have the activation. An uncommitted
    # edit to a plan HEAD already has active is not one, and is left where it is.
    # This runs before the guard: a genuine no-op commits nothing, so there is nothing
    # for a feature branch to strand and nothing for the guard to protect.
    if unchanged and (
        no_commit
        or _is_unmodified(root, path)
        or _activation_committed(root, path, new_branch)
    ):
        typer.echo(
            f"plan {meta.prefix} is already active on {meta.branch}; nothing to do."
        )
        return

    # Only the committing path is guarded: --no-commit writes no commit, so there
    # is nothing for a branch to strand, and a return to the branch is not guarded.
    guarded = not (no_commit or returning or allow_branch)
    # An already-active plan that only gains its branch was activated before, so
    # it gets no second entry; that keeps a re-run idempotent.
    first_activation = not returning and meta.status != Status.active

    # One detection serves the guard and the activation entry, and neither
    # detects when nothing reads it. Nothing between the detection and the entry
    # commits, checks out, or fetches. Guard before writing, so a refusal leaves
    # the plan exactly as it was, the ordering `add` uses.
    entry: str | None = None
    if guarded or first_activation:
        mainline = base_mod.detect(root)
        if guarded:
            _guard_base_branch(
                root, "plan [activate]", allow_branch=allow_branch, mainline=mainline
            )
        if first_activation:
            entry = _activation_entry(
                root,
                meta,
                new_branch,
                mainline,
                worktree=worktree,
                no_worktree=no_worktree,
            )

    if unchanged:
        # Reached only via the staged-but-uncommitted path above: the frontmatter is
        # already right, so there is nothing to rewrite — just the commit to finish.
        typer.echo(
            f"plan {meta.prefix} is already active on {meta.branch}; "
            "committing the pending activation."
        )
    else:
        _, body = split_frontmatter(path.read_text(encoding="utf-8"))
        if returning:
            after = "a block" if from_block else "review"
            entry = entries.reactivation_entry(_now(), after)
        meta.status = Status.active
        meta.branch = new_branch
        if entry is not None:
            body = _append_log(body, entry)
        # Re-render only the frontmatter and keep the body verbatim — the same
        # mutate-preserving-body shape `finalize` uses. The plan text is the record.
        path.write_text(meta.render_frontmatter() + body, encoding="utf-8")
        # The branch named here is the one written to the frontmatter, where the
        # work will go. It is not where the activation is committed, which the
        # line after the commit says, so the two are never read as one.
        typer.echo(f"activated {_shown(path, root)}; recorded branch {meta.branch}")

    if no_commit:
        return

    readme = _refresh_index(root)
    # The subject names the slug, not the title: a slug is fixed by the directory
    # name, while a title can be reworded until the subject no longer names the plan
    # it belongs to. Matches what `add` writes, and a format string owns it, so it
    # cannot drift the way the hand-written subjects did.
    _commit(root, f"plan [activate]: {meta.prefix} - {meta.slug}", [path, readme])
    current = _current_branch(root)
    if from_block:
        # The report below sorts what a push of the base carries. On the plan's own
        # branch every commit is the plan's, so it would flag ordinary work as other.
        typer.echo(f"committed the return from the block on {current}")
        return
    typer.echo(f"committed the activation on {current}")
    if from_review:
        # A reactivation covers the review round. Said here, at the one command a
        # session runs to start that round, because the costly habit is the next
        # step: marking the plan implemented again after each follow-up.
        typer.echo(
            f"plan {meta.prefix} is active for a review round: keep it active "
            f"through the follow-ups, and run `planners implemented {meta.prefix}` "
            "when the reviewer says the round is done, or go straight to the close."
        )
    # The skill pushes next, and that push carries every unpushed commit on the
    # base. Count and sort them here so the skill reads a fact instead of sorting
    # by eye; quiet when there is no upstream to compare against.
    ahead = ahead_mod.count(root, current, path.parent.relative_to(root).as_posix())
    if ahead is not None:
        for line in ahead_mod.report(ahead, meta.prefix):
            typer.echo(line)


def _activation_entry(
    root: Path,
    meta: PlanMetadata,
    branch: str,
    mainline: base_mod.Mainline,
    *,
    worktree: str | None,
    no_worktree: bool,
) -> str:
    """The activation Log entry for ``meta``, read from HEAD as it stands now.

    Called before the activation commit is made, so the commit it records is the
    one the activation sits on, which is where the feature branch will start.
    ``mainline`` is the caller's detection; nothing since it moved HEAD.
    """
    sha = proc.git_out(root, ["rev-parse", "--short", "HEAD"])
    if no_worktree:
        recorded = entries.NO_WORKTREE
    else:
        recorded = worktree or entries.default_worktree(meta.prefix, meta.slug)
    return entries.activation_entry(
        _now(),
        branch=branch,
        base=mainline.current,
        sha=sha.strip() if sha else None,
        worktree=recorded,
        pr=meta.pr or None,
    )


def _current_branch(root: Path) -> str:
    """The branch HEAD is on, in words fit for a message.

    One git call: it needs the branch name only, not a full mainline detection.
    """
    shown = proc.git_out(root, ["branch", "--show-current"])
    return (shown.strip() if shown else "") or "a detached HEAD"


def _plan_base(text: str, mainline: base_mod.Mainline) -> str | None:
    """The base a plan's work sits on: the one its activation entry recorded in
    ``text``, else the detected mainline. ``None`` when neither is known."""
    base = entries.recorded_base(text)
    if base is None and mainline.resolved:
        base = mainline.branches[0]
    return base


def _authored(root: Path, rev: str = "HEAD") -> str | None:
    """The authored date of ``rev`` as ISO-8601, or ``None`` when there is none."""
    out = proc.git_out(root, ["log", "-1", "--format=%aI", rev])
    return (out or "").strip() or None


@app.command(name="set-pr")
def set_pr(
    ref: str = typer.Argument(
        ..., help="Plan number, e.g. 005 (or 005d for a nested subplan)."
    ),
    url: str = typer.Argument(..., help="The full PR URL."),
    no_commit: bool = typer.Option(
        False, "--no-commit", help="Write only — no index refresh, no commit."
    ),
) -> None:
    """Record a plan's PR URL, log it, refresh the index, and commit.

    The index shows the PR, so the three hand steps (edit ``pr:``, regenerate,
    commit) are one command here and the middle one cannot be forgotten. There is
    no mainline guard: the PR exists once the branch does, so this commit belongs
    on the branch with the work.

    For a nested subplan the URL goes in the subplan's own ``pr:``, which is how a
    step that lands through another repo's PR is recorded.
    """
    _set_pr(Path.cwd(), ref, url, no_commit=no_commit)


def _pr_record_pending(root: Path, target: Path, url: str) -> bool:
    """True when ``target`` records ``url`` and ``HEAD`` does not have it yet.

    That is a record an earlier run wrote and then failed to commit. An
    uncommitted edit to a file ``HEAD`` already has this URL in is not that, and
    stays where it is.
    """
    return not (
        _is_unmodified(root, target)
        or _frontmatter_at_head(root, target).get("pr") == url
    )


def _set_pr(root: Path, ref: str, url: str, *, no_commit: bool = False) -> None:
    """The work of ``set-pr``, on the plan under ``root``; ``start`` calls it too."""
    if not re.fullmatch(r"https?://\S+", url):
        _err(f"not a PR URL: {url!r}; pass the full URL, not the number.")
        raise typer.Exit(1)

    plan, nested, label = _resolve_ref(root / PLANS_DIR, ref)
    target = nested or plan

    # Read as a plan first, so one that cannot be read is reported as such.
    meta = _read_plan(root, plan) if nested is None else None
    text = target.read_text(encoding="utf-8")
    frontmatter, body = split_frontmatter(text)
    recorded = parse_frontmatter(frontmatter or "").get("pr")
    if meta is None:
        updated = set_frontmatter_key(text, "pr", url)
        slug = target.stem[2:]
    else:
        meta.pr = url
        updated = meta.render_frontmatter() + body
        slug = meta.slug
    staged = [target]

    if recorded == url:
        # Nothing is written: the file already says so. What is left to settle is
        # whether an earlier run wrote it and failed to commit.
        if no_commit or not _pr_record_pending(root, target, url):
            typer.echo(f"plan {label} already records {url}; nothing to do.")
            return
    else:
        # The entry goes in only with a change of URL, so a re-run that finishes
        # an interrupted commit does not log the same PR twice.
        updated = _append_log(updated, entries.pr_entry(_now(), url))
        target.write_text(updated, encoding="utf-8")
        typer.echo(f"recorded {url} in {_shown(target, root)}")

    if no_commit:
        return

    if nested is None:
        staged.append(_refresh_index(root))
    _commit(root, f"plan [pr]: {label} - {slug}", staged)


def _unpublished_work(
    root: Path,
    mainline: base_mod.Mainline,
    *,
    ignore: tuple[Path, ...],
    origin: remote_mod.RemoteKind,
) -> list[str]:
    """What the branch at ``root`` holds that a reviewer of its PR cannot see.

    Uncommitted changes, commits not pushed to the upstream, and a branch with no
    upstream at all in a repo that has a remote. A repo with no remote has nothing
    to publish to, so only its uncommitted changes count. Outside a repo there is
    nothing to check, and the commit that follows reports that on its own.

    ``origin`` is the remote's kind (see :mod:`planners.remote`). Only a GitHub
    origin reviews the pushed branch, so only there is a missing upstream a
    problem; a branch that has one is still checked for unpushed commits. On a
    single-branch remote the upstream is the live document, and pushing to it is
    a publish, not a precondition, so only uncommitted changes count.

    ``ignore`` names files whose changes are not counted: the ones an earlier run
    wrote and then failed to commit, which this run is about to commit itself.
    """
    status = _git_status_porcelain(root)
    if status is None:
        return []
    problems: list[str] = []
    skipped = {path.relative_to(root).as_posix() for path in ignore}
    changed = sum(1 for line in status.splitlines() if line[3:] not in skipped)
    if changed:
        problems.append(f"{changed} uncommitted change(s); commit them first")
    if origin is remote_mod.RemoteKind.single_branch:
        return problems
    upstream = proc.upstream(root)
    if upstream is None:
        if (
            origin is remote_mod.RemoteKind.github
            and mainline.current is not None
            and (proc.git_out(root, ["remote"]) or "").strip()
        ):
            branch = mainline.current
            push = start_mod.push_command(branch, upstream=True)
            problems.append(f"{branch} has no upstream; push it with `{push}`")
        return problems
    unpushed = int(
        proc.git_out(root, ["rev-list", "--count", "@{upstream}..HEAD"]) or 0
    )
    if unpushed > 0:
        problems.append(f"{unpushed} commit(s) not pushed to {upstream}; push first")
    return problems


def _ahead_of(root: Path, base: str) -> int | None:
    """How many commits HEAD has that ``base`` lacks, or ``None`` when unknown.

    ``origin/<base>`` is tried first, since that is what the PR is compared with
    and a local base can lag it; a repo with no remote copy falls back to the
    local branch.
    """
    for ref in (f"origin/{base}", base):
        out = proc.git_out(root, ["rev-list", "--count", f"{ref}..HEAD"])
        if out is not None:
            return int(out)
    return None


def _mark_pr_ready(root: Path, url: str) -> None:
    """Take the PR at ``url`` out of draft, warning rather than failing.

    The status change is already committed by the time this runs, so a gh that is
    missing, unauthenticated, or offline is reported for the user to finish by
    hand instead of undoing a commit that is correct.
    """
    try:
        result = proc.run(root, ["gh", "pr", "ready", url], capture_output=True)
    except OSError:
        _warn(f"warning: gh is not available; run `gh pr ready {url}` by hand.")
        return
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        _warn(
            f"warning: `gh pr ready {url}` failed"
            + (f": {detail}" if detail else "")
            + "; run it by hand."
        )
        return
    typer.echo(f"marked {url} ready for review")


def _implemented_entry(
    root: Path,
    text: str,
    plan: Path,
    nested: Path | None,
    mainline: base_mod.Mainline,
) -> str:
    """The Log entry ``implemented`` writes, counting the work past its base.

    The base is the one the activation entry recorded: in the subplan for a step
    on a sub-branch of its own, else in the umbrella, else the detected mainline.
    """
    base = entries.recorded_base(text)
    if base is None and nested is not None:
        base = entries.recorded_base(plan.read_text(encoding="utf-8"))
    if base is None and mainline.resolved:
        base = mainline.branches[0]
    ahead = _ahead_of(root, base) if base is not None else None
    return entries.implemented_entry(_now(), ahead, base)


def _warn_open_subplans(plan: Path, label: str) -> None:
    """Warn when the umbrella ``plan`` still has subplans to do.

    A warning and not a refusal: a step that waits on a person can outlast the
    code, and ``conclude`` refuses an umbrella that would close over one. One that
    is ``implemented`` waits on a review, as the umbrella now does.
    """
    subs, unreadable = _load_subplans(plan)
    unfinished = [
        f"{sub.letter} ({sub.status.value})"
        for sub in subs
        if sub.status in subplans_mod.UNFINISHED_STATUSES
        and sub.status != Status.implemented
    ]
    for error in unreadable:
        _warn(f"warning: {error}")
    if unfinished:
        _warn(f"warning: plan {label} has unfinished subplans: {', '.join(unfinished)}")


@app.command()
def implemented(
    ref: str = typer.Argument(
        ..., help="Plan number, e.g. 005 (or 005d for a nested subplan)."
    ),
    no_commit: bool = typer.Option(
        False,
        "--no-commit",
        help="Write only: no index refresh, no commit, and the PR stays a draft.",
    ),
) -> None:
    """Mark an active plan implemented: its work is done and its PR awaits review.

    Flips ``active`` to ``implemented``, appends a Log entry counting the commits
    the branch carries past its base, refreshes the index, and commits on the
    feature branch. When the plan has a PR it is then taken out of draft, since
    ``implemented`` means it is open for review.

    Refuses unless the plan is ``active``, and unless the branch is fully
    committed and pushed, so the plan never says implemented about work the
    reviewer cannot see. It closes nothing: merging, the Retrospective, and
    ``concluded`` stay with ``close``. Review that asks for more work returns the
    plan with ``planners activate``.

    For a nested subplan the subplan's own file changes and the umbrella's table
    follows; only a PR recorded in the subplan itself is taken out of draft. An
    umbrella whose own subplans are still ``draft``, ``active``, or ``blocked`` is
    marked all the same, with a warning that names them.
    """
    root = Path.cwd()
    plan, nested, label = _resolve_ref(root / PLANS_DIR, ref)
    target = nested or plan

    meta: PlanMetadata | None = None
    try:
        text = target.read_text(encoding="utf-8")
        if nested is not None:
            sub_meta = SubplanMetadata.from_text(text, nested.name)
            status, pr, slug = sub_meta.status, sub_meta.pr, sub_meta.step
            # An empty subplan branch means the umbrella's.
            recorded = sub_meta.branch or PlanMetadata.from_file(plan).branch
        else:
            meta = PlanMetadata.from_text(text, plan.parent.name)
            status, pr, slug = meta.status, meta.pr, meta.slug
            recorded = meta.branch
    except (PlanError, SubplanError, OSError, UnicodeDecodeError) as exc:
        _err(f"cannot read {_shown(target, root)}: {exc}")
        raise typer.Exit(1) from None

    kind = "subplan" if nested is not None else "plan"
    resuming = _resuming(root, target, status, Status.implemented, no_commit=no_commit)
    if status != Status.active and not resuming:
        _err(
            f"{kind} {label} is {status.value}; only an active {kind} can be marked "
            "implemented."
        )
        raise typer.Exit(1)

    # The status change belongs on the feature branch, beside the work it
    # describes; on the mainline it would say implemented about unmerged work.
    mainline = base_mod.detect(root)
    if not no_commit and (mainline.detached or mainline.on_mainline):
        where = (
            "HEAD is detached"
            if mainline.detached
            else f"HEAD is on the mainline branch '{mainline.current}'"
        )
        _err(
            f"error: {kind} {label} is not marked implemented: {where}. "
            "Run it on the plan's feature branch."
        )
        raise typer.Exit(1)
    # The checks below inspect the current branch, so on any branch but the
    # recorded one they would vouch for work that is not this plan's.
    if not no_commit and recorded and mainline.current != recorded:
        _err(
            f"error: {kind} {label} is not marked implemented: it records branch "
            f"'{recorded}', but HEAD is on '{mainline.current}'."
        )
        raise typer.Exit(1)

    ignore = (target, plan, root / INDEX_PATH) if resuming else ()
    origin = remote_mod.classify(root).kind
    if origin is remote_mod.RemoteKind.single_branch:
        typer.echo(f"origin is {origin.value}: only uncommitted changes are checked")
    elif origin in (remote_mod.RemoteKind.other_forge, remote_mod.RemoteKind.bare):
        typer.echo(f"origin is {origin.value}: a missing upstream is not refused")
    problems = _unpublished_work(root, mainline, ignore=ignore, origin=origin)
    if problems:
        _err(f"{kind} {label} is not marked implemented: the branch has")
        for problem in problems:
            _err(f"  - {problem}")
        raise typer.Exit(1)
    if nested is None:
        _warn_open_subplans(plan, label)

    if resuming:
        staged = [target, plan] if nested is not None else [plan]
        typer.echo(f"committing the earlier change to {_shown(target, root)}")
    else:
        entry = _implemented_entry(root, text, plan, nested, mainline)
        if meta is None:
            updated = set_frontmatter_key(text, "status", Status.implemented.value)
            updated = _append_log(updated, entry)
            _sync_subplans(root, plan, {target: updated})
            staged = [target, plan]
        else:
            _, body = split_frontmatter(text)
            meta.status = Status.implemented
            body = _append_log(body, entry)
            plan.write_text(meta.render_frontmatter() + body, encoding="utf-8")
            staged = [plan]
        typer.echo(f"marked {_shown(target, root)} implemented")

    if no_commit:
        return

    if nested is None:
        staged.append(_refresh_index(root))
    _commit(root, f"plan [implemented]: {label} - {slug}", staged)
    if pr:
        _mark_pr_ready(root, pr)
    if origin is remote_mod.RemoteKind.github:
        typer.echo(f"push {mainline.current} so the PR shows the status change")
    elif origin in (remote_mod.RemoteKind.other_forge, remote_mod.RemoteKind.bare):
        typer.echo(f"push {mainline.current} so the remote has the status change")


def _closed_plan(root: Path, plan: Path, branch: str, base: str) -> PlanMetadata:
    """The plan as its branch has it, where the closing commit was made.

    The branch's copy is read first, then its remote copy, then the remote
    base's, and the checkout's own copy last: before the pull the local base
    still has the activated plan, without the PR and the ``done`` status the
    branch recorded, and once the branch is deleted (``gh pr merge
    --delete-branch``) the merged base is the only place that has both.
    """
    rel = plan.relative_to(root).as_posix()
    text: str | None = None
    refs = [f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"]
    if base:
        refs.append(f"refs/remotes/origin/{base}")
    for ref in refs:
        text = proc.git_out(root, ["show", f"{ref}:{rel}"])
        if text is not None:
            break
    if text is None:
        text = plan.read_text(encoding="utf-8")
    try:
        return PlanMetadata.from_text(text, plan.parent.name)
    except PlanError as exc:
        raise finish_mod.Stop(f"cannot read {rel} on {branch}: {exc}") from None


def _sync_base(
    root: Path, base: str, say: finish_mod.Say, *, local_only: bool = False
) -> None:
    """Check ``base`` out in ``root`` and fast-forward it to the merged base.

    That is its upstream, or ``origin/<base>`` for a base with no upstream set:
    the branch deletions that follow test against the local base, and a base
    left behind the merge would read the merged branch as holding unmerged work.
    The caller has fetched already, once, at the start of ``finish``.

    ``local_only`` leaves the base where it is: on a single-branch remote the
    local base is the merged one, and its upstream is the live document.
    """
    if _current_branch(root) != base:
        finish_mod.must(root, ["git", "checkout", base])
        say(f"checked out {base}")
    if local_only:
        return
    if proc.ref_exists(root, "@{upstream}"):
        finish_mod.must(root, ["git", "pull", "--ff-only"])
        say(f"pulled {base}")
        return
    tracking = f"refs/remotes/origin/{base}"
    if not proc.ref_exists(root, tracking):
        return
    finish_mod.must(root, ["git", "merge", "--ff-only", tracking])
    say(f"fast-forwarded {base} to origin/{base}")


def _remote_or_local(root: Path, branch: str) -> str:
    """``origin/<branch>`` when it exists, as last fetched, else ``branch`` itself."""
    tracking = f"refs/remotes/origin/{branch}"
    if proc.ref_exists(root, tracking):
        return tracking
    return f"refs/heads/{branch}"


def _unmerged_work(worktree: Path, merged: str, base: str) -> list[str]:
    """What the worktree holds that the merged base ``merged`` does not.

    The branch is merged by now, so its upstream is no test: GitHub may have
    deleted it and a prune taken the tracking ref. What matters is that nothing
    is uncommitted and every commit at the worktree's HEAD is in the base.
    """
    problems: list[str] = []
    status = _git_status_porcelain(worktree)
    if status:
        changed = len(status.splitlines())
        problems.append(f"{changed} uncommitted change(s); commit them first")
    ahead = proc.git_out(worktree, ["rev-list", "--count", f"{merged}..HEAD"])
    if ahead and int(ahead):
        problems.append(
            f"{int(ahead)} commit(s) {base} does not have; merge or drop them"
        )
    return problems


def _merge_command(branch: str) -> str:
    """The ``git merge`` line for ``branch``, quoted for pasting into a shell.

    A branch name can hold ``$(...)`` or ``;``, and git allows both.
    """
    subject = finish_mod.merge_subject(branch)
    return shlex.join(["git", "merge", "--no-ff", branch, "-m", subject])


def _pr_merge_command(number: int, label: str) -> str:
    """The ``gh pr merge`` line for a PR, quoted the way :func:`_merge_command` is."""
    subject = finish_mod.merge_subject(label, number)
    return shlex.join(
        ["gh", "pr", "merge", str(number), "--merge", "--subject", subject]
    )


def _check_merged(
    root: Path,
    branch: str,
    base: str,
    *,
    pr_url: str | None,
    origin: remote_mod.RemoteKind | None = None,
) -> finish_mod.PullRequest | None:
    """The merged PR, or ``None`` on the no-PR path; a stop when not merged yet.

    The merge is the session's own command, never ``finish``'s (see
    :mod:`planners.finish`), so a branch that is not merged is a stop that
    prints the command to run before the re-run. ``origin`` is the remote's
    kind on the no-PR path, ``None`` when it was not classified. On a
    single-branch remote the no-PR merge is checked against the local base and
    no push is asked for: that push is a publish, which stays the user's call.
    With no remote, no push is asked for either, as there is nowhere to push.
    """
    if pr_url is not None:
        pr = finish_mod.view_pr(root, pr_url)
        if pr.state == "MERGED":
            return pr
        if pr.state == "CLOSED":
            raise finish_mod.Stop(f"PR #{pr.number} is closed without being merged")
        raise finish_mod.Stop(
            f"PR #{pr.number} is not merged yet. Merge it, then run finish again:\n"
            f"  {_pr_merge_command(pr.number, pr.label)}"
        )
    source = next(
        (
            ref
            for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}")
            if proc.ref_exists(root, ref)
        ),
        None,
    )
    local_only = origin is remote_mod.RemoteKind.single_branch
    target = f"refs/heads/{base}" if local_only else _remote_or_local(root, base)
    if source is not None and not finish_mod.is_ancestor(root, source, target):
        merge = _merge_command(branch)
        if local_only or origin is remote_mod.RemoteKind.none:
            raise finish_mod.Stop(
                f"{branch} is not merged into {base} yet. From {base}, merge it, "
                f"then run finish again:\n  {merge}"
            )
        raise finish_mod.Stop(
            f"{branch} is not merged into {base} yet. From {base}, merge and push "
            f"it, then run finish again:\n  {merge} && git push"
        )
    return None


def _finish_target(root: Path, ref: str) -> tuple[Path, str, str, base_mod.Mainline]:
    """The plan ``ref`` names, its label, its branch, and the repo's mainline.

    A plan with no branch, or one that records a mainline branch, is a stop.
    """
    plan = _resolve_plan(root / PLANS_DIR, ref)
    try:
        on_base = PlanMetadata.from_file(plan)
    except PlanError as exc:
        raise finish_mod.Stop(f"cannot read {_shown(plan, root)}: {exc}") from None
    label, branch = on_base.prefix, on_base.branch
    mainline = base_mod.detect(root)
    if not branch:
        raise finish_mod.Stop(f"plan {label} records no branch; nothing to finish")
    if branch in mainline.branches:
        raise finish_mod.Stop(
            f"plan {label} records the mainline branch {branch}; finish never "
            "deletes a mainline branch"
        )
    return plan, label, branch, mainline


def _no_recorded_pr(label: str) -> finish_mod.Stop:
    """The stop for a plan with an empty ``pr:`` and no ``--no-pr``."""
    return finish_mod.Stop(
        f"plan {label} records no PR; record it with `planners set-pr {label} "
        "<url>`, or pass --no-pr for a branch merged locally"
    )


def _print_merge(root: Path, ref: str, *, no_pr: bool) -> str:
    """The merge command for ``finish --print-merge``, read from local state.

    It fetches nothing and asks GitHub nothing, so the PR's state goes unchecked
    and a PR from a fork is named by its branch alone, without the ``<owner>/``
    that ``finish``'s own stop message reads from ``gh``.
    """
    plan, label, branch, mainline = _finish_target(root, ref)
    base = _plan_base(plan.read_text(encoding="utf-8"), mainline)
    pr = _closed_plan(root, plan, branch, base or "").pr
    if no_pr or pr is None:
        return _merge_command(branch)
    if not pr:
        raise _no_recorded_pr(label)
    number = pr_number(pr)
    if number is None:
        raise finish_mod.Stop(f"plan {label} records {pr}, which names no PR number")
    return _pr_merge_command(number, branch)


def _finish_root(
    root: Path, label: str, branch: str, *, no_pr: bool, say: finish_mod.Say
) -> Path:
    """The checkout ``finish`` works from: the main one when run in the plan's worktree.

    The worktree is about to be removed, so the process leaves it first. It stops
    when there is no main checkout to move to, or when it runs from the worktree's
    own environment, which would be deleted under it partway through.
    """
    worktree = finish_mod.find_worktree(root, branch)
    if worktree is None:
        return root
    worktree = worktree.resolve()
    if not Path.cwd().resolve().is_relative_to(worktree):
        return root
    # The worktree was found among the linked ones, so the list has a first entry.
    main = proc.worktrees(root)[0][0]
    inside = proc.git_out(main, ["rev-parse", "--is-inside-work-tree"]) or ""
    if inside.strip() != "true":
        raise finish_mod.Stop(
            f"this is the worktree being removed, and {main} is no main checkout "
            "to move to; run finish from another worktree"
        )
    if Path(sys.prefix).resolve().is_relative_to(worktree):
        flag = " --no-pr" if no_pr else ""
        raise finish_mod.Stop(
            "this planners is installed in the worktree being removed; run:\n"
            f"  (cd {shlex.quote(str(main))} && planners finish {label}{flag})"
        )
    os.chdir(main)
    say(f"running from the main checkout, {main}: this worktree is removed")
    return main


def _finish(root: Path, ref: str, *, no_pr: bool, say: finish_mod.Say) -> None:
    """The steps of ``finish``, each raising :class:`finish.Stop` on a real issue."""
    plan, label, branch, mainline = _finish_target(root, ref)
    main = _finish_root(root, label, branch, no_pr=no_pr, say=say)
    if main != root:
        root = main
        plan, label, branch, mainline = _finish_target(root, ref)

    if not _is_unmodified(root, root / INDEX_PATH):
        # finish commits the index it regenerates; a change it did not make
        # would ride along in that commit, under a subject that misnames it.
        raise finish_mod.Stop(
            f"{INDEX_PATH.as_posix()} has uncommitted changes; commit or discard "
            "them before finishing"
        )

    base = _plan_base(plan.read_text(encoding="utf-8"), mainline)
    finish_mod.must(root, ["git", "fetch", "--prune"])
    meta = _closed_plan(root, plan, branch, base or "")
    if meta.status != Status.done:
        raise finish_mod.Stop(
            f"plan {label} is {meta.status.value} on {branch}; close it "
            "(status done), commit, and push before finishing"
        )
    no_pr = no_pr or meta.pr is None
    if not no_pr and not meta.pr:
        raise _no_recorded_pr(label)
    if no_pr and not base:
        raise finish_mod.Stop("cannot tell which branch is the base")
    origin = remote_mod.classify(root).kind if no_pr else None
    # A single-branch remote's base is the live document: the local merge is
    # the merge, and publishing it is left to the user.
    local_only = origin is remote_mod.RemoteKind.single_branch

    pr = _check_merged(
        root,
        branch,
        base or "",
        pr_url=None if no_pr else meta.pr,
        origin=origin,
    )
    if pr is not None:
        base = pr.base
    if not base:
        raise finish_mod.Stop("cannot tell which branch is the base")
    merged = f"PR #{pr.number}" if pr is not None else "a local merge"
    say(f"plan {label}: {branch} is merged into {base} by {merged}")
    merged_ref = f"refs/heads/{base}" if local_only else _remote_or_local(root, base)

    worktree = finish_mod.find_worktree(root, branch)
    if worktree is None:
        say(f"no worktree has {branch} checked out")
    else:
        problems = _unmerged_work(worktree, merged_ref, base)
        if problems:
            raise finish_mod.Stop(
                f"the worktree {_shown(worktree, root)} has\n"
                + "\n".join(f"  - {problem}" for problem in problems)
            )
        hook = worktree / ".planners" / "hooks" / "pre-worktree-remove"
        if hook.is_file() and os.access(hook, os.X_OK):
            finish_mod.must(worktree, [str(hook)])
            say("ran the pre-worktree-remove hook")
        finish_mod.must(root, ["git", "worktree", "remove", str(worktree)])
        say(f"removed the worktree {_shown(worktree, root)}")

    _sync_base(root, base, say, local_only=local_only)
    finish_mod.delete_remote_branch(root, branch, base, say, against=merged_ref)
    finish_mod.delete_local_branch(root, branch, base, say)

    if _index_is_stale(root):
        _refresh_index(root)
    if not _is_unmodified(root, root / INDEX_PATH):
        finish_mod.must(root, ["git", "add", INDEX_PATH.as_posix()])
        finish_mod.must(
            root,
            [
                "git",
                "commit",
                "-m",
                "update plan index after merge",
                "--",
                INDEX_PATH.as_posix(),
            ],
        )
        say(f"committed the regenerated plan index; push {base} to publish it")

    finish_mod.repoint_hooks(root, say)
    if local_only:
        say(
            f"origin is single-branch: {base} was not pushed; pushing it "
            "publishes into the live document"
        )
    say(f"finished plan {label}")


@app.command()
def finish(
    ref: str = typer.Argument(..., help="Plan number, e.g. 005."),
    no_pr: bool = typer.Option(
        False,
        "--no-pr",
        help="The branch was merged locally, not through a PR. Implied when the "
        "plan records `pr: null`.",
    ),
    print_merge: bool = typer.Option(
        False,
        "--print-merge",
        help="Print the merge command for this plan (`gh pr merge`, or the local "
        "`git merge` with --no-pr or `pr: null`) and exit, fetching nothing and "
        "changing nothing. The session runs the merge.",
    ),
) -> None:
    """Clean up after a closed plan's merge.

    Run once the closing commit is pushed and the branch is merged: through its
    PR (`gh pr merge`), or locally with `git merge --no-ff` and a push. The
    merge stays the session's own command so the permission profile still
    governs it. In order, `finish` fetches, checks the branch is merged, checks
    the worktree holds nothing the base lacks, removes it, pulls the base, deletes the
    branch on the remote and locally, commits the plan index if the merge left
    it stale, and re-installs any hook whose interpreter was in the worktree.

    Run it from the main checkout or from the plan's worktree; from the worktree
    it moves to the main checkout first.

    Stops with exit 1 on a real issue: a branch not merged yet (it prints the
    merge command), a worktree with uncommitted changes or commits the base
    lacks, a branch holding such commits, uncommitted changes to the plan index,
    or a refused git or gh call. A step already done is skipped, so
    a re-run after a stop picks up where the last one ended.

    `--print-merge` runs none of that: it prints the merge command and exits.
    """
    toplevel = proc.git_out(Path.cwd(), ["rev-parse", "--show-toplevel"])
    root = Path(toplevel.strip()) if toplevel else Path.cwd()
    try:
        if print_merge:
            typer.echo(_print_merge(root, ref, no_pr=no_pr))
            return
        _finish(root, ref, no_pr=no_pr, say=typer.echo)
    except finish_mod.Stop as exc:
        _err(f"stopped: {exc}")
        raise typer.Exit(1) from None


def _start_pr(
    work_dir: Path,
    ref: str,
    plan_rel: Path,
    branch: str,
    origin: remote_mod.RemoteKind,
) -> start_mod.Step:
    """The draft PR for ``branch``: found, opened, or not yet possible.

    The plan is read from ``work_dir``, since ``set-pr`` commits on the branch and
    the base's copy never records the URL. An open PR the plan does not record is
    a run that stopped between the two, so it is adopted rather than opened twice.
    A URL the plan records and ``HEAD`` does not is a ``plan [pr]`` commit that was
    refused, and this run makes it.
    """
    if origin is not remote_mod.RemoteKind.github:
        return start_mod.Step(
            start_mod.SKIPPED,
            f"origin is {origin.value}: no PR, and close takes the no-PR path",
        )
    path = work_dir / plan_rel
    try:
        text = path.read_text(encoding="utf-8")
        meta = PlanMetadata.from_text(text, path.parent.name)
    except (PlanError, OSError, UnicodeDecodeError) as exc:
        raise finish_mod.Stop(f"cannot read {plan_rel} on {branch}: {exc}") from None
    if meta.pr:
        if _pr_record_pending(work_dir, path, meta.pr):
            # An earlier run wrote the record and its commit was refused. The
            # push check before this compares commits, so it cannot see that.
            _set_pr(work_dir, ref, meta.pr)
            return start_mod.Step(
                start_mod.RAN,
                f"committed the record of {meta.pr}; publish it with "
                f"`{start_mod.push_command(branch)}`",
            )
        return start_mod.Step(start_mod.DONE, f"the plan records {meta.pr}")
    url = start_mod.open_pr(work_dir, branch)
    if url is None:
        base = _plan_base(text, base_mod.detect(work_dir))
        if base is None:
            raise finish_mod.Stop("cannot tell which branch the PR should target")
        if _ahead_of(work_dir, base) == 0:
            return start_mod.Step(
                start_mod.SKIPPED,
                f"{branch} is level with {base}, and GitHub opens no PR without a "
                "commit; commit and push the first work, then run start again",
            )
        url = start_mod.create_draft_pr(
            work_dir,
            base=base,
            branch=branch,
            title=meta.title,
            plan_path=plan_rel.as_posix(),
        )
    _set_pr(work_dir, ref, url)
    return start_mod.Step(
        start_mod.RAN,
        f"recorded {url}; publish the record with `{start_mod.push_command(branch)}`",
    )


def _start(
    root: Path,
    ref: str,
    *,
    branch: str | None,
    worktree: str | None,
    no_worktree: bool,
    say: finish_mod.Say,
) -> None:
    """The steps of ``start``, each raising :class:`finish.Stop` on a real issue."""
    plan = _resolve_plan(root / PLANS_DIR, ref)
    try:
        meta = PlanMetadata.from_file(plan)
    except PlanError as exc:
        raise finish_mod.Stop(f"cannot read {_shown(plan, root)}: {exc}") from None
    if meta.status in CLOSED_STATUSES or meta.status == Status.implemented:
        raise finish_mod.Stop(
            f"plan {meta.prefix} is {meta.status.value}; there is nothing to start"
        )
    mainline = base_mod.detect(root)
    if meta.branch and meta.branch in mainline.branches:
        raise finish_mod.Stop(
            f"plan {meta.prefix} records the mainline branch {meta.branch}; start "
            "needs a feature branch"
        )
    trees = proc.worktrees(root)
    if not trees:
        raise finish_mod.Stop(f"cannot list the worktrees of {root}")
    main = trees[0][0]
    origin = remote_mod.classify(root).kind

    def show(name: str, step: start_mod.Step) -> None:
        say(f"{step.outcome} {name}: {step.detail}")
        for note in step.notes:
            say(f"  note: {note}")

    # A re-run from the plan's own branch, once there is work on it. The steps
    # that belong on the mainline ran before that branch could exist.
    on_branch = (
        meta.status == Status.active
        and bool(meta.branch)
        and mainline.current == meta.branch
    )
    plan_rel = plan.relative_to(root)
    if on_branch:
        show("base", start_mod.Step(start_mod.SKIPPED, f"on {meta.branch}"))
        show(
            "activate",
            start_mod.Step(start_mod.DONE, f"plan {meta.prefix} is active"),
        )
        published = start_mod.check_activation_published(
            root, entries.recorded_base(plan.read_text(encoding="utf-8")), origin
        )
        if published is not None:
            show("push-base", published)
    else:
        pending: tuple[Path, ...] = ()
        if meta.status == Status.active:
            pending = (root / INDEX_PATH,)
            # An edit to a plan HEAD already has active is the tree's to answer for.
            if not _activation_committed(root, plan, meta.branch):
                pending += (plan,)
            if start_mod.ignore_rule_pending(root):
                pending += (root / ".gitignore",)
        show("base", start_mod.check_base(root, mainline, ignore=pending))
        active = (
            meta.status == Status.active
            and bool(meta.branch)
            and _is_unmodified(root, plan)
        )
        _activate(root, ref, branch=branch, worktree=worktree, no_worktree=no_worktree)
        show(
            "activate",
            start_mod.Step(
                start_mod.DONE if active else start_mod.RAN,
                f"plan {meta.prefix} is active",
            ),
        )
        meta = PlanMetadata.from_file(plan)

    target = meta.branch
    if not target:
        raise finish_mod.Stop(f"plan {meta.prefix} records no branch")
    text = plan.read_text(encoding="utf-8")
    recorded = entries.recorded_worktree(text) or entries.default_worktree(
        meta.prefix, meta.slug
    )
    base = mainline.current or ""
    # The base's push, when it is owed and holds only the plan's own commits. It
    # is asked for at the `push` step below, with the branch's, so one stop covers
    # both and every local step has run by then.
    owed: start_mod.OwedPush | None = None
    if not on_branch:
        show("ignore", start_mod.ensure_ignored(root, recorded))
        step, owed = start_mod.check_base_pushed(
            root,
            base,
            plan.parent.relative_to(root).as_posix(),
            meta.prefix,
            origin,
        )
        show("push-base", step)
    show("branch", start_mod.ensure_branch(root, target, base))
    step, work_dir = start_mod.ensure_worktree(root, main, target, recorded)
    show("worktree", step)
    show("setup", start_mod.set_up_worktree(work_dir, main))
    show("push", start_mod.check_branch_pushed(work_dir, target, origin, owed))
    show("pr", _start_pr(work_dir, ref, plan_rel, target, origin))
    say(f"plan {meta.prefix} is started; work in {_shown(work_dir, main)}")


@app.command()
def start(
    ref: str = typer.Argument(..., help="Plan number, e.g. 005."),
    branch: str | None = typer.Option(
        None,
        "--branch",
        help="Branch name to record at activation; defaults to feature/<NNN>-<slug>.",
    ),
    worktree: str | None = typer.Option(
        None,
        "--worktree",
        help="Repo-relative worktree path to record at activation; defaults to "
        ".worktrees/<NNN>-<slug>.",
    ),
    no_worktree: bool = typer.Option(
        False,
        "--no-worktree",
        help="Record that the work happens in the main checkout, not a worktree.",
    ),
) -> None:
    """Run a plan's mechanical start-up steps, resuming where the last run stopped.

    Run from the mainline. In order: check the base (on the mainline, clean, not
    behind), activate, ignore the worktree directory, check the base is pushed,
    create the branch, create the worktree, set it up, check the branch is pushed,
    and open the draft PR. Each step reads its result first and prints `done`,
    `ran`, `waiting`, or `skipped` with the reason, so a re-run picks up where the
    last one ended and the output is the resume record.

    `start` publishes no code. A push stays the session's own command, so the
    permission profile still governs it. Every local step runs first, and then
    `start` stops once, with exit 1, and prints the pushes to run: the base's and
    the branch's on one line, the base first. A base that carries commits other
    than the plan's own stops earlier, before the branch exists, so they can be
    looked at. The draft PR waits for a commit on the branch, since GitHub opens
    none without one. Run `start` again from the worktree once that commit is
    pushed.

    Also stops with exit 1 on a dirty tree, a base behind its upstream, a worktree
    path held by something else, a failing setup, or a refused git or gh call.
    """
    toplevel = proc.git_out(Path.cwd(), ["rev-parse", "--show-toplevel"])
    root = Path(toplevel.strip()) if toplevel else Path.cwd()
    try:
        _start(
            root,
            ref,
            branch=branch,
            worktree=worktree,
            no_worktree=no_worktree,
            say=typer.echo,
        )
    except finish_mod.Stop as exc:
        _err(f"stopped: {exc}")
        raise typer.Exit(1) from None


def _refuse_open_subplans(plan: Path, prefix: str, doing: str) -> None:
    """Exit when the umbrella ``plan`` has a subplan that is not closed.

    An umbrella does not close over unfinished subplans, by any door: ``close``
    checks it with ``subplans --require-closed``, and ``retire`` and ``conclude``
    run this. A subplan that does not parse could be unfinished; it cannot be
    cleared, so it blocks the umbrella like an unfinished one.
    """
    subs, unreadable = _load_subplans(plan)
    if unreadable:
        for error in unreadable:
            _err(error)
        _err(
            f"plan {prefix} has subplans that cannot be read; fix them "
            f"before {doing} it."
        )
        raise typer.Exit(1)
    unfinished = [
        f"{sub.letter} ({sub.status.value})"
        for sub in subs
        if sub.status in subplans_mod.UNFINISHED_STATUSES
    ]
    if unfinished:
        _err(
            f"plan {prefix} has unfinished subplans: "
            f"{', '.join(unfinished)}. Finish each, or retire it first with "
            f"`planners retire {prefix}<letter>`."
        )
        raise typer.Exit(1)


@app.command()
def retire(
    ref: str = typer.Argument(
        ..., help="Plan number, e.g. 005 (or 005d for a nested subplan)."
    ),
    into: str | None = typer.Option(
        None, "--into", help="The plan the work moved to, e.g. 015."
    ),
    note: str | None = typer.Option(
        None, "--note", help="A sentence for the Log entry, on why it was retired."
    ),
    no_commit: bool = typer.Option(
        False, "--no-commit", help="Write only — no index refresh, no commit."
    ),
) -> None:
    """Close a plan as retired: frontmatter, Log entry, index, and commit.

    What ``activate`` does for ``active``, for the other end of a plan that was
    superseded or is no longer needed. ``concluded`` is the authored date of
    ``HEAD``, the commit the decision was made against, or ``created`` when that
    commit is older than the plan. A ``branch`` or ``pr`` that was never filled
    becomes ``null``, since the plan is closed and they are confirmed absent.

    A nested subplan closes the same way in its own file, with ``moved_to``
    recording ``--into``, and the umbrella's table follows.
    """
    root = Path.cwd()
    plans_dir = root / PLANS_DIR
    plan, nested, label = _resolve_ref(plans_dir, ref)

    moved = _resolve_ref(plans_dir, into).label if into is not None else ""
    if moved and moved == label:
        _err(f"plan {label} cannot be retired into itself.")
        raise typer.Exit(1)

    sentence = "Retired."
    if moved:
        sentence += f" The work moved to plan {moved}."
    if note:
        sentence += f" {note.strip()}"
    # Through `log_entry`, as `log` writes its own, so a --note of several lines
    # nests under the entry instead of breaking out of the bullet.
    entry = entries.log_entry(_now(), sentence)

    if nested is not None:
        try:
            text = nested.read_text(encoding="utf-8")
            current = SubplanMetadata.from_text(text, nested.name)
        except (SubplanError, OSError, UnicodeDecodeError) as exc:
            _err(f"cannot read {_shown(nested, root)}: {exc}")
            raise typer.Exit(1) from None
        resuming = _resuming(
            root, nested, current.status, Status.retired, no_commit=no_commit
        )
        if current.status in CLOSED_STATUSES and not resuming:
            _err(f"subplan {label} is {current.status}; it is closed.")
            raise typer.Exit(1)
        if resuming:
            typer.echo(f"committing the earlier change to {_shown(nested, root)}")
        else:
            text = set_frontmatter_key(text, "status", Status.retired.value)
            if moved:
                text = set_frontmatter_key(text, "moved_to", moved)
            _sync_subplans(root, plan, {nested: _append_log(text, entry)})
            typer.echo(f"retired {_shown(nested, root)}")
        staged, slug = [nested, plan], current.step
    else:
        meta = _read_plan(root, plan)
        resuming = _resuming(
            root, plan, meta.status, Status.retired, no_commit=no_commit
        )
        if meta.status in CLOSED_STATUSES and not resuming:
            _err(f"plan {meta.prefix} is {meta.status}; it is closed.")
            raise typer.Exit(1)
        if resuming:
            typer.echo(f"committing the earlier change to {_shown(plan, root)}")
        else:
            _refuse_open_subplans(plan, meta.prefix, "retiring")
            _, body = split_frontmatter(plan.read_text(encoding="utf-8"))
            meta.status = Status.retired
            meta.conclude_at(_authored(root) or _now())
            meta.branch = meta.branch or None
            meta.pr = meta.pr or None
            body = _append_log(body, entry)
            plan.write_text(meta.render_frontmatter() + body, encoding="utf-8")
            typer.echo(f"retired {_shown(plan, root)}")
        staged, slug = [plan], meta.slug

    if no_commit:
        return

    if nested is None:
        staged.append(_refresh_index(root))
    _commit(root, f"plan [retire]: {label} - {slug}", staged)


@app.command()
def block(
    ref: str = typer.Argument(..., help="Plan number, e.g. 005."),
    no_commit: bool = typer.Option(
        False, "--no-commit", help="Write only — no index refresh, no commit."
    ),
) -> None:
    """Mark a draft or active plan blocked: its work is waiting on a person.

    Sets ``status: blocked``, refreshes the index, and commits the plan file as it
    stands, so a reason already written in its Handoff goes in with the status.
    The reason is authored, so the command writes no Log entry.

    Commits on the current branch: the plan's feature branch once its work is there,
    where ``planners activate`` returns it unguarded, and otherwise the mainline. A
    nested subplan is set with ``planners subplans <NNN> --set <letter>=blocked``.
    """
    root = Path.cwd()
    plan = _resolve_plan(root / PLANS_DIR, ref)
    meta = _read_plan(root, plan)

    resuming = _resuming(root, plan, meta.status, Status.blocked, no_commit=no_commit)
    if meta.status not in (Status.draft, Status.active) and not resuming:
        _err(
            f"plan {meta.prefix} is {meta.status.value}; only a draft or active plan "
            "can be blocked."
        )
        raise typer.Exit(1)

    if resuming:
        typer.echo(f"committing the earlier change to {_shown(plan, root)}")
    else:
        _, body = split_frontmatter(plan.read_text(encoding="utf-8"))
        meta.status = Status.blocked
        plan.write_text(meta.render_frontmatter() + body, encoding="utf-8")
        typer.echo(f"blocked {_shown(plan, root)}")

    if no_commit:
        return

    readme = _refresh_index(root)
    _commit(root, f"plan [block]: {meta.prefix} - {meta.slug}", [plan, readme])


def _note_entry(note: str, *, allow_local_paths: bool) -> str:
    """The Log entry for ``note``, stamped from the clock, or exit.

    An empty note is refused, and so is one that names a path on this machine,
    unless the caller was told to allow it.
    """
    try:
        entry = entries.log_entry(_now(), note)
    except ValueError:
        _err("the note is empty; nothing to log.")
        raise typer.Exit(1) from None
    local = entries.local_paths(note)
    if local and not allow_local_paths:
        named = ", ".join(local)
        _err(
            f"error: the note names a local path ({named}). A plan is a shared "
            "record: describe it repo-relatively, or copy a file worth keeping into "
            "the plan's directory as a sidecar. --allow-local-paths writes it anyway."
        )
        raise typer.Exit(1)
    return entry


def _index_repair(root: Path) -> list[Path]:
    """The index, when a commit of a plan file has to carry it; else nothing.

    For the commands whose own change shows nothing in the index. A tracked index
    that has gone stale is refreshed here, since the validate hook would refuse a
    commit that leaves it so.
    """
    index = root / INDEX_PATH
    if not index.is_file():
        return []
    if _index_is_stale(root):
        readme = _refresh_index(root)
        typer.echo(f"refreshed the stale index {_shown(readme, root)}")
        return [readme]
    if not _is_unmodified(root, index):
        # Already regenerated, and not committed: the working file matches a fresh
        # render, so the staleness check above passes, while HEAD still has the
        # stale one.
        typer.echo(f"included the repaired index {_shown(index, root)}")
        return [index]
    return []


@app.command(name="log")
def log_(
    ref: str = typer.Argument(
        ..., help="Plan number, e.g. 005 (or 005d for a nested subplan)."
    ),
    note: str = typer.Argument(
        ...,
        help="The entry's text, or - to read it from stdin. Lines after the "
        "first nest under it.",
    ),
    summary: str | None = typer.Option(
        None, "--summary", help="The commit subject's summary; the slug if omitted."
    ),
    allow_local_paths: bool = typer.Option(
        False,
        "--allow-local-paths",
        help="Write the entry even though it names an absolute or home-directory "
        "path, which normally refuses.",
    ),
    no_commit: bool = typer.Option(
        False, "--no-commit", help="Write only — no index refresh, no commit."
    ),
) -> None:
    """Append a dated entry to a plan's Log, and commit it.

    The stamp is the current time, read here from the clock as the other
    lifecycle commands read it, and no option sets it: an entry is dated when it
    is written, never typed in. ``## Log`` is created ahead of ``## Handoff`` and
    ``## Retrospective`` when the plan has none.

    A nested subplan's entry goes in the subplan's own Log. There is no mainline
    guard, since a Log entry belongs with the work, on the feature branch.

    A note naming a local path (``/tmp/probe.py``, ``~/notes``, ``C:\\x``) is
    refused before anything is written. A plan is a shared record, and the Log is
    append-only, so the path would otherwise stay in it or be rewritten later,
    which is the edit the Log forbids.

    The entry itself changes nothing the index shows, but the working tree around
    it can: a local merge resolves the index with ``merge=union`` and can leave a
    row duplicated, and the ``post-merge`` hook's repair can be left uncommitted
    (a fast-forward, or a merge commit a remote already holds). A
    commit of the plan alone then trips the validate hook, since pre-commit
    stashes the unstaged repair and checks the stale index. So a tracked index
    that has gone stale is refreshed and committed with the entry, as every other
    lifecycle command does. An index that was already regenerated and left
    uncommitted reads as fresh, since the working file is what is compared, so it
    is told apart by differing from ``HEAD`` and goes into the commit the same
    way, as ``finish`` takes it. A repo with no index is left without one.
    """
    root = Path.cwd()
    plan, nested, label = _resolve_ref(root / PLANS_DIR, ref)
    target = nested or plan

    if summary is not None and (not summary.strip() or "\n" in summary.strip()):
        _err("--summary must be one line of text.")
        raise typer.Exit(1)
    entry = _note_entry(
        sys.stdin.read() if note == "-" else note, allow_local_paths=allow_local_paths
    )

    slug = nested.stem[2:] if nested is not None else _read_plan(root, plan).slug
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err(f"cannot read {_shown(target, root)}: {exc}")
        raise typer.Exit(1) from None
    target.write_text(_append_log(text, entry), encoding="utf-8")
    typer.echo(f"logged to {_shown(target, root)}")

    if no_commit:
        return
    _commit(
        root,
        f"plan [log]: {label} - {summary.strip() if summary else slug}",
        [target, *_index_repair(root)],
    )


@app.command()
def handoff(
    ref: str = typer.Argument(..., help="Plan number, e.g. 005."),
) -> None:
    """Commit a rewritten ``## Handoff``, and nothing else.

    The Handoff is the one section of a plan that is rewritten in place. This
    commits the plan file once it has been, on the current branch, as
    ``plan [handoff]: {NNN} - <slug>``. It refuses when the file differs from
    ``HEAD`` anywhere outside that section, since the subject would then hide the
    other change, and when the section did not change.
    """
    root = Path.cwd()
    plan, nested, label = _resolve_ref(root / PLANS_DIR, ref)
    if nested is not None:
        number = label[:-1]
        _err(
            f"{label} is a nested subplan; the Handoff is the umbrella's: run "
            f"`planners handoff {number}`."
        )
        raise typer.Exit(1)
    meta = _read_plan(root, plan)
    shown = _shown(plan, root)

    # `./` reads the path from `root`, as `_frontmatter_at_head` does.
    before = proc.git_out(root, ["show", f"HEAD:./{shown.as_posix()}"])
    if before is None:
        _err(f"{shown} is not committed yet; commit the plan first.")
        raise typer.Exit(1)
    current = plan.read_text(encoding="utf-8")
    changed = _changed_outside("Handoff", current, before)
    if changed is not None:
        _err(f"error: {shown}: {changed}.")
        _err("nothing committed; `handoff` commits a change to the Handoff only.")
        raise typer.Exit(1)
    if _split_section(current, "Handoff")[1] == _split_section(before, "Handoff")[1]:
        _err(f"the Handoff of plan {label} has not changed; nothing to commit.")
        raise typer.Exit(1)

    paths = [plan, *_index_repair(root)]
    _commit(root, f"plan [handoff]: {label} - {meta.slug}", paths, rerun=True)
    typer.echo(f"committed the Handoff of plan {label}")


def _work_authored(root: Path, plan: Path, text: str) -> str | None:
    """The authored date of the plan's last work commit, or ``None`` when unknown.

    That is the newest commit past the plan's base that touches something besides
    the plan's own files and the index, merges left out. The plan's own commits
    come after the work (the final Log entry, the Retrospective), so the date of
    ``HEAD`` would date the paperwork. The base is the one the activation entry
    recorded, else the detected mainline. ``None`` when there is no base, or no
    such commit past it: a plan worked on the mainline, or one whose work is all
    in its own directory.
    """
    base = _plan_base(text, base_mod.detect(root))
    if base is None:
        return None
    # Past both the remote base and the local one: either can lag the other, and
    # a commit on whichever is ahead is the base's work, not the plan's, even when
    # the branch merged it in.
    excluded = [
        f"^{ref}" for ref in (f"origin/{base}", base) if proc.ref_exists(root, ref)
    ]
    if not excluded:
        return None
    found = ahead_mod.commits(root, "HEAD", *excluded, merges=False)
    plan_dir = plan.parent.relative_to(root).as_posix()
    for commit in found or []:
        if not commit.is_own(plan_dir):
            return _authored(root, commit.sha)
    return None


@app.command()
def conclude(
    ref: str = typer.Argument(..., help="Plan number, e.g. 005."),
    no_pr: bool = typer.Option(
        False,
        "--no-pr",
        help="Record pr: null; the branch merges locally, not through a PR.",
    ),
    no_commit: bool = typer.Option(
        False, "--no-commit", help="Write only — no index refresh, no commit."
    ),
) -> None:
    """Close a finished plan as done: frontmatter, index, and commit.

    The ``done`` counterpart of ``retire``, run by ``close`` on the feature branch
    after the final Log entry and the Retrospective, before the merge.
    ``concluded`` is the authored date of the last work commit on the branch,
    else of ``HEAD``, so it is read from git rather than typed; ``created`` stands
    in when that date is older than the plan. A ``branch`` or ``pr`` that was never
    filled becomes ``null``, since the plan is closed and they are confirmed
    absent. The commit is ``plan [close]`` and carries the plan
    file as it stands, so a Retrospective written by hand goes in with it.
    ``--no-pr`` is the close that merges locally: ``pr`` is ``null`` even when a
    PR was opened and then closed unmerged.

    Refuses a nested subplan (``subplans --finish <letter>`` closes one), a
    plan that is not ``active`` or ``implemented``, an umbrella with unfinished
    subplans, and, when committing, a HEAD off the plan's recorded branch.
    """
    root = Path.cwd()
    plan = _resolve_plan(root / PLANS_DIR, ref)
    meta = _read_plan(root, plan)

    resuming = _resuming(root, plan, meta.status, Status.done, no_commit=no_commit)
    if meta.status not in (Status.active, Status.implemented) and not resuming:
        closed = meta.status in CLOSED_STATUSES
        _err(
            f"plan {meta.prefix} is {meta.status.value}; "
            + (
                "it is closed."
                if closed
                else "only an active or implemented plan can be concluded."
            )
        )
        raise typer.Exit(1)

    # `concluded` dates the branch HEAD is on, so it must be the plan's.
    if not no_commit and meta.branch:
        current = base_mod.detect(root).current
        if current != meta.branch:
            _err(
                f"error: plan {meta.prefix} is not concluded: it records branch "
                f"'{meta.branch}', but HEAD is on "
                f"'{current or 'a detached HEAD'}'."
            )
            raise typer.Exit(1)

    if resuming:
        typer.echo(f"committing the earlier change to {_shown(plan, root)}")
    else:
        _refuse_open_subplans(plan, meta.prefix, "concluding")
        text = plan.read_text(encoding="utf-8")
        _, body = split_frontmatter(text)
        meta.status = Status.done
        meta.conclude_at(_work_authored(root, plan, text) or _authored(root) or _now())
        meta.branch = meta.branch or None
        meta.pr = None if no_pr else meta.pr or None
        plan.write_text(meta.render_frontmatter() + body, encoding="utf-8")
        typer.echo(f"concluded {_shown(plan, root)} at {meta.concluded}")

    if no_commit:
        return
    readme = _refresh_index(root)
    _commit(root, f"plan [close]: {meta.prefix} - {meta.slug}", [plan, readme])


def _plan_status(
    root: Path, plan: Path, assignment: str, planned: dict[Path, str]
) -> str:
    """Add one ``<letter>=<status>`` to ``planned``, or exit; writes nothing.

    Returns the line that reports the change, for once it has been written.

    Every assignment is checked here, before any is applied, so a bad one among
    several refuses the whole command rather than the part of it that came after.
    """
    letter, sep, value = assignment.partition("=")
    letter, value = letter.strip(), value.strip()
    if not sep or not re.fullmatch(r"[a-z]", letter):
        _err(f"--set takes <letter>=<status>, got {assignment!r}.")
        raise typer.Exit(1)
    try:
        status = Status(value)
    except ValueError:
        allowed = ", ".join(s.value for s in Status)
        _err(f"invalid status {value!r}; use one of: {allowed}.")
        raise typer.Exit(1) from None
    path = _subplan_by_letter(plan.parent, letter)
    if path is None:
        _err(f"no subplan {letter!r} under {plan.parent / SUBPLANS_DIRNAME}.")
        raise typer.Exit(1)
    text = planned.get(path)
    if text is None:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            _err(f"cannot read {_shown(path, root)}: {exc}")
            raise typer.Exit(1) from None
    if split_frontmatter(text)[0] is None:
        # A status can be repaired in a frontmatter that exists. One is never
        # invented: a file without it is somebody's notes, not a subplan.
        _err(f"{_shown(path, root)} has no frontmatter; it is not a subplan.")
        raise typer.Exit(1)
    planned[path] = set_frontmatter_key(text, "status", status.value)
    return f"set {path.name} to {status.value}"


def _one_subplan(
    root: Path, plan: Path, letter: str, option: str
) -> tuple[Path, str, SubplanMetadata]:
    """The subplan ``letter`` of the umbrella ``plan``, read, or exit."""
    if not re.fullmatch(r"[a-z]", letter):
        _err(f"{option} takes a subplan's letter, got {letter!r}.")
        raise typer.Exit(1)
    path = _subplan_by_letter(plan.parent, letter)
    if path is None:
        directory = _shown(plan.parent / SUBPLANS_DIRNAME, root)
        _err(f"no subplan {letter!r} under {directory}.")
        raise typer.Exit(1)
    try:
        text = path.read_text(encoding="utf-8")
        return path, text, SubplanMetadata.from_text(text, path.name)
    except (SubplanError, OSError, UnicodeDecodeError) as exc:
        _err(f"cannot read {_shown(path, root)}: {exc}")
        raise typer.Exit(1) from None


def _refuse_off_branch(
    root: Path, umbrella: PlanMetadata, sub: SubplanMetadata, label: str
) -> None:
    """Exit when HEAD is on neither the umbrella's branch nor the subplan's own.

    The mainline's copy of an umbrella reads as active too, and after a branch
    merges partway so can its subplans, so the statuses alone would let the change
    be written away from the work. It is checked ahead of the subplan's status,
    which that copy may be behind on. An umbrella that records no branch passes.
    """
    branches = [branch for branch in (umbrella.branch, sub.branch) if branch]
    current = base_mod.detect(root).current
    if not branches or current in branches:
        return
    recorded = " or ".join(f"'{branch}'" for branch in branches)
    where = "detached" if current is None else f"on '{current}'"
    _err(
        f"error: nothing changed for subplan {label}: its work is on {recorded}, "
        f"but HEAD is {where}. Run it in the plan's worktree."
    )
    raise typer.Exit(1)


def _refuse_loose_siblings(root: Path, plan: Path, own: Path, label: str) -> None:
    """Exit when a commit of the umbrella would leave out another subplan's status.

    The umbrella's table has a row for every subplan, so committing it with the
    file of one alone would publish the others' new statuses without the files that
    are their record. A sibling is not swept into the commit instead, since its
    change, and its Log entry, belong with its own work. An edit that leaves a
    sibling's status as ``HEAD`` has it is not in the table, and is ignored.
    """
    loose = [
        path
        for path in _subplan_files(plan.parent)
        if path != own
        and not _is_unmodified(root, path)
        and _frontmatter_at_head(root, path).get("status")
        != parse_frontmatter(
            split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))[0]
            or ""
        ).get("status")
    ]
    if not loose:
        return
    named = _series([path.name for path in loose], "and")
    has, it, belongs = (
        ("has", "it", "it belongs")
        if len(loose) == 1
        else ("have", "them", "they belong")
    )
    specs = shlex.join(str(_shown(path, root)) for path in (*loose, plan))
    _err(
        f"error: nothing changed for subplan {label}: {named} {has} a status that is "
        "not committed, and this commit would carry the table's row without the file."
    )
    _err(f"commit {it} first, with the work {belongs} to: git add {specs}")
    raise typer.Exit(1)


def _refuse_start(plan: Path, umbrella: PlanMetadata, sub: SubplanMetadata) -> None:
    """Exit when the subplan ``sub`` is not one that can start now."""
    label = f"{umbrella.prefix}{sub.letter}"
    set_status = f"`planners subplans {umbrella.prefix} --set {sub.letter}="
    if sub.status == Status.blocked:
        note = subplans_mod.table_note(plan.read_text(encoding="utf-8"), sub.letter)
        _err(
            f"subplan {label} is blocked: "
            + (note or "the table's Note column does not say on what")
        )
        _err(f"when the wait is over, set it back with {set_status}draft`.")
        raise typer.Exit(1)
    if sub.status not in (Status.draft, Status.inactive):
        _err(
            f"subplan {label} is {sub.status.value}; only a draft or inactive subplan "
            f"can be started. {set_status}active` returns one to work."
        )
        raise typer.Exit(1)

    found = {meta.letter: meta.status for meta in _load_subplans(plan)[0]}
    waiting = [need for need in sub.needs if found.get(need) != Status.done]
    if not waiting:
        return
    named = ", ".join(
        f"{need} ({found[need].value if need in found else 'no readable subplan'})"
        for need in waiting
    )
    _err(f"subplan {label} is not started: it needs {named}, which must be done first.")
    if any(found.get(need) == Status.retired for need in waiting):
        _err(f"take a retired one out of the needs: line of {sub.filename}.")
    raise typer.Exit(1)


def _start_subplan(root: Path, plan: Path, letter: str) -> None:
    """The work of ``subplans --start``: mark one subplan active and commit it.

    A subplan already ``active`` with the change uncommitted, by an earlier run
    whose commit failed or by ``--set``, has that commit made. The umbrella is
    committed as it stands, so a Handoff rewritten beforehand goes in with it.
    """
    path, text, sub = _one_subplan(root, plan, letter, "--start")
    umbrella = _read_plan(root, plan)
    label = f"{umbrella.prefix}{letter}"
    if umbrella.status != Status.active:
        _err(
            f"plan {umbrella.prefix} is {umbrella.status.value}; a subplan starts "
            "under an active umbrella."
        )
        raise typer.Exit(1)
    _refuse_off_branch(root, umbrella, sub, label)

    resuming = _resuming(root, path, sub.status, Status.active, no_commit=False)
    if sub.status == Status.active and not resuming:
        typer.echo(f"subplan {label} is already active; nothing to do.")
        return
    if not resuming:
        _refuse_start(plan, umbrella, sub)

    _refuse_loose_siblings(root, plan, path, label)

    if resuming:
        _sync_subplans(root, plan, {})
        typer.echo(f"committing the earlier change to {_shown(path, root)}")
    else:
        updated = set_frontmatter_key(text, "status", Status.active.value)
        _sync_subplans(root, plan, {path: updated})
        typer.echo(f"set {path.name} to active")
    _commit(
        root,
        f"plan [activate]: {label} - {sub.step}",
        [path, plan, *_index_repair(root)],
        rerun=True,
    )


def _finish_subplan(
    root: Path, plan: Path, letter: str, *, commit: bool, allow_local_paths: bool
) -> None:
    """The work of ``subplans --finish``: log one subplan's result and mark it done.

    The files are left for the work's last commit unless ``commit`` is set. A subplan
    that is ``done`` here and not yet at HEAD was changed by an earlier run, or by
    ``--set``, and is taken as well. Its note is written then too, unless the Log
    already ends with it, which is what a run whose commit failed leaves behind.
    """
    path, text, sub = _one_subplan(root, plan, letter, "--finish")
    umbrella = _read_plan(root, plan)
    prefix = umbrella.prefix
    label = f"{prefix}{letter}"
    # Checked without `commit` too: the files are left to be committed where they
    # are written, with the work, and that is on its branch.
    _refuse_off_branch(root, umbrella, sub, label)
    pending = _resuming(root, path, sub.status, Status.done, no_commit=False)
    if sub.status not in (Status.active, Status.implemented) and not pending:
        _err(
            f"subplan {label} is {sub.status.value}; only an active or implemented "
            "subplan can be finished."
        )
        raise typer.Exit(1)
    if commit:
        _refuse_loose_siblings(root, plan, path, label)

    entry = _note_entry(sys.stdin.read(), allow_local_paths=allow_local_paths)
    if pending and entries.ends_with_entry(_split_section(text, "Log")[1], entry):
        _sync_subplans(root, plan, {})
        typer.echo(
            f"{_shown(path, root)} is already done and its Log already ends with this "
            "entry; it is not written again"
        )
    else:
        updated = set_frontmatter_key(text, "status", Status.done.value)
        _sync_subplans(root, plan, {path: _append_log(updated, entry)})
        typer.echo(f"logged to {_shown(path, root)} and set it to done")

    if commit:
        paths = [path, plan, *_index_repair(root)]
        _commit(root, f"plan [log]: {label} - {sub.step}", paths, rerun=True)
    else:
        specs = shlex.join(str(_shown(changed, root)) for changed in (path, plan))
        typer.echo(f"commit them with the work: git add {specs}")

    metas, _ = _load_subplans(plan)
    named = subplans_mod.handoff_next(plan.read_text(encoding="utf-8"), prefix, metas)
    if named == letter:
        _warn(
            f"reminder: the Handoff of plan {prefix} still names {label} as the next "
            "subplan; rewrite it to name the one that follows. `planners handoff "
            f"{prefix}` commits a rewrite that has no other change beside it."
        )


def _print_open(plan: Path, prefix: str) -> None:
    """The work of ``subplans --open``: what each subplan's Log leaves open.

    A subplan that cannot be read is reported, and the exit is then non-zero, since
    what it holds is missing from the list.
    """
    metas, unreadable = _load_subplans(plan)
    if not metas and not unreadable:
        typer.echo(f"plan {prefix} has no nested subplans")
    without: list[str] = []
    for sub in metas:
        path = plan.parent / SUBPLANS_DIRNAME / sub.filename
        items = subplans_mod.open_items(path.read_text(encoding="utf-8"))
        if not items:
            without.append(f"{prefix}{sub.letter} ({sub.status.value})")
            continue
        typer.echo(f"{prefix}{sub.letter}  {sub.status.value}  {sub.filename}")
        for item in items:
            typer.echo(textwrap.indent(item, "  "))
    if without:
        headings = _series(subplans_mod.OPEN_HEADINGS, "or")
        typer.echo(f"nothing under {headings}: {', '.join(without)}")
    if unreadable:
        for error in unreadable:
            _err(error)
        raise typer.Exit(1)


def _refuse_mixed_modes(modes: dict[str, bool]) -> None:
    """Exit when more than one of ``modes`` was asked for in one call."""
    asked = [name for name, given in modes.items() if given]
    if len(asked) > 1:
        _err(f"{_series(asked, 'and')} cannot be combined.")
        raise typer.Exit(1)


@app.command()
def subplans(
    ref: str = typer.Argument(..., help="The umbrella's plan number, e.g. 005."),
    start_: str | None = typer.Option(
        None,
        "--start",
        help="<letter>: set one subplan active, regenerate the table, and commit "
        "both. Refuses a blocked subplan, and one that needs a subplan that is not "
        "done.",
    ),
    finish_: str | None = typer.Option(
        None,
        "--finish",
        help="<letter>: append the Log entry given on stdin, set the subplan done, "
        "and regenerate the table. The files are left for the work's last commit.",
    ),
    open_: bool = typer.Option(
        False,
        "--open",
        help="Print what each subplan's Log holds under Deferred, Gaps, Not verified, "
        "and Surprises, and name the subplans that hold nothing there. Reads only.",
    ),
    commit: bool = typer.Option(
        False,
        "--commit",
        help="With --finish: commit the plan files alone.",
    ),
    allow_local_paths: bool = typer.Option(
        False,
        "--allow-local-paths",
        help="With --finish: write the entry even though it names an absolute or "
        "home-directory path, which normally refuses.",
    ),
    write: bool = typer.Option(
        False,
        "--write",
        help="Regenerate the Status column of the umbrella's table from the "
        "subplan frontmatter.",
    ),
    set_: list[str] | None = typer.Option(
        None,
        "--set",
        help="<letter>=<status>: change one subplan's status and regenerate the "
        "table in the same step. Repeatable.",
    ),
    require_closed: bool = typer.Option(
        False,
        "--require-closed",
        help="Exit non-zero when a subplan is draft, active, implemented, or blocked: "
        "the check "
        "an umbrella passes before it closes.",
    ),
) -> None:
    """List a plan's nested subplans, and check them against the umbrella's table.

    The subplan's frontmatter is the status of record; the table is generated from
    it. Exits non-zero when the two disagree, when a subplan cannot be read or
    breaks a rule, or, with ``--require-closed``, when one is unfinished.

    ``--start`` and ``--finish`` take one subplan through its work and print what
    they did in place of the list. ``--open`` prints what the subplans' Logs leave
    open, for the umbrella's Handoff and the report at the end of a run. ``--set``
    makes every other status change, and writes no commit.

    ``--start`` and ``--finish`` refuse on a branch other than the one the umbrella
    or the subplan records. ``--start``, and ``--finish`` with ``--commit``, refuse
    while another subplan has a status that is not committed, since the commit
    carries the whole table.
    """
    _refuse_mixed_modes(
        {
            "--start": start_ is not None,
            "--finish": finish_ is not None,
            "--open": open_,
            "--set": bool(set_),
            "--write": write and not set_,
            "--require-closed": require_closed and not (set_ or write),
        }
    )
    if (commit or allow_local_paths) and finish_ is None:
        given = "--commit" if commit else "--allow-local-paths"
        _err(f"{given} applies to --finish only.")
        raise typer.Exit(1)

    root = Path.cwd()
    plan = _resolve_plan(root / PLANS_DIR, ref)
    prefix = plan.parent.name.split("-", 1)[0]
    if start_ is not None:
        _start_subplan(root, plan, start_)
        return
    if finish_ is not None:
        _finish_subplan(
            root, plan, finish_, commit=commit, allow_local_paths=allow_local_paths
        )
        return
    if open_:
        _print_open(plan, prefix)
        return

    planned: dict[Path, str] = {}
    changes = [
        _plan_status(root, plan, assignment, planned) for assignment in set_ or []
    ]
    if write or planned:
        # The listing below reports what cannot be read, so it is not warned twice.
        _sync_subplans(root, plan, planned, warn=False)
    for change in changes:
        typer.echo(change)

    metas, problems = _load_subplans(plan)

    if not metas and not problems:
        typer.echo(f"plan {prefix} has no nested subplans")
    width = max((len(meta.filename) for meta in metas), default=0)
    for meta in metas:
        typer.echo(
            f"{prefix}{meta.letter}  {meta.status.value:<{_STATUS_WIDTH}}  "
            f"{meta.filename:<{width}}  branch: {meta.branch or '-'}  "
            f"needs: {', '.join(meta.needs) or '-'}"
        )
        problems.extend(f"{meta.filename}: {error}" for error in meta.validate())

    set_errors = subplans_mod.check_set(metas)
    problems.extend(set_errors)
    # The order is of the work to be run, so a retired subplan is not a node in
    # it. Left in, one with no needs would print as a root of the chain.
    live = [meta for meta in metas if meta.status != Status.retired]
    if any(meta.needs for meta in live) and not set_errors:
        order = subplans_mod.render_order(subplans_mod.phases(live))
        typer.echo(f"order: {order}")

    problems.extend(
        subplans_mod.table_disagreements(plan.read_text(encoding="utf-8"), metas)
    )

    if require_closed:
        problems.extend(
            f"{meta.letter}: still {meta.status.value} ({meta.filename})"
            for meta in metas
            if meta.status in subplans_mod.UNFINISHED_STATUSES
        )

    if problems:
        for problem in problems:
            _err(f"{_shown(plan, root)}: {problem}")
        _err(f"{len(problems)} problem(s) in plan {prefix}'s subplans")
        raise typer.Exit(1)


def _split_section(
    text: str, title: str
) -> tuple[tuple[str | None, tuple[str, ...], tuple[str, ...]], str]:
    """``text`` as ((frontmatter, lines before the section, lines after it), it).

    The section is the one headed ``## <title>``. The lines on either side of it
    keep only the non-blank ones, so a blank line added around a new section does
    not read as a change outside it. A plan with no such section has every line
    before it and none after.
    """
    fm, body = split_frontmatter(text)
    lines = body.splitlines(keepends=True)
    start, end = section_span(body, title) or (len(lines), len(lines))

    def kept(part: list[str]) -> tuple[str, ...]:
        return tuple(line.rstrip("\n") for line in part if line.strip())

    return (fm, kept(lines[:start]), kept(lines[end:])), "".join(lines[start:end])


def _changed_outside(title: str, current: str, before: str) -> str | None:
    """Why ``current`` differs from ``before`` outside its ``title`` section.

    ``None`` when it does not. The parts on either side of the section are compared
    in place, so one moved among the other sections is a change outside it. The one
    exception is a plan without the section at ``HEAD``: the first one may land
    anywhere, since a Log goes ahead of a ``## Handoff``, and a Handoff ahead of a
    ``## Retrospective``, which splits the rest of the body in two.
    """
    (fm_now, head_now, tail_now), section_now = _split_section(current, title)
    (fm_before, head_before, tail_before), section_before = _split_section(
        before, title
    )
    if section_before and not section_now:
        return f"its {title} was removed"
    if fm_now != fm_before:
        return f"changed outside its {title}"
    if section_before:
        same = (head_now, tail_now) == (head_before, tail_before)
    else:
        same = head_now + tail_now == head_before
    return None if same else f"changed outside its {title}"


def _review_commit(root: Path, *, allow_branch: bool) -> None:
    """Commit the Log entries a review wrote, and nothing else.

    Stages the top-level plan files whose ``## Log`` changed against ``HEAD``.
    Refuses when one of them changed anywhere else (a review never edits a plan's
    spec or frontmatter) or is an active, implemented, or blocked plan (whose file
    a review never edits, since its owner may be working on it elsewhere).
    """
    # `--relative` lists the paths from `root`. Without it git lists them from
    # the top of the repository, which no pattern below matches when `root` is a
    # directory below that.
    diff = proc.git_out(
        root, ["diff", "--name-only", "--relative", "HEAD", "--", str(PLANS_DIR)]
    )
    if diff is None:
        _err("cannot read the working tree's changes; is this a git repo with commits?")
        raise typer.Exit(1)
    pattern = re.compile(rf"^{re.escape(PLANS_DIR.as_posix())}/[^/]+/{PLAN_FILENAME}$")
    candidates = [line for line in diff.splitlines() if pattern.match(line)]

    staged: list[str] = []
    problems: list[str] = []
    for rel in candidates:
        path = root / rel
        if not path.is_file():
            problems.append(f"{rel}: deleted; a review never removes a plan")
            continue
        current = path.read_text(encoding="utf-8")
        # `./` reads the path from `root`, as `_frontmatter_at_head` does.
        before = proc.git_out(root, ["show", f"HEAD:./{rel}"])
        if before is None:
            continue
        changed = _changed_outside("Log", current, before)
        if changed is not None:
            problems.append(f"{rel}: {changed}")
            continue
        if _split_section(current, "Log")[1] == _split_section(before, "Log")[1]:
            continue
        try:
            meta = PlanMetadata.from_text(current, dirname=path.parent.name)
        except PlanError as exc:
            problems.append(f"{rel}: {exc}")
            continue
        if meta.status in review_mod.CAREFUL_STATUSES:
            problems.append(
                f"{rel}: plan {meta.prefix} is {meta.status.value}; a review never "
                "edits it, so its suggested entry goes where the work lives"
            )
            continue
        staged.append(rel)

    if problems:
        for problem in problems:
            _err(f"error: {problem}")
        _err("nothing committed; `review --commit` carries Log entries only.")
        raise typer.Exit(1)
    if not staged:
        _err("no plan has a changed Log; nothing to commit.")
        raise typer.Exit(1)

    _guard_base_branch(root, "plan [review]", allow_branch=allow_branch)
    readme = _refresh_index(root)
    paths = [*(root / rel for rel in staged), readme]
    noun = "plan" if len(staged) == 1 else "plans"
    _commit(root, f"plan [review]: {len(staged)} {noun}", paths)
    typer.echo(f"committed review notes for {len(staged)} {noun}")


@app.command()
def review(
    ref: str | None = typer.Argument(
        None, help="One plan to review, whatever its status, e.g. 011 (or 012a)."
    ),
    status: list[str] | None = typer.Option(
        None,
        "--status",
        "-s",
        help=_status_help("review"),
    ),
    json_: bool = typer.Option(
        False, "--json", help="Emit the report as JSON, for the review skill."
    ),
    stale_days: int = typer.Option(
        14,
        "--stale-days",
        min=0,
        help="Idle days after which an active, implemented, or blocked plan's branch "
        "is flagged.",
    ),
    commit: bool = typer.Option(
        False,
        "--commit",
        help="Commit the Log entries a review wrote (draft, done, retired, and "
        "inactive plans only), with a refreshed index.",
    ),
    allow_branch: bool = typer.Option(
        False,
        "--allow-branch",
        help="With --commit: commit even though HEAD is off the repo's mainline.",
    ),
) -> None:
    """Report what changed in the repo around each plan. Reads only.

    For each selected plan: the commits and tags since it was created (or last
    reviewed), the code paths and ``module.function`` names it mentions and
    whether they still exist, the plans it names, and for an active, implemented,
    or blocked plan the state of its branch, worktree, and PR. The ``review`` skill
    turns this into a verdict and a Log entry per plan; ``--commit`` then commits
    those entries, and is the only form that writes.
    """
    root = Path.cwd()
    if commit:
        if ref is not None or status or json_:
            _err(
                "--commit takes no plan, --status, or --json; it commits what changed."
            )
            raise typer.Exit(1)
        _review_commit(root, allow_branch=allow_branch)
        return
    if allow_branch:
        _err("--allow-branch applies to --commit only.")
        raise typer.Exit(1)

    plans_dir = root / PLANS_DIR
    statuses = _statuses(status)

    only: str | None = None
    if ref is not None:
        if status:
            _err("pass a plan or --status, not both.")
            raise typer.Exit(1)
        found = _resolve_ref(plans_dir, ref)
        if found.nested is not None:
            _warn(
                f"note: {found.label} is a nested subplan; reviewing its umbrella, "
                "whose evidence covers it."
            )
        only = found.plan.parent.name.split("-", 1)[0]

    mainline = base_mod.detect(root)
    try:
        report = review_mod.gather(
            root,
            plans_dir,
            statuses=statuses,
            only=only,
            stale_days=stale_days,
            now=_now(),
            mainline=mainline.branches[0] if mainline.resolved else None,
        )
    except review_mod.ReviewError as exc:
        _err(f"error: {exc}")
        raise typer.Exit(1) from None

    if json_:
        typer.echo(json.dumps(asdict(report), indent=2))
    else:
        typer.echo(review_mod.render_text(report), nl=False)


@app.command()
def base(
    repo_path: Path = typer.Argument(Path("."), help="Repo root (a git worktree)."),
    all_: bool = typer.Option(
        False,
        "--all",
        help="Print every detected mainline branch, one per line, in resolution "
        "order (default: only the first).",
    ),
) -> None:
    """Print the repo's mainline branch(es) — where plan commits belong.

    One detection implementation, shared by the ``add``/``finalize`` guard and by
    the lifecycle skills, so the convention is not re-described in prose that can
    drift from the code. Exits non-zero and prints nothing to stdout when no
    mainline resolves, so a script can branch on it.

    This reports what git's refs say *now*; it is not a record of where a repo's
    existing plans were actually committed. See :func:`planners.base.detect`.
    """
    _require_repository(repo_path)
    mainline = base_mod.detect(repo_path)

    if mainline.unborn:
        _err(
            "no commits yet, so no mainline branch exists; the first plan can be "
            "added on whatever branch this repo starts on."
        )
        raise typer.Exit(1)
    if not mainline.resolved:
        _err(
            "could not determine a mainline branch: no 'dev', no "
            "refs/remotes/origin/HEAD, and no local 'main' or 'master'. Run `git "
            "remote set-head origin --auto` to record the remote's default "
            "branch, or pass --allow-branch to planners add."
        )
        raise typer.Exit(1)

    for name in mainline.branches if all_ else mainline.branches[:1]:
        typer.echo(name)

    if mainline.thin:
        _err(f"note: {base_mod.THIN_NOTE}")


@app.command()
def remote(
    repo_path: Path = typer.Argument(Path("."), help="Repo root (a git worktree)."),
    as_json: bool = typer.Option(
        False, "--json", help="Print the classification as a JSON object."
    ),
) -> None:
    """Print what kind of remote ``origin`` is and what the lifecycle does about it.

    The kind is one of github, single-branch, other-forge, bare, or none, read
    from the URL and config only; the remote is never contacted. To override the
    built-in host table for every clone, commit ``.planners/config.toml`` with
    ``kind = "<kind>"`` under ``[remote]``; ``git config planners.remoteKind
    <kind>`` overrides it for one clone.
    The lifecycle skills branch on this: a non-github kind skips the draft PR and
    closes through the no-PR path.
    """
    _require_repository(repo_path)
    origin = remote_mod.classify(repo_path)
    if origin.note:
        _warn(f"warning: {origin.note}")
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "kind": origin.kind.value,
                    "url": origin.url,
                    "host": origin.host,
                    "source": origin.source,
                    "effects": remote_mod.effects(origin.kind),
                },
                indent=2,
            )
        )
        return
    where = origin.host or origin.url or "no remote"
    typer.echo(f"origin: {origin.kind.value} ({where}; {origin.source})")
    for line in remote_mod.effects(origin.kind):
        typer.echo(f"  {line}")


@app.command()
def index(
    repo_path: Path = typer.Argument(
        Path("."), help="Repo root (contains .planners/)."
    ),
    cols: str | None = typer.Option(
        None,
        "--cols",
        help="Column set: curated | all. Default: the set the index is already "
        "in, curated for a new one.",
    ),
    after_merge: bool = typer.Option(
        False,
        "--after-merge",
        help="Amend a changed index into HEAD when HEAD is the merge commit git "
        "has just made and no remote branch holds it. What the post-merge hook "
        "passes; outside that hook it leaves the change uncommitted.",
    ),
) -> None:
    """Regenerate <repo>/.planners/README.md (title + plans table) from frontmatter.

    A repo with no ``.planners/plans/`` directory has nothing to index, and the
    command writes nothing there: the post-merge hook runs it after every clean
    merge, and a repo that carries the hooks before its first plan would
    otherwise be left with an untracked ``.planners/README.md`` each time. The
    check is on the directory, not the plan count, so a repo whose plans were
    all removed still gets its index regenerated. The commands that create a
    plan write the index themselves, so the first plan still lands with one.

    ``--after-merge`` is the hook's form. A merge resolves the index with
    ``merge=union``, which can leave a row duplicated, and only once the merge
    commit exists are both sides' plan files on disk to regenerate from. The
    repair then belongs in that commit, so it is amended in, with the message
    kept, when the commit is the one the merge has just made and is still local.
    See :mod:`planners.aftermerge` for the cases that are left as an uncommitted
    change instead, a run outside the hook among them.
    """
    if cols is not None and cols not in INDEX_COLS:
        _err(f"--cols must be 'curated' or 'all', got {cols!r}")
        raise typer.Exit(1)
    _require_repository(repo_path)
    if not (repo_path / PLANS_DIR).is_dir():
        typer.echo(f"no {PLANS_DIR.as_posix()}/; nothing to index")
        return
    readme = _refresh_index(repo_path, cols=cols)
    typer.echo(f"updated {readme}")
    if after_merge:
        typer.echo(aftermerge.repair(repo_path.resolve(), INDEX_PATH.as_posix()))


# Not named `list`, which would shadow the builtin in this module's annotations.
@app.command(name="list")
def list_plans(
    repo_path: Path = typer.Argument(
        Path("."), help="Repo root (contains .planners/)."
    ),
    status: list[str] | None = typer.Option(
        None,
        "--status",
        "-s",
        help=_status_help("list"),
    ),
    json_: bool = typer.Option(
        False, "--json", help="Print the plans as a JSON array in place of the table."
    ),
) -> None:
    """Print a repo's plans as a table: number, status, branch, and title. Reads only.

    Lists open plans unless ``--status`` says otherwise, in the order of the index
    (``.planners/README.md``).

    The table shows the plan files in this checkout. An open plan's later status
    changes are committed on its feature branch, so the mainline can list a plan as
    ``active`` that its branch has marked ``implemented``.
    """
    _require_repository(repo_path)
    statuses = _statuses(status)
    plans_dir = repo_path / PLANS_DIR
    if not plans_dir.is_dir():
        _err(
            f"no plans directory at {plans_dir.resolve()}; run this from a repo root, "
            "or pass one."
        )
        raise typer.Exit(1)

    metas = _collect_metas(plans_dir)
    listed = sort_plans([meta for meta in metas if meta.status in statuses])
    if json_:
        records = [meta.to_record() for meta in listed]
        typer.echo(json.dumps(records, indent=2))
        return
    if not metas:
        # Every plan may have been skipped as unreadable, which is not "no plans".
        found = "readable plans" if _plan_files(plans_dir) else "plans"
        typer.echo(f"no {found} in {plans_dir}")
        return
    if not listed:
        typer.echo(f"no {_series(statuses, 'or')} plans; `-s all` lists every plan")
        return

    rows = [("plan", "status", "branch", "title")]
    rows += [
        (meta.prefix, meta.status.value, meta.branch or "-", meta.title or meta.slug)
        for meta in listed
    ]
    # The title is last and unpadded, so a long one wraps and a pipe gets it whole.
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    for *cells, title in rows:
        padded = [f"{cell:<{width}}" for cell, width in zip(cells, widths, strict=True)]
        typer.echo("  ".join([*padded, title]))


@app.command()
def schema(
    model: str | None = typer.Argument(
        None, help="Schema model name (default: PlanMetadata)."
    ),
    list_models: bool = typer.Option(
        False, "--list", help="List available schema models."
    ),
) -> None:
    """Print the plan metadata schema with per-field descriptions."""
    if list_models:
        typer.echo("PlanMetadata")
        return
    if model not in (None, "PlanMetadata"):
        _err(f"unknown schema model: {model!r}; only 'PlanMetadata' is defined.")
        raise typer.Exit(1)
    typer.echo("PlanMetadata — plan-file frontmatter schema\n")
    for doc in PlanMetadata.schema():
        typer.echo(f"  {doc.name:<10} {doc.type:<12} {doc.description}")


def _subplan_violations(plan: Path) -> list[str]:
    """Every rule the nested subplans under ``plan``'s directory break.

    Stricter than :func:`_subplan_files` about names: here a markdown file that is
    not ``<letter>-<step>.md`` is a violation, because opting in to the check is
    saying the directory holds subplans and nothing else.
    """
    directory = plan.parent / SUBPLANS_DIRNAME
    if not directory.is_dir():
        return []
    found: list[str] = []
    metas: list[SubplanMetadata] = []
    for child in sorted(directory.iterdir()):
        if not child.is_file() or child.suffix != ".md":
            continue
        try:
            meta = SubplanMetadata.from_text(
                child.read_text(encoding="utf-8"), child.name
            )
        except (SubplanError, OSError, UnicodeDecodeError) as exc:
            found.append(f"{child}: {exc}")
            continue
        metas.append(meta)
        found.extend(f"{child}: {error}" for error in meta.validate())
    found.extend(f"{directory}: {error}" for error in subplans_mod.check_set(metas))
    return found


def _echo_validate_json(
    records: list[dict[str, object]],
    subplan_errors: list[str],
    stale_index: list[str],
    *,
    ok: bool,
) -> None:
    """Print ``validate --json``'s document on stdout."""
    document = {
        "ok": ok,
        "plans": records,
        "subplan_errors": subplan_errors,
        "stale_index": stale_index,
    }
    typer.echo(json.dumps(document, indent=2, ensure_ascii=False))


@app.command()
def validate(
    paths: list[Path] | None = typer.Argument(
        None,
        help="Plan files, a plans directory, or a repo root (default: the current "
        "directory).",
    ),
    subplans_: bool = typer.Option(
        False,
        "--subplans",
        help="Also check the frontmatter of each plan's nested subplans. Off by "
        "default, so a plan with free-form files under subplans/ keeps passing.",
    ),
    allow_empty: bool = typer.Option(
        False,
        "--allow-empty",
        help="Treat a zero-file match as a pass (warn only) instead of the "
        "default nonzero exit — for scripts that tolerate an empty plan set.",
    ),
    no_index: bool = typer.Option(
        False,
        "--no-index",
        help="Skip the stale-index comparison and check frontmatter alone — for "
        "a caller validating plans in a repo whose index it cannot regenerate.",
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Print each plan's parsed frontmatter and violations as JSON on "
        "stdout, for a caller that reads plans without importing planners. The "
        "exit code is unchanged.",
    ),
) -> None:
    """Validate plan frontmatter; exit non-zero on any violation or no match.

    A directory argument is resolved by :func:`_resolve_dir_plans` — a named plan
    dir, a repo root with a ``.planners/plans`` tree, or a plain container — so
    ``validate .`` from a checkout discovers its plans. Matching **zero** files is
    a failure by default (the vacuous-pass bug: a script asserting on the exit
    code would otherwise green-light a repo whose plans were never examined);
    ``--allow-empty`` opts back into the old warn-and-pass.

    With no argument the current directory is validated. A missing argument used
    to be a usage error, which in a chained command reads as the check having run.

    The repo's ``.planners/README.md`` must also match a fresh render of the
    frontmatter; ``--no-index`` skips that comparison and checks frontmatter
    alone, for a caller validating plans in a repo whose index it cannot
    regenerate.

    ``--json`` replaces the human-readable report with one JSON document: each
    plan's ``path``, its parsed ``plan`` record (``null`` when the frontmatter
    does not parse), and its ``errors``, plus ``subplan_errors``, ``stale_index``,
    and an overall ``ok`` that agrees with the exit code. A plan that parses but
    breaks a rule still carries its record, so a reader can index plans it would
    not accept.
    """
    files: list[Path] = []
    for p in paths or [Path(".")]:
        if p.is_dir():
            found = _resolve_dir_plans(p)
            if not found:
                # Name the empty directory so a mistaken target (e.g. `.planners`
                # instead of `.planners/plans`) is visible, not a silent skip.
                _err(f"no plans found under {p}")
            files.extend(found)
        else:
            # An explicitly named file is always validated (and flagged if it
            # isn't a conformant plan).
            files.append(p)

    if not files:
        if json_:
            _echo_validate_json([], [], [], ok=allow_empty)
        if allow_empty:
            if not json_:
                typer.echo("ok: 0 file(s) — no plans to validate (--allow-empty)")
            return
        _err(
            "no plan files matched; nothing was validated. Point at a repo root, a "
            "plans directory, or plan files — or pass --allow-empty to permit an "
            "empty match."
        )
        raise typer.Exit(1)

    # In JSON mode the violations go into the document instead of stderr.
    report = (lambda _message: None) if json_ else _err
    failures = 0
    records: list[dict[str, object]] = []
    for path in files:
        try:
            meta = PlanMetadata.from_file(path)
        except (PlanError, OSError, UnicodeDecodeError) as exc:
            report(f"{path}: {exc}")
            failures += 1
            records.append({"path": str(path), "plan": None, "errors": [str(exc)]})
            continue
        errors = meta.validate()
        for error in errors:
            report(f"{path}: {error}")
        failures += len(errors)
        records.append({"path": str(path), "plan": meta.to_record(), "errors": errors})

    subplan_errors: list[str] = []
    if subplans_:
        for path in files:
            for error in _subplan_violations(path):
                report(error)
                subplan_errors.append(error)
                failures += 1

    # The index is generated from exactly the frontmatter just validated, so a
    # disagreement between them is a violation of the same contract — and this is
    # the only gate that sees it. `finalize` self-checks its own batch, and the
    # lifecycle commands refresh the index in the commit that changes a plan; what
    # is left uncovered is a hand-edited plan and a merge, which is most of the
    # ways an index actually goes stale.
    # An *absent* index is deliberately not a violation here, though it is one for
    # `finalize` (which just wrote it, so absence means the write failed).
    # ``validate`` checks that two artifacts agree; whether a repo has an index at
    # all is `install`'s and `add`'s business, and failing on its absence would
    # break a checkout that simply has not generated one yet.
    # Roots are deduplicated *before* the staleness test, not after: every file in
    # a batch resolves to the same root, and each `_index_is_stale` call re-parses
    # every plan in the repo. Filtering first made a single `validate .` quadratic
    # in the plan count and repeated `_collect_metas`'s skip-warnings once per
    # file, so one malformed plan read as many.
    # ``--no-index`` keeps the frontmatter gate and drops the index comparison:
    # a caller validating plans in a repo it does not maintain cannot be failed on
    # that repo's index hygiene, and has no way to regenerate it.
    stale: list[Path] = []
    if not no_index:
        roots = {root for root in map(_repo_root_of, files) if root is not None}
        stale = sorted(
            root
            for root in roots
            if (root / INDEX_PATH).is_file() and _index_is_stale(root)
        )
    for root in stale:
        report(
            f"{root / INDEX_PATH}: stale — it does not match a fresh render of "
            "the plan frontmatter; run `planners index .` to regenerate it."
        )

    if json_:
        stale_paths = [str(root / INDEX_PATH) for root in stale]
        ok = not (failures or stale)
        _echo_validate_json(records, subplan_errors, stale_paths, ok=ok)
        if not ok:
            raise typer.Exit(1)
        return

    if failures or stale:
        # One summary covering both kinds of failure. A stale-index-only run is a
        # failure like any other and says so; leaving it summary-less made the
        # exit code the only signal.
        summary = []
        if failures:
            summary.append(f"{failures} violation(s) across {len(files)} file(s)")
        if stale:
            summary.append(f"{len(stale)} stale index file(s)")
        _err("; ".join(summary))
        raise typer.Exit(1)
    typer.echo(f"ok: {len(files)} file(s) valid")


if __name__ == "__main__":
    sys.exit(app())  # pragma: no cover

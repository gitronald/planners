"""CLI tests for ``list``."""

import inspect
import json
import re
from pathlib import Path

import pytest
from typer.models import CommandInfo
from typer.testing import CliRunner

from planners import cli
from planners.cli import app
from planners.index import sort_plans
from planners.metadata import PlanMetadata, Status
from planners.review import DEFAULT_STATUSES
from tests.helpers import commit_all, git_out, init_git

runner = CliRunner()

LONG_TITLE = "Carry a long title through " + "word " * 40 + "to its end"


def _plan(
    root: Path,
    prefix: str,
    status: str,
    *,
    branch: str = "",
    concluded: str = "",
    title: str | None = None,
) -> Path:
    """Write one plan; ``prefix`` is its number, with a letter for a sibling."""
    sub = prefix[3:]
    slug = f"{status}-{prefix}"
    path = root / ".planners" / "plans" / f"{prefix}-{slug}" / "plan.md"
    path.parent.mkdir(parents=True)
    path.write_text(
        f"---\nid: {int(prefix[:3])}\nslug: {slug}\n"
        + (f"sub: {sub}\n" if sub else "")
        + f"status: {status}\nbranch: {branch}\n"
        f"created: 2026-06-07T12:00:00-07:00\nconcluded: {concluded}\npr:\n---\n\n"
        f"# {title or f'Title of {prefix}'}\n\n## Plan\n\nBody.\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The working directory: a repository with a plan of every status."""
    root = tmp_path / "repo"
    root.mkdir()
    init_git(root)
    closed = "2026-07-01T12:00:00-07:00"
    _plan(root, "000", "done", branch="feature/old", concluded=closed)
    _plan(root, "001", "retired", concluded=closed)
    _plan(root, "002", "inactive")
    _plan(root, "003", "draft", title=LONG_TITLE)
    _plan(root, "004", "blocked", branch="feature/a-much-longer-branch-name")
    _plan(root, "005", "active", branch="feature/x")
    _plan(root, "005a", "implemented", branch="feature/y")
    commit_all(root, "initial commit")
    monkeypatch.chdir(root)
    return root


def _metas(root: Path) -> list[PlanMetadata]:
    paths = (root / ".planners" / "plans").glob("*/plan.md")
    return [PlanMetadata.from_file(path) for path in paths]


def _listed(*args: str) -> list[str]:
    """The plan column of a table run, without its header."""
    result = runner.invoke(app, ["list", *args])
    assert result.exit_code == 0, result.output
    header, *rows = result.stdout.splitlines()
    assert header.split() == ["plan", "status", "branch", "title"]
    return [row.split()[0] for row in rows]


def test_lists_open_plans_by_default(repo: Path) -> None:
    listed = _listed()
    assert listed == ["005", "005a", "004", "003"]
    expected = {m.prefix for m in _metas(repo) if m.status in DEFAULT_STATUSES}
    assert set(listed) == expected


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["-s", "draft"], ["003"]),
        (["--status", "done"], ["000"]),
        (["-s", "draft", "-s", "blocked"], ["004", "003"]),
        (["-s", "draft", "-s", "draft"], ["003"]),
        (["-s", "all"], ["005", "005a", "004", "003", "000", "002", "001"]),
    ],
)
def test_status_selects_plans(repo: Path, args: list[str], expected: list[str]) -> None:
    assert _listed(*args) == expected


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["-s", "open"], "invalid --status"),
        (["-s", "all", "-s", "draft"], "cannot be combined"),
    ],
)
def test_rejects_a_bad_status(repo: Path, args: list[str], message: str) -> None:
    result = runner.invoke(app, ["list", *args])
    assert result.exit_code == 1
    assert message in result.stderr
    assert result.stdout == ""


def test_rows_are_in_the_index_order(repo: Path) -> None:
    # Two more drafts, so the order within a status is compared too.
    _plan(repo, "006", "draft")
    _plan(repo, "007", "draft")
    assert _listed("-s", "all") == [m.prefix for m in sort_plans(_metas(repo))]


def test_columns_line_up_and_titles_are_whole(repo: Path) -> None:
    result = runner.invoke(app, ["list"])
    assert result.exit_code == 0, result.output
    header, *rows = result.stdout.splitlines()
    assert len(rows) == 4
    titles = {m.prefix: m.title for m in _metas(repo)}
    starts = [header.index(name) for name in ("plan", "status", "branch", "title")]
    for row in rows:
        cells = [
            row[start:end].rstrip()
            for start, end in zip(starts, [*starts[1:], None], strict=True)
        ]
        assert cells[3] == titles[cells[0]]
        assert cells[1] in {status.value for status in Status}
        # Two spaces separate the widest cell of a column from the next column.
        assert all(row[start - 2 : start] == "  " for start in starts[1:])
    assert any(row.endswith(LONG_TITLE) for row in rows)


def test_a_plan_with_no_branch_shows_a_dash(repo: Path) -> None:
    # A closed plan writes null for a field that never applied.
    path = _plan(repo, "008", "retired", branch="null", concluded="2026-07-02")
    assert PlanMetadata.from_file(path).branch is None
    for args, prefix in ((["-s", "draft"], "003"), (["-s", "retired"], "008")):
        result = runner.invoke(app, ["list", *args])
        row = next(r for r in result.stdout.splitlines() if r.startswith(prefix))
        assert row.split()[2] == "-"


def test_a_plan_with_no_title_shows_its_slug(repo: Path) -> None:
    path = _plan(repo, "009", "draft")
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("# Title of 009\n", ""), encoding="utf-8")
    result = runner.invoke(app, ["list"])
    assert result.exit_code == 0, result.output
    row = next(r for r in result.stdout.splitlines() if r.startswith("009"))
    assert row.endswith("draft-009")


def test_takes_a_repository_path_from_outside_one(
    repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    # The temp dir is a repository of its own; stop git from finding it here.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.chdir(outside)

    refused = runner.invoke(app, ["list"])
    assert refused.exit_code == 1
    assert "needs a git repository" in refused.stderr

    assert _listed(str(repo)) == ["005", "005a", "004", "003"]


def test_no_plans_directory_is_an_error_naming_where_it_looked(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    below = repo / "src"
    below.mkdir()
    monkeypatch.chdir(below)
    for args in (["list"], ["list", "--json"]):
        result = runner.invoke(app, args)
        assert result.exit_code == 1
        assert str(below / ".planners" / "plans") in result.stderr
        assert result.stdout == ""


def test_no_match_says_so_and_succeeds(tmp_path: Path) -> None:
    _plan(tmp_path, "000", "done", concluded="2026-07-01T12:00:00-07:00")
    result = runner.invoke(app, ["list", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "-s all" in result.stdout
    assert "active, implemented, draft, or blocked" in result.stdout

    result = runner.invoke(app, ["list", str(tmp_path), "-s", "draft"])
    assert result.exit_code == 0, result.output
    assert "no draft plans" in result.stdout

    result = runner.invoke(app, ["list", str(tmp_path), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == []


def test_an_empty_plans_directory_does_not_point_to_all(tmp_path: Path) -> None:
    (tmp_path / ".planners" / "plans").mkdir(parents=True)
    result = runner.invoke(app, ["list", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "no plans" in result.stdout
    assert "-s all" not in result.stdout


def test_an_unreadable_plan_is_skipped_with_a_warning(repo: Path) -> None:
    path = _plan(repo, "010", "draft")
    path.write_text("no frontmatter\n", encoding="utf-8")
    result = runner.invoke(app, ["list", "--json"])
    assert result.exit_code == 0, result.output
    assert "warning: skipping" in result.stderr
    assert "010-draft-010" in result.stderr
    assert [record["id"] for record in json.loads(result.stdout)] == [5, 5, 4, 3]


def test_json_prints_the_records_in_the_table_order(repo: Path) -> None:
    result = runner.invoke(app, ["list", "-s", "all", "--json"])
    assert result.exit_code == 0, result.output
    expected = [meta.to_record() for meta in sort_plans(_metas(repo))]
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("args", [[], ["-s", "all"], ["--json"]])
def test_changes_nothing(repo: Path, args: list[str]) -> None:
    head = git_out(repo, "rev-parse", "HEAD")
    assert runner.invoke(app, ["list", *args]).exit_code == 0
    # No index exists in this repo, so a refresh would show as an untracked file.
    assert git_out(repo, "status", "--porcelain", "--untracked-files=all") == ""
    assert git_out(repo, "rev-parse", "HEAD") == head


def test_only_unreadable_plans_is_not_reported_as_no_plans(tmp_path: Path) -> None:
    path = _plan(tmp_path, "000", "draft")
    path.write_text("no frontmatter\n", encoding="utf-8")
    result = runner.invoke(app, ["list", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "warning: skipping" in result.stderr
    assert result.stdout.startswith("no readable plans in ")


def test_json_does_not_depend_on_the_output_encoding(repo: Path) -> None:
    title = "Map a \u2192 b"
    _plan(repo, "011", "draft", title=title)
    result = runner.invoke(app, ["list", "--json"])
    assert result.exit_code == 0, result.output
    assert result.stdout.isascii()
    assert title in {record["title"] for record in json.loads(result.stdout)}


@pytest.mark.parametrize("command", ["list", "review"])
def test_status_help_names_every_status_and_the_defaults(command: str) -> None:
    info = next(c for c in app.registered_commands if _name(c) == command)
    assert info.callback is not None
    option = inspect.signature(info.callback).parameters["status"].default
    accepted, default = option.help.split(" Default: ")
    assert set(re.findall(r"\w+", accepted.partition(": ")[2])) - {"or"} == {
        "all",
        *(status.value for status in Status),
    }
    assert re.findall(r"\w+", default.replace("and ", "")) == [
        status.value for status in DEFAULT_STATUSES
    ]
    assert option.help == cli._status_help(command)


def _name(info: CommandInfo) -> str:
    """A registered command's name, which Typer leaves unset when it is implicit."""
    return info.name or getattr(info.callback, "__name__", "")

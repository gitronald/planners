"""CLI tests for ``subplans --start`` and ``subplans --finish``."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from planners import cli as cli_mod
from planners.cli import app
from planners.subplans import TABLE_END, TABLE_START
from tests.helpers import commit_all, git, git_out, init_git, write_script

runner = CliRunner()

_NOW = "2026-07-01T09:00:00-07:00"
_BRANCH = "feature/012-big-effort"
_PLAN_DIR = ".planners/plans/012-big-effort"
_NOTES = {"d": "question 2"}


def _repo(
    root: Path,
    subplans: dict[str, str],
    *,
    status: str = "active",
    handoff: str = "",
    index: bool = False,
) -> Path:
    """A repo with umbrella 012, on its feature branch, and its subplans committed.

    ``subplans`` maps ``<letter>-<step>`` to a status, with any further
    frontmatter lines after a space: ``"draft needs: [a]"``.
    """
    init_git(root)
    plan_dir = root / _PLAN_DIR
    (plan_dir / "subplans").mkdir(parents=True)
    rows = ""
    for name, value in subplans.items():
        state, _, extra = value.partition(" ")
        rows += (
            f"| [{name[0]}](subplans/{name}.md) | Step | {state} | "
            f"{_NOTES.get(name[0], '')} |\n"
        )
        (plan_dir / "subplans" / f"{name}.md").write_text(
            f"---\nstatus: {state}\nbranch:\n{extra + chr(10) if extra else ''}---\n\n"
            "# Step\n\n## Plan\n\n## Log\n",
            encoding="utf-8",
        )
    (plan_dir / "plan.md").write_text(
        f"---\nid: 12\nslug: big-effort\nstatus: {status}\nbranch: {_BRANCH}\n"
        "created: 2026-06-07T12:00:00-07:00\nconcluded:\npr:\n---\n\n"
        "# Big effort\n\n## Plan\n\n### Subplans\n\n"
        f"{TABLE_START}\n| Subplan | Scope | Status | Note |\n|---|---|---|---|\n"
        f"{rows}{TABLE_END}\n\n## Log\n"
        + (f"\n## Handoff\n\n{handoff}\n" if handoff else ""),
        encoding="utf-8",
    )
    (root / "work.txt").write_text("before\n", encoding="utf-8")
    if index:
        (root / ".planners" / "README.md").write_text("stale\n", encoding="utf-8")
    commit_all(root, "initial commit")
    git(root, "checkout", "-qb", _BRANCH)
    return plan_dir


def _subject(root: Path) -> str:
    return git_out(root, "log", "-1", "--format=%s").strip()


def _changed(root: Path) -> list[str]:
    return git_out(root, "show", "--name-only", "--format=", "HEAD").split()


def _snapshot(plan_dir: Path) -> dict[str, str]:
    return {
        path.name: path.read_text(encoding="utf-8") for path in plan_dir.rglob("*.md")
    }


def _reject_commits(root: Path) -> Path:
    hook = root / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    write_script(hook, "exit 1\n")
    return hook


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_mod, "_now", lambda: _NOW)


# --- --start


@pytest.mark.parametrize("status", ["draft", "inactive"])
def test_start_marks_active_and_commits_only_the_plan_files(
    status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(
        tmp_path,
        {"a-look": "done", "b-build": f"{status} needs: [a]", "c-doc": "draft"},
    )
    (tmp_path / "work.txt").write_text("changed\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["subplans", "12", "--start", "b"])
    assert result.exit_code == 0, result.output
    assert "set b-build.md to active" in result.output
    assert "status: active" in (plan_dir / "subplans" / "b-build.md").read_text()
    assert "| [b](subplans/b-build.md) | Step | active |  |" in (
        plan_dir / "plan.md"
    ).read_text(encoding="utf-8")
    assert _subject(tmp_path) == "plan [activate]: 012b - build"
    assert _changed(tmp_path) == [
        f"{_PLAN_DIR}/plan.md",
        f"{_PLAN_DIR}/subplans/b-build.md",
    ]
    assert git_out(tmp_path, "status", "--porcelain") == " M work.txt\n"
    # The table and the frontmatter agree, so the plain listing passes.
    assert runner.invoke(app, ["subplans", "012"]).exit_code == 0


def test_start_refuses_while_a_needed_subplan_is_not_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(
        tmp_path,
        {
            "a-look": "done",
            "b-build": "active",
            "c-moved": "retired",
            "e-doc": "draft needs: [a, b, c, x]",
        },
    )
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", "--start", "e"])
    assert result.exit_code == 1
    assert (
        "subplan 012e is not started: it needs b (active), c (retired), "
        "x (no readable subplan), which must be done first." in result.output
    )
    assert "take a retired one out of the needs: line of e-doc.md" in result.output
    assert _snapshot(plan_dir) == before
    assert _subject(tmp_path) == "initial commit"


def test_start_refuses_a_blocked_subplan_and_prints_its_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "blocked", "d-name": "blocked"})
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)

    noted = runner.invoke(app, ["subplans", "012", "--start", "d"])
    assert noted.exit_code == 1
    assert "subplan 012d is blocked: question 2" in noted.output
    assert "`planners subplans 012 --set d=draft`" in noted.output

    bare = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert bare.exit_code == 1
    assert "the table's Note column does not say on what" in bare.output
    assert _snapshot(plan_dir) == before


@pytest.mark.parametrize("status", ["done", "implemented", "retired"])
def test_start_refuses_a_subplan_past_its_start(
    status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, {"b-build": status})
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert result.exit_code == 1
    assert f"subplan 012b is {status}; only a draft or inactive" in result.output


@pytest.mark.parametrize("status", ["draft", "implemented", "blocked"])
def test_start_refuses_under_an_umbrella_that_is_not_active(
    status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "draft"}, status=status)
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert result.exit_code == 1
    assert f"plan 012 is {status}; a subplan starts under an active" in result.output
    assert _snapshot(plan_dir) == before


@pytest.mark.parametrize(
    ("checkout", "where"),
    [(["main"], "on 'main'"), (["--detach"], "detached")],
)
def test_start_refuses_off_the_branch_of_the_work(
    checkout: list[str], where: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The main checkout's copy of an umbrella reads as active too, so a session
    # that starts a subplan there would commit the change to the mainline.
    plan_dir = _repo(tmp_path, {"b-build": "draft"})
    git(tmp_path, "checkout", "-q", *checkout)
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert result.exit_code == 1
    assert f"its work is on '{_BRANCH}', but HEAD is {where}" in result.output
    assert _snapshot(plan_dir) == before


def test_start_again_finishes_a_failed_commit_and_then_does_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, {"b-build": "draft"})
    monkeypatch.chdir(tmp_path)
    hook = _reject_commits(tmp_path)
    assert runner.invoke(app, ["subplans", "012", "--start", "b"]).exit_code == 1
    assert _subject(tmp_path) == "initial commit"

    hook.unlink()
    retried = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert retried.exit_code == 0, retried.output
    assert "committing the earlier change" in retried.output
    assert _subject(tmp_path) == "plan [activate]: 012b - build"
    assert git_out(tmp_path, "status", "--porcelain") == ""

    again = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert again.exit_code == 0, again.output
    assert "subplan 012b is already active; nothing to do." in again.output


def test_start_commits_a_status_that_set_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The way past the refusals, when the user says to: the change is made with
    # --set, and --start writes the commit.
    _repo(tmp_path, {"b-build": "draft", "d-name": "blocked needs: [b]"})
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["subplans", "012", "--set", "d=active"]).exit_code == 0
    result = runner.invoke(app, ["subplans", "012", "--start", "d"])
    assert result.exit_code == 0, result.output
    assert _subject(tmp_path) == "plan [activate]: 012d - name"
    assert git_out(tmp_path, "status", "--porcelain") == ""


def test_start_carries_a_stale_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, {"b-build": "draft"}, index=True)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert result.exit_code == 0, result.output
    assert "refreshed the stale index .planners/README.md" in result.output
    assert ".planners/README.md" in _changed(tmp_path)


# --- --finish


@pytest.mark.parametrize("status", ["active", "implemented"])
def test_finish_logs_marks_done_and_leaves_the_files_uncommitted(
    status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": status})
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        ["subplans", "012", "--finish", "b"],
        input="Built it.\n- Not verified: Windows.\n",
    )
    assert result.exit_code == 0, result.output
    text = (plan_dir / "subplans" / "b-build.md").read_text(encoding="utf-8")
    assert "status: done" in text
    assert text.endswith(
        f"## Log\n\n- **{_NOW}** — Built it.\n  - Not verified: Windows.\n"
    )
    assert "| Step | done |" in (plan_dir / "plan.md").read_text(encoding="utf-8")
    assert _subject(tmp_path) == "initial commit"
    line = f"git add {_PLAN_DIR}/subplans/b-build.md {_PLAN_DIR}/plan.md"
    assert line in result.output
    # The line it prints is the whole change.
    git(tmp_path, *line.split()[1:])
    git(tmp_path, "commit", "-qm", "the work")
    assert git_out(tmp_path, "status", "--porcelain") == ""


def test_finish_commit_writes_the_log_subject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, {"b-build": "active"}, index=True)
    (tmp_path / "work.txt").write_text("changed\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app, ["subplans", "012", "--finish", "b", "--commit"], input="Built it.\n"
    )
    assert result.exit_code == 0, result.output
    assert "git add" not in result.output
    assert _subject(tmp_path) == "plan [log]: 012b - build"
    assert _changed(tmp_path) == [
        ".planners/README.md",
        f"{_PLAN_DIR}/plan.md",
        f"{_PLAN_DIR}/subplans/b-build.md",
    ]
    assert git_out(tmp_path, "status", "--porcelain") == " M work.txt\n"


def test_finish_commit_again_after_a_failed_commit_writes_no_second_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "active"})
    monkeypatch.chdir(tmp_path)
    hook = _reject_commits(tmp_path)
    args = ["subplans", "012", "--finish", "b", "--commit"]
    note = "Built it.\n- Gaps: one\n\n- Not verified: Windows\n"
    assert runner.invoke(app, args, input=note).exit_code == 1
    hook.unlink()

    # The re-run is later, so its stamp differs and only the note is compared.
    monkeypatch.setattr(cli_mod, "_now", lambda: "2026-07-01T09:05:00-07:00")
    retried = runner.invoke(app, args, input=note)
    assert retried.exit_code == 0, retried.output
    assert "its Log already ends with this entry" in retried.output
    text = (plan_dir / "subplans" / "b-build.md").read_text(encoding="utf-8")
    assert text.count("Built it.") == 1
    assert _subject(tmp_path) == "plan [log]: 012b - build"
    assert git_out(tmp_path, "status", "--porcelain") == ""

    # Once HEAD has it as done, there is nothing left to finish.
    closed = runner.invoke(app, args, input=note)
    assert closed.exit_code == 1
    assert "subplan 012b is done; only an active or implemented" in closed.output


@pytest.mark.parametrize("commit", [[], ["--commit"]], ids=["", "commit"])
@pytest.mark.parametrize("earlier", ["Half way.", "Built it. Mostly."])
def test_finish_writes_the_note_after_another_entry_and_set(
    earlier: str, commit: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An uncommitted entry that is not this note does not stand in for it.
    plan_dir = _repo(tmp_path, {"b-build": "active"})
    monkeypatch.chdir(tmp_path)
    for args in (
        ["log", "012b", earlier, "--no-commit"],
        ["subplans", "012", "--set", "b=done"],
    ):
        assert runner.invoke(app, args).exit_code == 0
    args = ["subplans", "012", "--finish", "b", *commit]
    result = runner.invoke(app, args, input="Built it.\n")
    assert result.exit_code == 0, result.output
    assert "logged to" in result.output
    text = (plan_dir / "subplans" / "b-build.md").read_text(encoding="utf-8")
    assert text.endswith(f"- **{_NOW}** — {earlier}\n- **{_NOW}** — Built it.\n")


def test_finish_writes_the_note_of_a_new_subplan_that_set_marked_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HEAD has no such file, which is not a sign that its Log gained an entry.
    plan_dir = _repo(tmp_path, {"b-build": "done"})
    monkeypatch.chdir(tmp_path)
    for args in (
        ["add", "doc", "--parent", "12", "--nested", "--no-commit"],
        ["subplans", "012", "--set", "c=done"],
    ):
        assert runner.invoke(app, args).exit_code == 0
    args = ["subplans", "012", "--finish", "c", "--commit"]
    result = runner.invoke(app, args, input="Written.\n")
    assert result.exit_code == 0, result.output
    text = (plan_dir / "subplans" / "c-doc.md").read_text(encoding="utf-8")
    assert text.endswith(f"## Log\n\n- **{_NOW}** — Written.\n")
    assert git_out(tmp_path, "status", "--porcelain") == ""


def test_finish_again_before_the_commit_adds_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "active"})
    monkeypatch.chdir(tmp_path)
    args = ["subplans", "012", "--finish", "b"]
    assert runner.invoke(app, args, input="Built it.\n").exit_code == 0
    before = _snapshot(plan_dir)
    again = runner.invoke(app, args, input="Built it.\n")
    assert again.exit_code == 0, again.output
    assert "its Log already ends with this entry" in again.output
    assert "commit them with the work: git add" in again.output
    assert _snapshot(plan_dir) == before


@pytest.mark.parametrize("status", ["draft", "blocked", "done", "inactive", "retired"])
def test_finish_refuses_a_subplan_that_is_not_under_way(
    status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": status})
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", "--finish", "b"], input="Built.\n")
    assert result.exit_code == 1
    assert f"subplan 012b is {status}; only an active or implemented" in result.output
    assert _snapshot(plan_dir) == before


def test_finish_refuses_an_empty_note_and_a_local_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "active"})
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)
    args = ["subplans", "012", "--finish", "b"]

    empty = runner.invoke(app, args, input="\n")
    assert empty.exit_code == 1
    assert "the note is empty" in empty.output

    note = "Ran /tmp/probe.py.\n"
    local = runner.invoke(app, args, input=note)
    assert local.exit_code == 1
    assert "names a local path (/tmp/probe.py)" in local.output
    assert _snapshot(plan_dir) == before

    allowed = runner.invoke(app, [*args, "--allow-local-paths"], input=note)
    assert allowed.exit_code == 0, allowed.output


def test_finish_writes_nothing_when_the_table_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "active"})
    plan = plan_dir / "plan.md"
    plan.write_text(plan.read_text().replace("| Status |", "| State |"))
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", "--finish", "b"], input="Built.\n")
    assert result.exit_code == 1
    assert "no Status column" in result.output
    assert _snapshot(plan_dir) == before


@pytest.mark.parametrize("commit", [[], ["--commit"]], ids=["", "commit"])
@pytest.mark.parametrize(
    ("handoff", "reminded"),
    [
        ("- **Next:** `012b`, because `012c` rests on it.", True),
        ("- **Next:** `012c`, now that `012b` is under way.", False),
        ("- State: in the subplan table.", False),
        ("", False),
    ],
)
def test_finish_reminds_when_the_handoff_names_the_subplan_as_next(
    handoff: str,
    reminded: bool,
    commit: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _repo(tmp_path, {"b-build": "active", "c-doc": "draft"}, handoff=handoff)
    monkeypatch.chdir(tmp_path)
    args = ["subplans", "012", "--finish", "b", *commit]
    result = runner.invoke(app, args, input="Built.\n")
    assert result.exit_code == 0, result.output
    said = "the Handoff of plan 012 still names 012b as the next subplan"
    assert (said in result.output) is reminded


# --- both


@pytest.mark.parametrize(
    "args", [["--start", "b"], ["--finish", "c", "--commit"]], ids=["start", "finish"]
)
def test_a_rejected_commit_says_to_run_the_command_again(
    args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Neither has a --no-commit to suggest.
    _repo(tmp_path, {"b-build": "draft", "c-doc": "active"})
    _reject_commits(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", *args], input="Done.\n")
    assert result.exit_code == 1
    assert "then run the same command again" in result.output
    assert "--no-commit" not in result.output


@pytest.mark.parametrize("option", ["--start", "--finish"])
def test_start_and_finish_refuse_a_letter_they_cannot_read(
    option: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "draft"})
    (plan_dir / "subplans" / "c-notes.md").write_text("# Notes\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for letter, message in (
        ("012b", f"{option} takes a subplan's letter, got '012b'"),
        ("z", f"no subplan 'z' under {_PLAN_DIR}/subplans"),
        ("c", "missing YAML frontmatter"),
    ):
        result = runner.invoke(app, ["subplans", "012", option, letter], input="x\n")
        assert result.exit_code == 1
        assert message in result.output


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--start", "b", "--finish", "b"], "--start and --finish cannot be"),
        (["--start", "b", "--set", "b=done"], "--start and --set cannot be"),
        (["--finish", "b", "--write"], "--finish and --write cannot be"),
        (["--start", "b", "--require-closed"], "--start and --require-closed cannot"),
        (["--open", "--set", "b=done"], "--open and --set cannot be"),
        (["--commit"], "--commit applies to --finish only"),
        (["--start", "b", "--commit"], "--commit applies to --finish only"),
        (["--allow-local-paths"], "--allow-local-paths applies to --finish only"),
    ],
)
def test_subplans_refuses_options_that_do_not_go_together(
    args: list[str], message: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "draft"})
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", *args], input="x\n")
    assert result.exit_code == 1
    assert message in result.output
    assert _snapshot(plan_dir) == before


# --- what a commit of the umbrella carries


@pytest.mark.parametrize(
    "args", [["--start", "b"], ["--finish", "c", "--commit"]], ids=["start", "finish"]
)
@pytest.mark.parametrize(
    "earlier",
    [["--finish", "a"], ["--set", "a=blocked"]],
    ids=["after-finish", "after-set"],
)
def test_a_commit_refuses_to_leave_out_another_subplans_status(
    earlier: list[str], args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The umbrella's table already has a's new status, so a commit of the umbrella
    # without a's file would have the two disagree in a clean checkout.
    plan_dir = _repo(
        tmp_path, {"a-look": "active", "b-build": "draft", "c-doc": "active"}
    )
    monkeypatch.chdir(tmp_path)
    first = runner.invoke(app, ["subplans", "012", *earlier], input="Looked.\n")
    assert first.exit_code == 0, first.output
    before = _snapshot(plan_dir)

    refused = runner.invoke(app, ["subplans", "012", *args], input="Written.\n")
    assert refused.exit_code == 1
    assert "a-look.md has a status that is not committed" in refused.output
    line = f"git add {_PLAN_DIR}/subplans/a-look.md {_PLAN_DIR}/plan.md"
    assert f"commit it first, with the work it belongs to: {line}" in refused.output
    assert _snapshot(plan_dir) == before
    assert _subject(tmp_path) == "initial commit"

    git(tmp_path, *line.split()[1:])
    git(tmp_path, "commit", "-qm", "the work")
    result = runner.invoke(app, ["subplans", "012", *args], input="Written.\n")
    assert result.exit_code == 0, result.output
    assert git_out(tmp_path, "status", "--porcelain") == ""
    assert runner.invoke(app, ["subplans", "012"]).exit_code == 0


def test_a_commit_names_a_new_subplan_that_is_not_committed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, {"b-build": "draft"})
    monkeypatch.chdir(tmp_path)
    args = ["add", "doc", "--parent", "12", "--nested", "--no-commit"]
    assert runner.invoke(app, args).exit_code == 0
    result = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert result.exit_code == 1
    assert "c-doc.md has a status that is not committed" in result.output


def test_a_commit_ignores_a_sibling_edit_that_leaves_its_status_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Another agent's note in its own subplan does not touch the table.
    _repo(tmp_path, {"a-look": "active", "b-build": "draft"})
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["log", "012a", "Half.", "--no-commit"]).exit_code == 0
    result = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert result.exit_code == 0, result.output
    assert git_out(tmp_path, "status", "--porcelain") == (
        f" M {_PLAN_DIR}/subplans/a-look.md\n"
    )


def test_two_subplans_can_finish_before_one_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, {"a-look": "active", "b-build": "active"})
    monkeypatch.chdir(tmp_path)
    for letter in ("a", "b"):
        args = ["subplans", "012", "--finish", letter]
        result = runner.invoke(app, args, input="Done.\n")
        assert result.exit_code == 0, result.output


# --- the branch of the work


@pytest.mark.parametrize("commit", [[], ["--commit"]], ids=["", "commit"])
def test_finish_refuses_off_the_branch_of_the_work(
    commit: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # After a branch merges partway, the mainline's copy has the subplan active
    # too. Written there, the entry would be stranded away from the work.
    plan_dir = _repo(tmp_path, {"b-build": "active"})
    git(tmp_path, "checkout", "-q", "main")
    before = _snapshot(plan_dir)
    monkeypatch.chdir(tmp_path)
    args = ["subplans", "012", "--finish", "b", *commit]
    result = runner.invoke(app, args, input="Built it.\n")
    assert result.exit_code == 1
    assert f"its work is on '{_BRANCH}', but HEAD is on 'main'" in result.output
    assert _snapshot(plan_dir) == before
    assert _subject(tmp_path) == "initial commit"


@pytest.mark.parametrize("option", ["--start", "--finish"])
def test_the_branch_is_named_ahead_of_a_status_read_off_it(
    option: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The mainline's copy is behind, so its status is not the reason to give.
    _repo(tmp_path, {"b-build": "blocked"})
    git(tmp_path, "checkout", "-q", "main")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["subplans", "012", option, "b"], input="x\n")
    assert result.exit_code == 1
    assert "but HEAD is on 'main'" in result.output
    assert "blocked" not in result.output


def test_start_checks_the_branch_for_a_status_that_set_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, {"b-build": "draft"})
    git(tmp_path, "checkout", "-q", "main")
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["subplans", "012", "--set", "b=active"]).exit_code == 0
    result = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert result.exit_code == 1
    assert "but HEAD is on 'main'" in result.output
    assert _subject(tmp_path) == "initial commit"


@pytest.mark.parametrize("branch", [_BRANCH, "feature/012b-build"])
def test_a_subplan_with_a_branch_of_its_own_runs_on_either(
    branch: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_dir = _repo(tmp_path, {"b-build": "draft"})
    sub = plan_dir / "subplans" / "b-build.md"
    sub.write_text(sub.read_text().replace("branch:", "branch: feature/012b-build"))
    commit_all(tmp_path, "record the branch")
    if branch != _BRANCH:
        git(tmp_path, "checkout", "-qb", branch)
    monkeypatch.chdir(tmp_path)
    started = runner.invoke(app, ["subplans", "012", "--start", "b"])
    assert started.exit_code == 0, started.output
    assert _subject(tmp_path) == "plan [activate]: 012b - build"
    args = ["subplans", "012", "--finish", "b", "--commit"]
    finished = runner.invoke(app, args, input="Built it.\n")
    assert finished.exit_code == 0, finished.output


@pytest.mark.parametrize(
    ("option", "status"), [("--start", "active"), ("--finish", "done")]
)
def test_a_rerun_regenerates_the_table_before_it_commits(
    option: str, status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The first run's files are in the tree, and the table was put back since, as by
    # a checkout of plan.md alone.
    before = {"--start": "draft", "--finish": "active"}[option]
    plan_dir = _repo(tmp_path, {"b-build": before})
    table = (plan_dir / "plan.md").read_text(encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    hook = _reject_commits(tmp_path)
    commit = ["--commit"] if option == "--finish" else []
    args = ["subplans", "012", option, "b", *commit]
    assert runner.invoke(app, args, input="Built it.\n").exit_code == 1
    hook.unlink()
    (plan_dir / "plan.md").write_text(table, encoding="utf-8")

    retried = runner.invoke(app, args, input="Built it.\n")
    assert retried.exit_code == 0, retried.output
    assert f"| Step | {status} |" in git_out(
        tmp_path, "show", f"HEAD:{_PLAN_DIR}/plan.md"
    )
    assert runner.invoke(app, ["subplans", "012"]).exit_code == 0


# --- the close


def test_the_close_skill_commits_what_it_finishes() -> None:
    body = runner.invoke(app, ["skill", "close"]).output
    finished = body[body.index("- **Finished**") : body.index("- **Moved**")]
    assert "--finish <letter> --commit`" in finished
    assert "--set <letter>=active`" in finished


@pytest.mark.parametrize("status", ["active", "blocked", "draft"])
def test_a_subplan_finished_at_the_close_leaves_nothing_uncommitted(
    status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The steps the close skill gives, for a subplan whose work is already in.
    _repo(tmp_path, {"b-build": status})
    monkeypatch.chdir(tmp_path)
    if status != "active":
        ready = runner.invoke(app, ["subplans", "012", "--set", "b=active"])
        assert ready.exit_code == 0, ready.output
    args = ["subplans", "012", "--finish", "b", "--commit"]
    finished = runner.invoke(app, args, input="Built it.\n")
    assert finished.exit_code == 0, finished.output
    closed = runner.invoke(app, ["conclude", "012", "--no-pr"])
    assert closed.exit_code == 0, closed.output
    assert git_out(tmp_path, "status", "--porcelain") == ""
    assert "status: done" in git_out(
        tmp_path, "show", f"HEAD:{_PLAN_DIR}/subplans/b-build.md"
    )

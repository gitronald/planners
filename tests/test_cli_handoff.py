"""CLI tests for ``handoff``."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from planners.cli import app
from tests.helpers import commit_all, git, git_out, init_git, write_script

runner = CliRunner()

_PLAN = (
    "---\nid: 5\nslug: parser\nstatus: active\nbranch: feature/parser\n"
    "created: 2026-06-07T12:00:00-07:00\nconcluded:\npr:\n---\n\n"
    "# Parser\n\n## Plan\n\nThe spec.\n\n## Log\n\n- entry\n\n"
    "## Handoff\n\nOld state.\n\n## Retrospective\n\nNone yet.\n"
)
_REL = ".planners/plans/005-parser/plan.md"


def _repo(root: Path, text: str = _PLAN, *, commit: bool = True) -> Path:
    init_git(root)
    plan = root / _REL
    (plan.parent / "subplans").mkdir(parents=True)
    plan.write_text(text, encoding="utf-8")
    (plan.parent / "subplans" / "b-lexer.md").write_text(
        "---\nstatus: draft\nbranch:\n---\n\n# Lexer\n", encoding="utf-8"
    )
    (root / "work.txt").write_text("before\n", encoding="utf-8")
    if commit:
        commit_all(root, "initial commit")
    else:
        git(root, "add", "work.txt")
        git(root, "commit", "-qm", "initial commit")
    return plan


def _subject(root: Path) -> str:
    return git_out(root, "log", "-1", "--format=%s").strip()


def test_handoff_commits_the_plan_file_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _repo(tmp_path)
    plan.write_text(
        _PLAN.replace("Old state.", "**Next:** `005b`.\n\n### Questions\n\n1. Which?")
    )
    (tmp_path / "work.txt").write_text("changed\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["handoff", "5"])
    assert result.exit_code == 0, result.output
    assert "committed the Handoff of plan 005" in result.output
    assert _subject(tmp_path) == "plan [handoff]: 005 - parser"
    assert git_out(tmp_path, "show", "--name-only", "--format=", "HEAD").split() == [
        _REL
    ]
    assert git_out(tmp_path, "status", "--porcelain") == " M work.txt\n"


def test_handoff_commits_a_plans_first_one_and_repairs_a_stale_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    without = _PLAN.replace("## Handoff\n\nOld state.\n\n", "")
    plan = _repo(tmp_path, without)
    index = tmp_path / ".planners" / "README.md"
    index.write_text("stale\n", encoding="utf-8")
    commit_all(tmp_path, "an index")
    plan.write_text(_PLAN, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["handoff", "005"])
    assert result.exit_code == 0, result.output
    assert "refreshed the stale index" in result.output
    assert _subject(tmp_path) == "plan [handoff]: 005 - parser"
    assert git_out(tmp_path, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("Old state.", "Old state.", "the Handoff of plan 005 has not changed"),
        ("- entry", "- entry\n- another", "changed outside its Handoff"),
        ("status: active", "status: blocked", "changed outside its Handoff"),
        ("None yet.", "It went well.", "changed outside its Handoff"),
        ("Old state.\n", "New.\n\n## Notes\n\nMore.\n", "changed outside its Handoff"),
        ("## Handoff\n\nOld state.\n\n", "", "its Handoff was removed"),
    ],
)
def test_handoff_refuses_any_other_change(
    old: str,
    new: str,
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _repo(tmp_path)
    changed = _PLAN.replace(old, new)
    if message.startswith("changed"):
        # Refused with a rewritten Handoff in the same file as well.
        changed = changed.replace("Old state.", "New state.")
    plan.write_text(changed, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["handoff", "005"])
    assert result.exit_code == 1
    assert message in result.output
    assert _subject(tmp_path) == "initial commit"
    assert plan.read_text(encoding="utf-8") == changed


def test_handoff_refuses_a_plan_that_is_not_committed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, commit=False)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["handoff", "005"])
    assert result.exit_code == 1
    assert f"{_REL} is not committed yet" in result.output


def test_handoff_again_commits_after_a_hook_rejected_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _repo(tmp_path)
    changed = _PLAN.replace("Old state.", "New state.")
    plan.write_text(changed, encoding="utf-8")
    hook = tmp_path / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    write_script(hook, "exit 1\n")
    monkeypatch.chdir(tmp_path)
    rejected = runner.invoke(app, ["handoff", "005"])
    assert rejected.exit_code == 1
    assert "then run the same command again" in rejected.output
    assert "--no-commit" not in rejected.output
    assert "committed the Handoff" not in rejected.output
    assert _subject(tmp_path) == "initial commit"
    assert plan.read_text(encoding="utf-8") == changed

    hook.unlink()
    retried = runner.invoke(app, ["handoff", "005"])
    assert retried.exit_code == 0, retried.output
    assert _subject(tmp_path) == "plan [handoff]: 005 - parser"
    assert git_out(tmp_path, "status", "--porcelain") == ""


def test_handoff_points_a_nested_subplan_at_its_umbrella(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["handoff", "005b"])
    assert result.exit_code == 1
    assert "run `planners handoff 005`" in result.output

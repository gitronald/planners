"""CLI tests for ``start``: scratch repos with a bare remote and a fake ``gh``.

Every step is exercised the way a real interruption reaches it: a run stops there,
whatever stopped it is dealt with, and a re-run picks up without repeating the work
before it.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from planners import links
from planners.cli import app
from tests.helpers import (
    bare_remote,
    commit_all,
    git,
    git_out,
    init_git,
    set_identity,
    write_script,
)

runner = CliRunner()

_BRANCH = "feature/005-my-thing"
_TREE = ".worktrees/005-my-thing"
_URL = "https://github.com/owner/repo/pull/7"
_PLAN = (
    "---\nid: 5\nslug: my-thing\nstatus: {status}\nbranch:\n"
    "created: 2026-06-07T12:00:00-07:00\nconcluded:{concluded}\npr:\n---\n\n"
    "# My thing\n\n## Plan\n\nBody.\n"
)
_REL_PLAN = Path(".planners/plans/005-my-thing/plan.md")


class Scene:
    """A repo on ``main`` holding draft plan 005, with ``origin`` of a given kind."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        kind: str | None = "github",
        status: str = "draft",
        ignore: bool = True,
    ) -> None:
        self.monkeypatch = monkeypatch
        self.root = tmp_path / "repo"
        self.remote = tmp_path / "remote.git"
        self.root.mkdir()
        init_git(self.root)
        self.plan = self.root / _REL_PLAN
        self.plan.parent.mkdir(parents=True)
        concluded = " 2026-06-09T12:00:00-07:00" if status == "done" else ""
        self.plan.write_text(
            _PLAN.format(status=status, concluded=concluded), encoding="utf-8"
        )
        if ignore:
            (self.root / ".gitignore").write_text(".worktrees/\n", encoding="utf-8")
        commit_all(self.root, "initial commit")
        if kind is not None:
            bare_remote(self.root, self.remote)
            git(self.root, "push", "-qu", "origin", "main")
            git(self.root, "config", "planners.remoteKind", kind)
        self.gh_calls = tmp_path / "gh-calls.txt"
        self.gh_prs = tmp_path / "gh-prs.json"
        self.gh_fail = tmp_path / "gh-fail"
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.gh_prs.write_text("[]\n", encoding="utf-8")
        write_script(
            self.bin / "gh",
            f'echo "$@" >> "{self.gh_calls}"\n'
            f'if [ -e "{self.gh_fail}" ]; then echo "gh says no" >&2; exit 1; fi\n'
            'case "$1 $2" in\n'
            f'  "pr list") cat "{self.gh_prs}" ;;\n'
            '  "repo view") echo https://ghe.example.com/owner/repo ;;\n'
            f'  "pr create") echo \'[{{"url": "{_URL}"}}]\' > "{self.gh_prs}"; '
            f'echo "{_URL}" ;;\n'
            "esac\n",
        )
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        self.worktree = self.root / _TREE

    def start(self, *args: str, cwd: Path | None = None) -> Result:
        self.monkeypatch.chdir(cwd or self.root)
        return runner.invoke(app, ["start", "005", *args])

    def gh_creates(self) -> int:
        if not self.gh_calls.exists():
            return 0
        calls = self.gh_calls.read_text(encoding="utf-8").splitlines()
        return sum(call.startswith("pr create") for call in calls)

    def to_worktree_stage(self) -> Result:
        """Run ``start``, doing the pushes it asks for, until it stops asking."""
        self.start()
        git(self.root, "push", "-q", "origin", "main")
        git(self.root, "push", "-qu", "origin", _BRANCH)
        return self.start()

    def first_commit(self) -> None:
        """Commit work on the plan's branch in the worktree, and push it."""
        (self.worktree / "work.txt").write_text("work\n", encoding="utf-8")
        git(self.worktree, "add", "work.txt")
        git(self.worktree, "commit", "-qm", "work")
        git(self.worktree, "push", "-q", "origin", _BRANCH)


@pytest.fixture
def scene(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Scene:
    return Scene(tmp_path, monkeypatch)


def test_start_runs_to_a_draft_pr_with_one_stop_for_both_pushes(
    scene: Scene,
) -> None:
    first = scene.start()
    assert first.exit_code == 1
    assert "done base: on main, clean, not behind origin/main" in first.output
    assert "ran activate: plan 005 is active" in first.output
    assert "done ignore:" in first.output
    # The base's push is owed, and the run goes on to every local step.
    assert "waiting push-base: main is 1 ahead of origin/main" in first.output
    assert "1 are plan 005's own, 0 are other" in first.output
    assert f"ran branch: created {_BRANCH} from main" in first.output
    assert f"ran worktree: created {_TREE} on {_BRANCH}" in first.output
    assert first.output.count("stopped:") == 1
    assert f"stopped: push main and {_BRANCH}, then run start again:" in first.output
    assert f"git push origin main && git push -u origin {_BRANCH}" in first.output
    # Nothing was published.
    assert git_out(scene.root, "rev-parse", "origin/main") != git_out(
        scene.root, "rev-parse", "main"
    )
    assert git_out(scene.root, "ls-remote", "--heads", "origin", _BRANCH) == ""

    git(scene.root, "push", "-q", "origin", "main")
    git(scene.root, "push", "-qu", "origin", _BRANCH)
    third = scene.start()
    assert third.exit_code == 0, third.output
    assert "done activate:" in third.output
    assert "done push-base: main is level with origin/main" in third.output
    assert f"done branch: {_BRANCH} exists" in third.output
    assert "done worktree:" in third.output
    assert "done setup:" in third.output
    assert f"done push: {_BRANCH} is level with origin/{_BRANCH}" in third.output
    assert "skipped pr:" in third.output and "level with main" in third.output
    assert f"work in {_TREE}" in third.output
    assert scene.gh_creates() == 0

    scene.first_commit()
    fourth = scene.start(cwd=scene.worktree)
    assert fourth.exit_code == 0, fourth.output
    assert f"skipped base: on {_BRANCH}" in fourth.output
    assert "ignore:" not in fourth.output
    assert "done push-base: the activation is on origin/main" in fourth.output
    assert f"ran pr: recorded {_URL}" in fourth.output
    assert f"git push origin {_BRANCH}" in fourth.output
    text = (scene.worktree / _REL_PLAN).read_text(encoding="utf-8")
    assert f"pr: {_URL}" in text
    assert git_out(scene.worktree, "log", "-1", "--format=%s").strip() == (
        "plan [pr]: 005 - my-thing"
    )

    calls = scene.gh_calls.read_text(encoding="utf-8")
    assert "--draft --base main" in calls
    assert f"--head {_BRANCH}" in calls
    assert "--title My thing" in calls
    assert (
        "Implements [.planners/plans/005-my-thing/plan.md]"
        "(https://ghe.example.com/owner/repo/blob/main/.planners/plans/005-my-thing/plan.md)"
    ) in calls

    git(scene.worktree, "push", "-q", "origin", _BRANCH)
    last = scene.start(cwd=scene.worktree)
    assert last.exit_code == 0, last.output
    assert f"done pr: the plan records {_URL}" in last.output
    assert scene.gh_creates() == 1
    assert text.count("— Activated.") == 1
    assert text.count("— PR opened:") == 1


def test_start_from_the_main_checkout_reads_the_pr_from_the_branch(
    scene: Scene,
) -> None:
    scene.to_worktree_stage()
    scene.first_commit()
    scene.start(cwd=scene.worktree)
    git(scene.worktree, "push", "-q", "origin", _BRANCH)
    # The base's copy of the plan has no PR: set-pr committed on the branch.
    assert f"pr: {_URL}" not in scene.plan.read_text(encoding="utf-8")
    result = scene.start()
    assert result.exit_code == 0, result.output
    assert f"done pr: the plan records {_URL}" in result.output
    assert scene.gh_creates() == 1


def test_start_stops_on_a_dirty_tree_before_activating(scene: Scene) -> None:
    (scene.root / "scratch.txt").write_text("x\n", encoding="utf-8")
    result = scene.start()
    assert result.exit_code == 1
    assert "1 uncommitted change(s)" in result.output
    assert "scratch.txt" in result.output
    assert "status: draft" in scene.plan.read_text(encoding="utf-8")

    (scene.root / "scratch.txt").unlink()
    assert "ran activate:" in scene.start().output


def test_start_counts_uncommitted_edits_to_a_draft_plan(scene: Scene) -> None:
    with scene.plan.open("a", encoding="utf-8") as handle:
        handle.write("\nAn edit in progress.\n")
    result = scene.start()
    assert result.exit_code == 1
    assert "uncommitted change" in result.output
    assert "status: draft" in scene.plan.read_text(encoding="utf-8")


def test_start_refuses_a_branch_off_the_mainline(scene: Scene) -> None:
    git(scene.root, "checkout", "-qb", "other")
    result = scene.start()
    assert result.exit_code == 1
    assert "HEAD is on other, not a mainline branch" in result.output
    assert "status: draft" in scene.plan.read_text(encoding="utf-8")


def test_start_stops_on_a_base_behind_its_upstream(
    scene: Scene, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    subprocess.run(
        ["git", "clone", "-q", "-b", "main", str(scene.remote), str(other)],
        check=True,
        capture_output=True,
    )
    set_identity(other)
    (other / "theirs.txt").write_text("theirs\n", encoding="utf-8")
    commit_all(other, "theirs")
    git(other, "push", "-q", "origin", "main")

    result = scene.start()
    assert result.exit_code == 1
    assert "main is 1 behind origin/main" in result.output
    assert "git pull --ff-only" in result.output
    assert "status: draft" in scene.plan.read_text(encoding="utf-8")

    git(scene.root, "pull", "-q", "--ff-only")
    assert "ran activate:" in scene.start().output


def test_start_finishes_an_activation_that_failed_to_commit(scene: Scene) -> None:
    hook = scene.root / ".git" / "hooks" / "pre-commit"
    write_script(hook, "exit 1\n")
    failed = scene.start()
    assert failed.exit_code == 1
    assert "status: active" in scene.plan.read_text(encoding="utf-8")
    assert git_out(scene.root, "log", "-1", "--format=%s").strip() == "initial commit"

    hook.unlink()
    resumed = scene.start()
    assert "done base:" in resumed.output
    assert "committing the pending activation" in resumed.output
    assert git_out(scene.root, "log", "-1", "--format=%s").strip() == (
        "plan [activate]: 005 - my-thing"
    )
    assert scene.plan.read_text(encoding="utf-8").count("— Activated.") == 1


def test_start_lists_commits_that_are_not_the_plans_before_the_push(
    scene: Scene,
) -> None:
    (scene.root / "other.txt").write_text("other\n", encoding="utf-8")
    commit_all(scene.root, "unrelated work")
    result = scene.start()
    assert result.exit_code == 1
    assert "1 are plan 005's own, 1 are other" in result.output
    assert "unrelated work" in result.output
    assert "Confirm the commits above" in result.output


def test_start_stops_before_the_branch_when_the_base_carries_another_commit(
    scene: Scene,
) -> None:
    (scene.root / "other.txt").write_text("other\n", encoding="utf-8")
    commit_all(scene.root, "someone else's work")
    result = scene.start()
    assert result.exit_code == 1
    assert "Confirm the commits above before pushing" in result.output
    assert "git push origin main" in result.output
    assert "&&" not in result.output
    # The stop came before any local step that follows the base's push.
    assert "branch:" not in result.output
    assert git_out(scene.root, "branch", "--list", _BRANCH) == ""


def test_start_asks_for_the_branch_alone_when_the_base_is_level(scene: Scene) -> None:
    scene.start()
    git(scene.root, "push", "-q", "origin", "main")
    result = scene.start()
    assert result.exit_code == 1
    assert "done push-base: main is level with origin/main" in result.output
    assert f"stopped: push {_BRANCH}, then run start again:" in result.output
    assert f"git push -u origin {_BRANCH}" in result.output
    assert "&&" not in result.output


def test_start_asks_for_the_base_alone_when_only_the_branch_was_pushed(
    scene: Scene,
) -> None:
    scene.start()
    git(scene.root, "push", "-qu", "origin", _BRANCH)
    result = scene.start()
    assert result.exit_code == 1
    assert "waiting push-base:" in result.output
    assert "stopped: push main, then run start again:" in result.output
    assert "git push origin main" in result.output
    # From the branch's own worktree the same gap stops the run before the PR.
    scene.first_commit()
    on_branch = scene.start(cwd=scene.worktree)
    assert on_branch.exit_code == 1
    assert "main is not pushed, so the plan's activation is not on origin/main" in (
        on_branch.output
    )
    assert scene.gh_creates() == 0


def test_start_stops_for_a_base_with_no_upstream(scene: Scene) -> None:
    git(scene.root, "branch", "--unset-upstream")
    result = scene.start()
    assert result.exit_code == 1
    assert "main has no upstream" in result.output
    assert "git push -u origin main" in result.output


def test_start_commits_the_ignore_rule_when_it_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, ignore=False)
    result = scene.start()
    assert "ran ignore: committed .worktrees/ to .gitignore" in result.output
    assert (scene.root / ".gitignore").read_text(encoding="utf-8") == ".worktrees/\n"
    assert git_out(scene.root, "log", "-1", "--format=%s").strip() == (
        "ignore .worktrees"
    )
    # Not the plan's own, so it is listed for the person pushing.
    assert "1 are plan 005's own, 1 are other" in result.output
    assert "done ignore:" in scene.start().output


def test_start_appends_the_ignore_rule_to_a_gitignore_without_a_newline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, ignore=False)
    (scene.root / ".gitignore").write_text("*.pyc", encoding="utf-8")
    commit_all(scene.root, "ignore bytecode")
    scene.start()
    assert (scene.root / ".gitignore").read_text(encoding="utf-8") == (
        "*.pyc\n.worktrees/\n"
    )


def test_start_finishes_an_ignore_rule_that_failed_to_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, ignore=False)
    hook = scene.root / ".git" / "hooks" / "pre-commit"
    # Lets the activation through and rejects the commit after it.
    write_script(
        hook, "git diff --cached --name-only | grep -q gitignore && exit 1\nexit 0\n"
    )
    assert scene.start().exit_code == 1
    assert git_out(scene.root, "log", "-1", "--format=%s").strip() == (
        "plan [activate]: 005 - my-thing"
    )
    assert ".gitignore" in git_out(scene.root, "status", "--porcelain")

    hook.unlink()
    resumed = scene.start()
    assert "done base:" in resumed.output
    assert "ran ignore: committed .worktrees/ to .gitignore" in resumed.output
    assert (scene.root / ".gitignore").read_text(encoding="utf-8") == ".worktrees/\n"
    assert git_out(scene.root, "status", "--porcelain") == ""


def test_start_counts_any_other_gitignore_edit_as_a_dirty_tree(scene: Scene) -> None:
    scene.start()
    gitignore = scene.root / ".gitignore"
    gitignore.write_text(".worktrees/\n*.log\n", encoding="utf-8")
    result = scene.start()
    assert result.exit_code == 1
    assert "1 uncommitted change(s)" in result.output
    assert ".gitignore" in result.output


def test_start_reports_a_custom_worktree_path_that_is_not_ignored(
    scene: Scene,
) -> None:
    result = scene.start("--worktree", "elsewhere/tree")
    assert "skipped ignore: elsewhere/tree is not ignored" in result.output
    assert "note: elsewhere/tree is outside .worktrees/" in result.output
    assert ".gitignore" not in git_out(scene.root, "show", "--name-only", "HEAD")


def test_start_uses_the_worktree_the_log_records(scene: Scene) -> None:
    (scene.root / ".gitignore").write_text("trees/\n", encoding="utf-8")
    commit_all(scene.root, "ignore trees")
    git(scene.root, "push", "-q", "origin", "main")
    first = scene.start("--worktree", "trees/mine")
    assert "ran worktree: created trees/mine" in first.output
    assert (scene.root / "trees" / "mine" / _REL_PLAN).exists()
    git(scene.root, "push", "-q", "origin", "main")
    # A re-run with no flag reads the path back rather than taking the default.
    result = scene.start()
    assert f"done worktree: {_BRANCH} is checked out at trees/mine" in result.output
    assert not scene.worktree.exists()


def test_start_stops_when_something_else_holds_the_worktree_path(
    scene: Scene,
) -> None:
    scene.worktree.mkdir(parents=True)
    result = scene.start()
    assert result.exit_code == 1
    assert f"{_TREE} exists and is not on {_BRANCH}" in result.output
    assert f"ran branch: created {_BRANCH}" in result.output

    scene.worktree.rmdir()
    resumed = scene.start()
    assert f"done branch: {_BRANCH} exists" in resumed.output
    assert f"ran worktree: created {_TREE}" in resumed.output


def test_start_accepts_a_worktree_at_another_path(scene: Scene, tmp_path: Path) -> None:
    moved = tmp_path / "moved"
    git(scene.root, "branch", _BRANCH, "main")
    git(scene.root, "worktree", "add", "-q", str(moved), _BRANCH)
    result = scene.start()
    assert f"done worktree: {_BRANCH} is checked out at {moved}" in result.output
    assert not scene.worktree.exists()


def test_start_says_to_prune_a_worktree_that_is_gone(scene: Scene) -> None:
    scene.to_worktree_stage()
    # Registered and gone: what a hand-deleted directory leaves behind.
    shutil.rmtree(scene.worktree)
    result = scene.start()
    assert result.exit_code == 1
    assert "git worktree prune" in result.output


def test_start_follows_a_branch_that_is_only_on_the_remote(scene: Scene) -> None:
    scene.to_worktree_stage()
    git(scene.root, "worktree", "remove", "--force", str(scene.worktree))
    git(scene.root, "branch", "-qD", _BRANCH)
    result = scene.start()
    assert f"ran branch: created {_BRANCH} from origin/{_BRANCH}" in result.output
    assert result.exit_code == 0, result.output
    assert (
        git_out(
            scene.root, "rev-parse", "--abbrev-ref", f"{_BRANCH}@{{upstream}}"
        ).strip()
        == f"origin/{_BRANCH}"
    )


def test_start_no_worktree_switches_the_main_checkout(scene: Scene) -> None:
    first = scene.start("--no-worktree")
    assert "none (main checkout)" in scene.plan.read_text(encoding="utf-8")
    assert "skipped ignore: the work is in the main checkout" in first.output
    assert f"ran worktree: switched the checkout to {_BRANCH}" in first.output
    assert "skipped setup: the main checkout is set up already" in first.output
    assert f"git push origin main && git push -u origin {_BRANCH}" in first.output
    assert git_out(scene.root, "branch", "--show-current").strip() == _BRANCH
    assert not scene.worktree.exists()
    # Now on the plan's branch. Pushing it alone leaves the activation off the
    # remote's mainline, and the re-run from the branch says so.
    git(scene.root, "push", "-qu", "origin", _BRANCH)
    second = scene.start()
    assert second.exit_code == 1
    assert "main is not pushed, so the plan's activation is not on origin/main" in (
        second.output
    )
    assert "git push origin main" in second.output
    git(scene.root, "push", "-q", "origin", "main")
    third = scene.start()
    assert third.exit_code == 0, third.output
    assert f"skipped base: on {_BRANCH}" in third.output
    assert "done push-base: the activation is on origin/main" in third.output


def test_setup_runs_the_repos_hook_once(scene: Scene) -> None:
    runs_file = scene.root.parent / "hook-runs"
    hooks = scene.root / ".planners" / "hooks"
    hooks.mkdir()
    write_script(
        hooks / "post-worktree",
        f'pwd >> "{runs_file}"\nexit 0\n',
    )
    commit_all(scene.root, "add hook")
    git(scene.root, "push", "-q", "origin", "main")
    first = scene.start()
    assert "ran setup: ran the post-worktree hook" in first.output
    assert "done setup:" in scene.start().output
    runs = runs_file.read_text(encoding="utf-8").splitlines()
    assert [Path(run).resolve() for run in runs] == [scene.worktree.resolve()]
    # The marker lives under the worktree's git directory, not in its tree.
    assert git_out(scene.worktree, "status", "--porcelain") == ""


def test_setup_reruns_after_a_failing_hook(scene: Scene) -> None:
    flag = scene.root.parent / "hook-ok"
    hooks = scene.root / ".planners" / "hooks"
    hooks.mkdir()
    write_script(
        hooks / "post-worktree",
        f'[ -e "{flag}" ] && exit 0\necho "hook says no" >&2\nexit 3\n',
    )
    commit_all(scene.root, "add hook")
    git(scene.root, "push", "-q", "origin", "main")
    failed = scene.start()
    assert failed.exit_code == 1
    assert "hook says no" in failed.output

    flag.touch()
    assert "ran setup: ran the post-worktree hook" in scene.start().output


def test_setup_syncs_and_copies_claude_and_reports_the_rest(
    scene: Scene, tmp_path: Path
) -> None:
    write_script(
        scene.bin / "uv", f'echo "$@" >> "{tmp_path}/uv-calls"\ntouch uv-ran\nexit 0\n'
    )
    (scene.root / "uv.lock").write_text("", encoding="utf-8")
    (scene.root / ".gitignore").write_text(
        ".worktrees/\n.claude/\ndata\nuv-ran\n", encoding="utf-8"
    )
    (scene.root / "pyproject.toml").write_text(
        '[tool.uv.sources]\nnear = { path = "../near" }\n'
        'pinned = { git = "https://example.com/pinned" }\n',
        encoding="utf-8",
    )
    commit_all(scene.root, "project files")
    git(scene.root, "push", "-q", "origin", "main")
    (scene.root / ".claude").mkdir()
    (scene.root / ".claude" / "settings.json").write_text("{}\n", encoding="utf-8")
    (scene.root / "data").symlink_to(tmp_path)

    result = scene.start()
    assert "ran setup: copied .claude/, ran uv sync" in result.output
    assert "note: near is a relative path dependency" in result.output
    assert "pinned" not in result.output
    assert "note: data is a symlink in the main checkout" in result.output
    assert (scene.worktree / ".claude" / "settings.json").exists()
    assert (scene.worktree / "uv-ran").exists()
    assert (tmp_path / "uv-calls").read_text(encoding="utf-8") == "sync\n"


def test_setup_says_when_it_knows_no_environment(scene: Scene) -> None:
    result = scene.start()
    assert "skipped setup: nothing this step knows how to set up" in result.output
    assert "note: no uv.lock and no .planners/hooks/post-worktree" in result.output


def test_setup_reruns_after_a_failed_sync(scene: Scene, tmp_path: Path) -> None:
    flag = tmp_path / "uv-ok"
    write_script(
        scene.bin / "uv",
        f'[ -e "{flag}" ] && exit 0\necho "cannot sync" >&2\nexit 2\n',
    )
    (scene.root / "uv.lock").write_text("", encoding="utf-8")
    commit_all(scene.root, "lock")
    git(scene.root, "push", "-q", "origin", "main")
    failed = scene.start()
    assert failed.exit_code == 1
    assert "cannot sync" in failed.output

    flag.touch()
    assert "ran setup: ran uv sync" in scene.start().output


def _row(
    path: str, state: str, *detail: str, required: bool = True
) -> dict[str, object]:
    return {
        "path": path,
        "state": state,
        "ok": state == "ok",
        "required": required,
        "detail": list(detail),
    }


class Recorded:
    """A scene whose repo records its symlinks, with a stand-in ``uvx``."""

    def __init__(self, scene: Scene, *names: str, record: bool = True) -> None:
        self.scene = scene
        self.calls = scene.root.parent / "uvx-calls"
        self.target = scene.root.parent / "synced"
        self.target.mkdir()
        ignored = "".join(f"/{name}\n" for name in names)
        (scene.root / ".gitignore").write_text(
            f".worktrees/\n{ignored}", encoding="utf-8"
        )
        if record:
            (scene.root / ".symlinks.toml").write_text("# x\n", encoding="utf-8")
        commit_all(scene.root, "record the symlinks")
        git(scene.root, "push", "-q", "origin", "main")
        for name in names:
            (scene.root / name).symlink_to(self.target)
        self.uvx("exit 0\n")

    def uvx(self, body: str) -> None:
        write_script(
            self.scene.bin / "uvx", f'echo "$PWD $@" >> "{self.calls}"\n{body}'
        )

    def answers(
        self, code: int, *rows: dict[str, object], problems: tuple[str, ...] = ()
    ) -> None:
        """Make the symlinks that are not ``missing``, and print the report."""
        report = self.scene.root.parent / "report.json"
        report.write_text(
            json.dumps({"problems": list(problems), "symlinks": list(rows)}),
            encoding="utf-8",
        )
        made = "".join(
            f'ln -s "{self.target}" "{row["path"]}"\n'
            for row in rows
            if row["state"] != "missing"
        )
        self.uvx(f'{made}cat "{report}"\nexit {code}\n')

    def ran(self) -> list[str]:
        if not self.calls.exists():
            return []
        return self.calls.read_text(encoding="utf-8").splitlines()


_BY_HAND = f"run `uvx repotemplates symlink create {_TREE}`"


def test_setup_runs_nothing_without_a_symlink_record(scene: Scene) -> None:
    recorded = Recorded(scene, "data", record=False)
    result = scene.start()
    assert "note: data is a symlink in the main checkout" in result.output
    assert recorded.ran() == []


def test_setup_makes_the_recorded_symlinks_once(scene: Scene) -> None:
    recorded = Recorded(scene, "data", "stray")
    recorded.answers(0, _row("data", "ok"))
    result = scene.start()
    assert "ran setup: made the recorded symlinks" in result.output
    assert (scene.worktree / "data").is_symlink()
    # Made by the time the missing ones are looked for. The other is not recorded.
    assert "note: data is" not in result.output
    assert "note: stray is a symlink in the main checkout" in result.output

    assert "done setup:" in scene.start().output
    assert recorded.ran() == [
        f"{scene.worktree.resolve()} repotemplates symlink create --json"
    ]


def test_setup_goes_on_past_a_symlink_that_cannot_be_made(scene: Scene) -> None:
    recorded = Recorded(scene, "data", "drive")
    recorded.answers(
        1,
        _row("data", "missing", "2 folders match", "no terminal"),
        _row("drive", "ok"),
    )
    result = scene.start()
    assert "ran setup: made some of the recorded symlinks" in result.output
    assert (
        "note: the recorded symlink data was not made (missing): "
        "2 folders match; no terminal"
    ) in result.output
    assert _BY_HAND in result.output
    # One note for it, and none for the one that was made.
    assert "note: data is a symlink" not in result.output
    assert "drive" not in result.output.split("note:", 1)[1]
    # The run went on to its push stop.
    assert "stopped: push main and" in result.output


def test_setup_does_not_call_a_made_symlink_missing(scene: Scene) -> None:
    recorded = Recorded(scene, "data")
    recorded.answers(1, _row("data", "mount-down", "the mount does not answer"))
    result = scene.start()
    assert (
        "note: the recorded symlink data is there and failed its check (mount-down): "
        "the mount does not answer"
    ) in result.output
    assert "ran setup: made the recorded symlinks" in result.output
    assert "was not made" not in result.output


@pytest.mark.parametrize(
    "rows", [(), (_row("data", "missing", "not here", required=False),)]
)
def test_setup_claims_no_symlink_that_was_not_made(
    scene: Scene, rows: tuple[dict[str, object], ...]
) -> None:
    """The command exits 0 for an empty record and for an optional one not found."""
    Recorded(scene, "data").answers(0, *rows)
    result = scene.start()
    assert "made the recorded" not in result.output
    assert "note: data is a symlink in the main checkout" in result.output


def test_setup_takes_success_without_a_report_as_made(scene: Scene) -> None:
    Recorded(scene, "data").uvx("exit 0\n")
    assert "ran setup: made the recorded symlinks" in scene.start().output


def test_setup_goes_on_when_a_symlinks_place_cannot_be_read(scene: Scene) -> None:
    """A name too long to look up stands in for a folder that cannot be read."""
    name = "x" * 300
    Recorded(scene, "data").answers(1, _row(name, "missing", "cannot read it"))
    result = scene.start()
    assert f"the recorded symlink {name} was not made (missing)" in result.output
    assert "skipped setup: the recorded symlinks were not made, or" in result.output
    assert "stopped: push main and" in result.output


def test_setup_leaves_out_an_optional_symlink(scene: Scene) -> None:
    recorded = Recorded(scene, "data")
    recorded.answers(
        1,
        _row("data", "missing", "not found"),
        _row("extra", "missing", "not here", required=False),
    )
    assert "extra" not in scene.start().output


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("echo 'no such command' >&2\nexit 2\n", "no such command"),
        ("echo first\necho '[1, 2]'\nexit 1\n", "[1, 2]"),
        ("echo '[]'\nexit 1\n", "[]"),
        ("echo '{}'\nexit 1\n", "{}"),
        ("""echo '{"symlinks": [3], "problems": []}'\nexit 1\n""", '"symlinks": [3]'),
        (
            """echo '{"symlinks": [{"path": "data"}], "problems": []}'\nexit 1\n""",
            '{"path": "data"}',
        ),
        ("""echo '{"symlinks": [], "problems": 1}'\nexit 1\n""", '"problems": 1'),
        ("""echo '{"symlinks": [], "problems": [1]}'\nexit 1\n""", '"problems": [1]'),
        (
            "printf '╭─ Error ─╮\\n│ No such command. │\\n╰───────╯\\n' >&2\nexit 2\n",
            "or not checked: No such command.; run",
        ),
        ("exit 4\n", "it printed nothing"),
        (
            """echo '{"symlinks": [], "problems": []}'\nexit 1\n""",
            "it exited 1 and named no symlink",
        ),
    ],
)
def test_setup_falls_back_to_a_plain_note(scene: Scene, body: str, why: str) -> None:
    """An answer that is not the expected JSON still ends in the command to run."""
    Recorded(scene, "data").uvx(body)
    result = scene.start()
    assert "note: the symlinks .symlinks.toml records were not made, or not" in (
        result.output
    )
    assert why in result.output
    assert _BY_HAND in result.output
    assert "stopped: push main and" in result.output


def test_setup_quotes_a_record_that_cannot_be_used(scene: Scene) -> None:
    Recorded(scene, "data").answers(2, problems=("not valid TOML", "no path"))
    result = scene.start()
    assert "or not checked: not valid TOML; no path; run" in result.output


def test_setup_gives_up_on_a_symlink_command_that_hangs(scene: Scene) -> None:
    Recorded(scene, "data").uvx("sleep 60\n")
    scene.monkeypatch.setattr(links, "TIMEOUT", 0.5)
    result = scene.start()
    assert "no answer in 0.5 seconds, which a stalled mount can cause" in result.output
    assert _BY_HAND in result.output
    assert "stopped: push main and" in result.output


def test_setup_goes_on_without_uvx(scene: Scene) -> None:
    Recorded(scene, "data")
    scene.monkeypatch.setattr(links, "COMMAND", ("no-such-uvx", "repotemplates"))
    result = scene.start()
    assert "or not checked: cannot run no-such-uvx:" in result.output
    assert "stopped: push main and" in result.output


def test_setup_leaves_the_recorded_symlinks_to_the_repos_hook(scene: Scene) -> None:
    recorded = Recorded(scene, "data")
    hooks = scene.root / ".planners" / "hooks"
    hooks.mkdir()
    write_script(hooks / "post-worktree", "exit 0\n")
    commit_all(scene.root, "add hook")
    git(scene.root, "push", "-q", "origin", "main")
    assert "ran setup: ran the post-worktree hook" in scene.start().output
    assert recorded.ran() == []


def test_start_asks_for_a_push_of_commits_on_the_branch(scene: Scene) -> None:
    scene.to_worktree_stage()
    (scene.worktree / "work.txt").write_text("work\n", encoding="utf-8")
    git(scene.worktree, "add", "work.txt")
    git(scene.worktree, "commit", "-qm", "work")
    result = scene.start(cwd=scene.worktree)
    assert result.exit_code == 1
    assert f"{_BRANCH} has 1 commit(s) not on origin/{_BRANCH}" in result.output
    assert f"git push origin {_BRANCH}" in result.output
    assert scene.gh_creates() == 0


def test_start_retries_a_pr_gh_refused(scene: Scene) -> None:
    scene.to_worktree_stage()
    scene.first_commit()
    scene.gh_fail.touch()
    failed = scene.start(cwd=scene.worktree)
    assert failed.exit_code == 1
    assert "gh says no" in failed.output

    scene.gh_fail.unlink()
    assert f"ran pr: recorded {_URL}" in scene.start(cwd=scene.worktree).output
    assert scene.gh_creates() == 1


def test_start_commits_a_pr_record_whose_commit_was_refused(
    scene: Scene, tmp_path: Path
) -> None:
    scene.to_worktree_stage()
    scene.first_commit()
    refuse = tmp_path / "refuse-commits"
    write_script(
        scene.root / ".git" / "hooks" / "pre-commit",
        f'[ -e "{refuse}" ] && exit 1\nexit 0\n',
    )
    refuse.touch()
    failed = scene.start(cwd=scene.worktree)
    assert failed.exit_code == 1
    # The record is written and the PR is open; only the commit is missing.
    plan = scene.worktree / _REL_PLAN
    assert f"pr: {_URL}" in plan.read_text(encoding="utf-8")
    assert git_out(scene.worktree, "log", "-1", "--format=%s").strip() == "work"

    refuse.unlink()
    result = scene.start(cwd=scene.worktree)
    assert result.exit_code == 0, result.output
    assert f"ran pr: committed the record of {_URL}" in result.output
    assert f"git push origin {_BRANCH}" in result.output
    assert git_out(scene.worktree, "status", "--porcelain") == ""
    assert git_out(scene.worktree, "log", "-1", "--format=%s").strip() == (
        "plan [pr]: 005 - my-thing"
    )
    # Neither the PR nor its Log entry is made a second time.
    assert scene.gh_creates() == 1
    assert plan.read_text(encoding="utf-8").count("— PR opened:") == 1

    # A later edit to the plan is not a pending record, and is left alone.
    git(scene.worktree, "push", "-q", "origin", _BRANCH)
    plan.write_text(plan.read_text(encoding="utf-8") + "\nA note.\n", encoding="utf-8")
    after = scene.start(cwd=scene.worktree)
    assert after.exit_code == 0, after.output
    assert f"done pr: the plan records {_URL}" in after.output
    assert git_out(scene.worktree, "status", "--porcelain").strip() == (
        f"M {_REL_PLAN.as_posix()}"
    )


def test_start_adopts_an_open_pr_the_plan_does_not_record(scene: Scene) -> None:
    scene.to_worktree_stage()
    scene.first_commit()
    scene.gh_prs.write_text(f'[{{"url": "{_URL}"}}]\n', encoding="utf-8")
    result = scene.start(cwd=scene.worktree)
    assert f"ran pr: recorded {_URL}" in result.output
    assert scene.gh_creates() == 0
    text = (scene.worktree / _REL_PLAN).read_text(encoding="utf-8")
    assert f"pr: {_URL}" in text


def test_start_with_no_remote_runs_in_one_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, kind=None)
    result = scene.start()
    assert result.exit_code == 0, result.output
    assert "skipped push-base: no remote to push to" in result.output
    assert "skipped push: no remote to push to" in result.output
    assert "skipped pr: origin is none" in result.output
    assert scene.worktree.exists()
    assert scene.gh_creates() == 0


def test_start_on_a_single_branch_remote_pushes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, kind="single-branch")
    result = scene.start()
    assert result.exit_code == 0, result.output
    assert "skipped push-base: origin is single-branch: 1 commit(s)" in result.output
    assert "skipped push: origin is single-branch" in result.output
    assert "skipped pr: origin is single-branch" in result.output
    assert git_out(scene.root, "ls-remote", "--heads", "origin", _BRANCH) == ""


def test_start_on_a_single_branch_remote_counts_no_commits_when_level(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, kind="single-branch")
    assert scene.start().exit_code == 0
    git(scene.root, "push", "-q", "origin", "main")
    result = scene.start()
    assert result.exit_code == 0, result.output
    assert "commit(s) unpushed" not in result.output
    assert "skipped push-base: origin is single-branch: a push publishes" in (
        result.output
    )


def test_start_on_a_bare_remote_asks_for_the_pushes_and_opens_no_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, kind="bare")
    result = scene.to_worktree_stage()
    assert result.exit_code == 0, result.output
    assert "skipped pr: origin is bare" in result.output
    assert scene.gh_creates() == 0


@pytest.mark.parametrize("status", ["done", "retired", "implemented"])
def test_start_refuses_a_plan_past_starting(
    status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, status=status)
    result = scene.start()
    assert result.exit_code == 1
    assert f"plan 005 is {status}; there is nothing to start" in result.output


def test_start_refuses_a_recorded_mainline_branch(scene: Scene) -> None:
    text = scene.plan.read_text(encoding="utf-8")
    scene.plan.write_text(text.replace("branch:\n", "branch: main\n"), encoding="utf-8")
    commit_all(scene.root, "record main")
    result = scene.start()
    assert result.exit_code == 1
    assert "records the mainline branch main" in result.output


def test_start_refuses_a_nested_subplan(scene: Scene) -> None:
    subplans = scene.plan.parent / "subplans"
    subplans.mkdir()
    (subplans / "a-step.md").write_text(
        "---\nstatus: draft\nbranch:\n---\n\n# A step\n", encoding="utf-8"
    )
    scene.monkeypatch.chdir(scene.root)
    result = runner.invoke(app, ["start", "005a"])
    assert result.exit_code == 1
    assert "nested subplan" in result.output


def test_start_stops_when_it_cannot_read_the_plan(scene: Scene) -> None:
    scene.plan.write_text("not a plan\n", encoding="utf-8")
    result = scene.start()
    assert result.exit_code == 1
    assert "cannot read" in result.output


def test_start_stops_when_no_mainline_can_be_detected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, kind=None)
    git(scene.root, "branch", "-m", "main", "trunk")
    result = scene.start()
    assert result.exit_code == 1
    assert "cannot tell which branch is the mainline" in result.output
    assert "status: draft" in scene.plan.read_text(encoding="utf-8")


def test_start_stops_on_a_gh_answer_it_cannot_read(scene: Scene) -> None:
    scene.to_worktree_stage()
    scene.first_commit()
    scene.gh_prs.write_text("not json\n", encoding="utf-8")
    result = scene.start(cwd=scene.worktree)
    assert result.exit_code == 1
    assert "is not JSON" in result.output
    assert scene.gh_creates() == 0


def test_setup_stops_when_it_cannot_copy_claude(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    (scene.root / ".claude").mkdir()
    (scene.root / ".gitignore").write_text(".worktrees/\n.claude/\n", encoding="utf-8")
    commit_all(scene.root, "ignore claude")
    git(scene.root, "push", "-q", "origin", "main")

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("planners.start.shutil.copytree", refuse)
    result = scene.start()
    assert result.exit_code == 1
    assert "cannot copy .claude/ into the worktree: disk full" in result.output

    monkeypatch.undo()
    # Undoing the patch also undoes the Scene's PATH and working directory.
    monkeypatch.setenv("PATH", f"{scene.bin}{os.pathsep}{os.environ['PATH']}")
    assert "ran setup: copied .claude/" in scene.start().output


def test_setup_does_not_take_a_partial_claude_copy_for_a_finished_one(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude = scene.root / ".claude"
    claude.mkdir()
    (claude / "settings.json").write_text("{}\n", encoding="utf-8")
    (scene.root / ".gitignore").write_text(".worktrees/\n.claude/\n", encoding="utf-8")
    commit_all(scene.root, "ignore claude")
    git(scene.root, "push", "-q", "origin", "main")

    def stop_partway(_source: Path, target: Path, **_kwargs: object) -> None:
        target.mkdir()
        (target / "half-written").write_text("", encoding="utf-8")
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr("planners.start.shutil.copytree", stop_partway)
        assert scene.start().exit_code == 1
    assert not (scene.worktree / ".claude").exists()

    assert "ran setup: copied .claude/" in scene.start().output
    copied = scene.worktree / ".claude"
    assert sorted(path.name for path in copied.iterdir()) == ["settings.json"]


def test_start_stops_on_an_edit_to_a_plan_already_active_at_head(scene: Scene) -> None:
    scene.start()
    head = git_out(scene.root, "rev-parse", "HEAD")
    assert git_out(scene.root, "log", "-1", "--format=%s").startswith("plan [activate]")
    text = scene.plan.read_text(encoding="utf-8")
    scene.plan.write_text(text + "\nAn edit.\n", encoding="utf-8")

    result = scene.start()
    assert result.exit_code == 1
    assert "1 uncommitted change(s)" in result.output
    assert git_out(scene.root, "rev-parse", "HEAD") == head
    assert "An edit." in scene.plan.read_text(encoding="utf-8")

"""CLI tests for ``finish``: scratch repos with a bare remote and a fake ``gh``."""

import json
import os
import shlex
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from planners.cli import _merge_command, app
from planners.finish import (
    PullRequest,
    Stop,
    delete_remote_branch,
    is_ancestor,
    merge_subject,
)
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

_BRANCH = "feature/my-thing"
_URL = "https://github.com/owner/repo/pull/7"
_PLAN = (
    "---\nid: 5\nslug: my-thing\nstatus: {status}\nbranch: feature/my-thing\n"
    "created: 2026-06-07T12:00:00-07:00\nconcluded:{concluded}\npr:{pr}\n---\n\n"
    "# My thing\n\n## Plan\n\nBody.\n\n"
    "## Log\n\n- **2026-06-08T12:00:00-07:00** — Activated.\n"
    "  - Branch: `feature/my-thing`\n  - Base: `main` at `0000000`\n"
    "  - Worktree: `.worktrees/my-thing`\n  - PR: pending\n"
)


def _plan_text(status: str, pr: str | None = "", concluded: str = "") -> str:
    shown = " null" if pr is None else (f" {pr}" if pr else "")
    return _PLAN.format(
        status=status, pr=shown, concluded=f" {concluded}" if concluded else ""
    )


def _index(cwd: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(cwd)
    result = runner.invoke(app, ["index", "."])
    assert result.exit_code == 0, result.output


class Scene:
    """A repo on ``main`` with plan 005 closed on its branch, in a worktree."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        pr: str | None = _URL,
        status: str = "done",
        reindex_branch: bool = True,
    ) -> None:
        self.tmp = tmp_path
        self.root = tmp_path / "repo"
        self.remote = tmp_path / "remote.git"
        self.worktree = self.root / ".worktrees" / "my-thing"
        self.state = tmp_path / "gh"
        self.state.mkdir()
        self.monkeypatch = monkeypatch

        self.root.mkdir()
        init_git(self.root)
        plan = self.root / ".planners" / "plans" / "005-my-thing" / "plan.md"
        plan.parent.mkdir(parents=True)
        plan.write_text(_plan_text("active"), encoding="utf-8")
        (self.root / ".gitignore").write_text(".worktrees/\n", encoding="utf-8")
        _index(self.root, monkeypatch)
        commit_all(self.root, "plan [activate]: 005 - my-thing")
        bare_remote(self.root, self.remote)
        git(self.root, "push", "-qu", "origin", "main")

        git(self.root, "worktree", "add", "-q", str(self.worktree), "-b", _BRANCH)
        (self.worktree / "work.txt").write_text("work\n", encoding="utf-8")
        commit_all(self.worktree, "work")
        closed = self.worktree / ".planners" / "plans" / "005-my-thing" / "plan.md"
        closed.write_text(
            _plan_text(status, pr, "2026-06-09T12:00:00-07:00"), encoding="utf-8"
        )
        if reindex_branch:
            _index(self.worktree, monkeypatch)
        commit_all(self.worktree, "plan [close]: 005 - my-thing")
        git(self.worktree, "push", "-qu", "origin", _BRANCH)

        # The clone the fake gh merges in, standing in for GitHub's merge.
        merger = self.state / "merger"
        subprocess.run(
            ["git", "clone", "-q", "-b", "main", str(self.remote), str(merger)],
            check=True,
            capture_output=True,
        )
        set_identity(merger)
        self.set_view(_pr())
        (self.state / "merged.json").write_text(
            json.dumps(_pr("MERGED")), encoding="utf-8"
        )
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        write_script(
            self.bin / "gh",
            f'd="{self.state}"\n'
            'echo "$@" >> "$d/calls"\n'
            'case "$1 $2" in\n'
            '"pr view")\n'
            '  n=$(cat "$d/count" 2>/dev/null || echo 0); n=$((n+1)); '
            'echo $n > "$d/count"\n'
            '  if [ -f "$d/merged" ]; then cat "$d/merged.json"\n'
            '  elif [ -f "$d/view.$n" ]; then cat "$d/view.$n"\n'
            '  else cat "$d/view"; fi ;;\n'
            '"pr merge")\n'
            '  git -C "$d/merger" fetch -q origin'
            f' && git -C "$d/merger" merge -q --no-ff origin/{_BRANCH} -m merged'
            ' && git -C "$d/merger" push -q origin HEAD:main'
            ' && touch "$d/merged" ;;\n'
            "esac\n",
        )
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.chdir(self.root)

    def set_view(self, data: dict[str, object], n: int | None = None) -> None:
        name = "view" if n is None else f"view.{n}"
        (self.state / name).write_text(json.dumps(data), encoding="utf-8")

    def merge_on_github(self) -> None:
        subprocess.run(
            ["gh", "pr", "merge", "7"], check=True, env={**os.environ}, cwd=self.root
        )
        (self.state / "calls").unlink()

    def calls(self) -> list[str]:
        path = self.state / "calls"
        if not path.exists():
            return []
        return path.read_text(encoding="utf-8").splitlines()

    def merges(self) -> list[str]:
        return [c for c in self.calls() if c.startswith("pr merge")]

    def finish(self, *args: str) -> Result:
        return runner.invoke(app, ["finish", "005", *args], catch_exceptions=False)

    def has_branch(self, ref: str) -> bool:
        return (
            subprocess.run(
                ["git", "rev-parse", "--verify", "-q", ref],
                cwd=self.root,
                capture_output=True,
            ).returncode
            == 0
        )


def _pr(state: str = "OPEN", *, fork: bool = False) -> dict[str, object]:
    return {
        "number": 7,
        "state": state,
        "baseRefName": "main",
        "headRefName": _BRANCH,
        "isCrossRepository": fork,
        "headRepositoryOwner": {"login": "owner"},
    }


def _assert_finished(scene: Scene, *, published: bool = True) -> None:
    root = scene.root
    assert not scene.worktree.exists()
    assert not scene.has_branch(f"refs/heads/{_BRANCH}")
    assert not git_out(root, "ls-remote", "--heads", "origin", _BRANCH).strip()
    assert git_out(root, "branch", "--show-current").strip() == "main"
    if published:
        assert git_out(root, "rev-parse", "HEAD") == git_out(
            root, "rev-parse", "origin/main"
        )
    assert (root / "work.txt").is_file()
    assert git_out(root, "status", "--porcelain") == ""


def _assert_untouched(scene: Scene) -> None:
    assert scene.worktree.is_dir()
    assert scene.has_branch(f"refs/heads/{_BRANCH}")
    assert git_out(scene.root, "ls-remote", "--heads", "origin", _BRANCH).strip()


def test_finish_cleans_up_after_a_merged_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    result = scene.finish()
    assert result.exit_code == 0, result.output
    _assert_finished(scene)
    # finish reads the PR and never merges it: the merge is the session's call.
    assert scene.merges() == []
    for line in (
        f"plan 005: {_BRANCH} is merged into main by PR #7",
        "removed the worktree .worktrees/my-thing",
        "pulled main",
        f"deleted {_BRANCH} on origin",
        f"deleted {_BRANCH} locally",
        "finished plan 005",
    ):
        assert line in result.output
    # The index was current on the branch, so the merge left nothing to commit.
    assert "plan index" not in result.output


def test_finish_twice_is_a_no_op(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    assert scene.finish().exit_code == 0
    head = git_out(scene.root, "rev-parse", "HEAD")
    again = scene.finish()
    assert again.exit_code == 0, again.output
    assert f"no worktree has {_BRANCH} checked out" in again.output
    assert f"{_BRANCH} is already gone from origin" in again.output
    assert f"{_BRANCH} is already gone locally" in again.output
    assert git_out(scene.root, "rev-parse", "HEAD") == head
    _assert_finished(scene)


def test_finish_without_a_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    git(scene.root, "worktree", "remove", str(scene.worktree))
    scene.merge_on_github()
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert f"no worktree has {_BRANCH} checked out" in result.output
    _assert_finished(scene)


def test_finish_stops_on_an_open_pr_and_names_the_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    result = scene.finish()
    assert result.exit_code == 1
    assert "PR #7 is not merged yet" in result.output
    assert (
        f"gh pr merge 7 --merge --subject 'merge: PR #7 - {_BRANCH}'" in result.output
    )
    assert scene.merges() == []
    _assert_untouched(scene)


def test_finish_stops_on_a_closed_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.set_view(_pr("CLOSED"))
    result = scene.finish()
    assert result.exit_code == 1
    assert "PR #7 is closed without being merged" in result.output
    _assert_untouched(scene)


def test_finish_commits_an_index_the_merge_left_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, reindex_branch=False)
    scene.merge_on_github()
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert "committed the regenerated plan index; push main" in result.output
    assert git_out(scene.root, "log", "-1", "--format=%s").strip() == (
        "update plan index after merge"
    )
    readme = (scene.root / ".planners" / "README.md").read_text(encoding="utf-8")
    assert "| done |" in readme
    # finish publishes no code, so the commit waits for the session's push.
    assert git_out(scene.root, "rev-list", "--count", "origin/main..main") == "1\n"
    _assert_finished(scene, published=False)


def test_finish_stops_on_a_dirty_worktree_and_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    loose = scene.worktree / "loose.txt"
    loose.write_text("loose\n", encoding="utf-8")
    first = scene.finish()
    assert first.exit_code == 1
    assert "1 uncommitted change(s)" in first.output
    _assert_untouched(scene)

    loose.unlink()
    second = scene.finish()
    assert second.exit_code == 0, second.output
    _assert_finished(scene)


def test_finish_stops_on_unpushed_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    (scene.worktree / "late.txt").write_text("late\n", encoding="utf-8")
    commit_all(scene.worktree, "late")
    result = scene.finish()
    assert result.exit_code == 1
    assert "1 commit(s) main does not have" in result.output
    _assert_untouched(scene)


def test_finish_stops_on_a_branch_the_base_lacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    git(scene.root, "worktree", "remove", str(scene.worktree))
    scene.merge_on_github()
    # A commit on the local branch that the PR never carried.
    git(scene.root, "checkout", "-q", _BRANCH)
    (scene.root / "stray.txt").write_text("stray\n", encoding="utf-8")
    commit_all(scene.root, "stray")
    git(scene.root, "checkout", "-q", "main")
    result = scene.finish()
    assert result.exit_code == 1
    assert f"{_BRANCH} holds commits main does not" in result.output
    assert scene.has_branch(f"refs/heads/{_BRANCH}")


def test_finish_stop_keeps_the_steps_before_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    # A commit on the remote branch after the merge, which the worktree never saw.
    merger = scene.state / "merger"
    git(merger, "fetch", "-q", "origin")
    git(merger, "checkout", "-q", "-b", "late", f"origin/{_BRANCH}")
    (merger / "late.txt").write_text("late\n", encoding="utf-8")
    commit_all(merger, "late")
    git(merger, "push", "-q", "origin", f"HEAD:{_BRANCH}")

    first = scene.finish()
    assert first.exit_code == 1
    assert f"origin/{_BRANCH} holds commits main does not" in first.output
    # The worktree and the pull were done before the stop, and they stay done.
    assert not scene.worktree.exists()
    assert (scene.root / "work.txt").is_file()
    # The step it stopped on, and the one after it, were not.
    assert git_out(scene.root, "ls-remote", "--heads", "origin", _BRANCH).strip()
    assert scene.has_branch(f"refs/heads/{_BRANCH}")

    second = scene.finish()
    assert second.exit_code == 1
    assert f"no worktree has {_BRANCH} checked out" in second.output
    assert f"origin/{_BRANCH} holds commits main does not" in second.output


def _add_pre_worktree_remove(scene: Scene, body: str) -> None:
    """Commit a ``pre-worktree-remove`` hook on the branch, and push it."""
    hooks = scene.worktree / ".planners" / "hooks"
    hooks.mkdir()
    write_script(hooks / "pre-worktree-remove", body)
    commit_all(scene.worktree, "add the hook")
    git(scene.worktree, "push", "-q")


def test_finish_runs_the_pre_worktree_remove_hook_inside_the_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    marker = tmp_path / "hook-ran"
    _add_pre_worktree_remove(scene, f'pwd > "{marker}"\n')
    scene.merge_on_github()
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert Path(marker.read_text(encoding="utf-8").strip()) == scene.worktree.resolve()
    assert result.output.index(
        "ran the pre-worktree-remove hook"
    ) < result.output.index("removed the worktree")
    _assert_finished(scene)


def test_finish_stops_when_the_pre_worktree_remove_hook_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    _add_pre_worktree_remove(scene, "exit 3\n")
    scene.merge_on_github()
    result = scene.finish()
    assert result.exit_code == 1
    _assert_untouched(scene)


def test_finish_stops_on_a_plan_that_is_not_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, status="implemented")
    result = scene.finish()
    assert result.exit_code == 1
    assert f"plan 005 is implemented on {_BRANCH}" in result.output
    assert scene.calls() == []


@pytest.mark.parametrize("below", ["", "docs"])
def test_finish_from_inside_the_worktree_moves_to_the_main_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, below: str
) -> None:
    """A session whose shell is in the worktree can finish without leaving it."""
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    start = scene.worktree / below
    start.mkdir(exist_ok=True)
    monkeypatch.chdir(start)
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert f"running from the main checkout, {scene.root.resolve()}" in result.output
    assert "finished plan 005" in result.output
    _assert_finished(scene)


def test_finish_from_inside_the_worktree_still_checks_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    (scene.worktree / "scratch.txt").write_text("keep me\n", encoding="utf-8")
    monkeypatch.chdir(scene.worktree)
    result = scene.finish()
    assert result.exit_code == 1
    assert (scene.worktree / "scratch.txt").is_file()
    _assert_untouched(scene)


def test_finish_stops_when_it_runs_from_the_worktree_s_own_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removing the worktree would remove the program partway through."""
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    monkeypatch.chdir(scene.worktree)
    monkeypatch.setattr("sys.prefix", str(scene.worktree / ".venv"))
    result = scene.finish("--no-pr")
    assert result.exit_code == 1
    command = f"(cd {scene.root.resolve()} && planners finish 005 --no-pr)"
    assert command in result.output
    _assert_untouched(scene)


def test_finish_stops_in_the_worktree_of_a_bare_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """There is no main checkout to move to."""
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    bare, tree = tmp_path / "bare.git", tmp_path / "tree"
    subprocess.run(
        ["git", "clone", "-q", "--bare", str(scene.remote), str(bare)], check=True
    )
    git(bare, "worktree", "add", "-q", str(tree), _BRANCH)
    monkeypatch.chdir(tree)
    result = scene.finish()
    assert result.exit_code == 1
    assert "no main checkout" in result.output
    assert tree.is_dir()


@pytest.mark.parametrize("flag", [False, True])
def test_finish_after_a_local_merge(
    flag: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `pr: null` takes the local path on its own; --no-pr takes it with a PR set.
    scene = Scene(tmp_path, monkeypatch, pr=_URL if flag else None)
    args = ["--no-pr"] if flag else []

    unmerged = scene.finish(*args)
    assert unmerged.exit_code == 1
    assert f"{_BRANCH} is not merged into main yet" in unmerged.output
    assert (
        f"git merge --no-ff {_BRANCH} -m 'merge: {_BRANCH}' && git push"
        in unmerged.output
    )
    _assert_untouched(scene)

    git(scene.root, "merge", "--no-ff", _BRANCH, "-m", f"merge: {_BRANCH}")
    git(scene.root, "push", "-q")
    result = scene.finish(*args)
    assert result.exit_code == 0, result.output
    assert f"{_BRANCH} is merged into main by a local merge" in result.output
    assert scene.calls() == []
    _assert_finished(scene)


def test_finish_leaves_a_single_branch_base_unpushed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # On a single-branch remote the local merge is the merge; pushing the base
    # would publish into the live document, so finish neither asks nor pulls.
    scene = Scene(tmp_path, monkeypatch, pr=None)
    git(scene.root, "config", "planners.remoteKind", "single-branch")

    unmerged = scene.finish()
    assert unmerged.exit_code == 1
    assert f"git merge --no-ff {_BRANCH} -m 'merge: {_BRANCH}'\n" in unmerged.output
    assert "&& git push" not in unmerged.output

    git(scene.root, "merge", "--no-ff", _BRANCH, "-m", f"merge: {_BRANCH}")
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert "main was not pushed" in result.output
    _assert_finished(scene, published=False)
    assert git_out(scene.root, "rev-parse", "HEAD") != git_out(
        scene.root, "rev-parse", "origin/main"
    )


def test_finish_asks_no_push_with_no_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With no origin there is nowhere to push, so the stop prints the merge alone.
    scene = Scene(tmp_path, monkeypatch, pr=None)
    git(scene.root, "remote", "remove", "origin")

    unmerged = scene.finish()
    assert unmerged.exit_code == 1
    assert f"{_BRANCH} is not merged into main yet" in unmerged.output
    assert f"git merge --no-ff {_BRANCH} -m 'merge: {_BRANCH}'\n" in unmerged.output
    assert "git push" not in unmerged.output
    assert scene.worktree.is_dir()
    assert scene.has_branch(f"refs/heads/{_BRANCH}")


def test_finish_repoints_a_hook_installed_from_the_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    hooks = scene.root / ".git" / "hooks"
    python = scene.worktree / ".venv" / "bin" / "python"
    write_script(hooks / "pre-commit", f"INSTALL_PYTHON={python}\nexit 0\n")
    write_script(hooks / "post-merge", "INSTALL_PYTHON=/usr/bin/python3\nexit 0\n")
    # A backup is not a hook type pre-commit can install, so it is left alone.
    write_script(hooks / "pre-commit.legacy", f"INSTALL_PYTHON={python}\nexit 0\n")
    uv_calls = tmp_path / "uv-calls"
    write_script(scene.bin / "uv", f'echo "$@" >> "{uv_calls}"\n')
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert uv_calls.read_text(encoding="utf-8").splitlines() == [
        "run pre-commit install --hook-type pre-commit"
    ]
    assert "re-installed the pre-commit hook" in result.output


def test_finish_with_the_branch_in_the_main_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Worked without a worktree: the main checkout is not a worktree to remove.
    scene = Scene(tmp_path, monkeypatch)
    git(scene.root, "worktree", "remove", str(scene.worktree))
    git(scene.root, "checkout", "-q", _BRANCH)
    scene.merge_on_github()
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert f"no worktree has {_BRANCH} checked out" in result.output
    assert "checked out main" in result.output
    _assert_finished(scene)


def test_finish_after_github_deleted_the_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Auto-delete of head branches: the worktree's upstream is pruned away.
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    git(scene.root, "push", "-q", "origin", "--delete", _BRANCH)
    git(scene.root, "fetch", "-q", "--prune")
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert "removed the worktree" in result.output
    assert f"{_BRANCH} is already gone from origin" in result.output
    _assert_finished(scene)


def test_finish_after_gh_deleted_the_branch_and_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `gh pr merge --delete-branch` on some versions: only the merged base still
    # has the closed plan, and the local base is not pulled yet.
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    git(scene.root, "worktree", "remove", str(scene.worktree))
    git(scene.root, "branch", "-q", "-D", _BRANCH)
    git(scene.root, "push", "-q", "origin", "--delete", _BRANCH)
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert "pulled main" in result.output
    _assert_finished(scene)


def test_finish_stops_on_a_hand_edited_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.merge_on_github()
    git(scene.root, "pull", "-q", "--ff-only")
    index = scene.root / ".planners" / "README.md"
    index.write_text(index.read_text(encoding="utf-8") + "hand edit\n", "utf-8")
    result = scene.finish()
    assert result.exit_code == 1
    assert ".planners/README.md has uncommitted changes" in result.output
    assert "hand edit" in index.read_text(encoding="utf-8")
    _assert_untouched(scene)


def test_finish_fast_forwards_a_base_with_no_upstream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pushed without -u: no pull is possible, so origin/<base> is the merged base.
    scene = Scene(tmp_path, monkeypatch)
    git(scene.root, "branch", "--unset-upstream", "main")
    scene.merge_on_github()
    result = scene.finish()
    assert result.exit_code == 0, result.output
    assert "fast-forwarded main to origin/main" in result.output
    _assert_finished(scene)


def test_is_ancestor_stops_on_a_missing_ref(tmp_path: Path) -> None:
    init_git(tmp_path)
    (tmp_path / "a.txt").write_text("a\n", encoding="utf-8")
    commit_all(tmp_path, "a")
    assert is_ancestor(tmp_path, "HEAD", "HEAD")
    with pytest.raises(Stop, match="exit 128"):
        is_ancestor(tmp_path, "refs/remotes/origin/gone", "HEAD")


def test_merge_subject_truncates_the_label() -> None:
    assert merge_subject(_BRANCH, 7) == f"merge: PR #7 - {_BRANCH}"
    assert merge_subject(_BRANCH) == f"merge: {_BRANCH}"
    long = "feature/install-activate-precommit-hook-from-the-main-checkout"
    subject = merge_subject(long, 6)
    assert len(subject) == 60
    assert subject == "merge: PR #6 - feature/install-activate-precommit-hook-fr..."


def test_pull_request_names_a_fork_by_owner() -> None:
    assert PullRequest.from_json(_pr()).label == _BRANCH
    assert PullRequest.from_json(_pr(fork=True)).label == f"owner/{_BRANCH}"


def test_delete_remote_branch_stops_on_a_push_made_after_the_fetch(
    tmp_path: Path,
) -> None:
    root, remote, other = tmp_path / "repo", tmp_path / "remote.git", tmp_path / "other"
    root.mkdir()
    init_git(root)
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    commit_all(root, "a")
    bare_remote(root, remote)
    git(root, "push", "-q", "origin", "main", "main:feature/x")
    git(root, "fetch", "-q", "origin")
    # A collaborator pushes to the branch after this checkout last fetched; the
    # tracking ref still says the branch is merged.
    subprocess.run(
        ["git", "clone", "-q", "-b", "feature/x", str(remote), str(other)], check=True
    )
    set_identity(other)
    (other / "b.txt").write_text("b\n", encoding="utf-8")
    commit_all(other, "b")
    git(other, "push", "-q", "origin", "feature/x")

    said: list[str] = []
    with pytest.raises(Stop, match="has not been fetched"):
        delete_remote_branch(
            root, "feature/x", "main", said.append, against="origin/main"
        )
    git(root, "fetch", "-q", "origin")
    with pytest.raises(Stop, match="holds commits main does not"):
        delete_remote_branch(
            root, "feature/x", "main", said.append, against="origin/main"
        )
    assert git_out(root, "ls-remote", "--heads", "origin", "feature/x").strip()


def test_delete_remote_branch_reads_the_branch_it_was_asked_about(
    tmp_path: Path,
) -> None:
    # `ls-remote` matches a name against the tail of each ref, so `fix` also
    # lists `a/fix`, which sorts first. The unmerged `a/fix` must not stand in
    # for the merged `fix`, nor for a `fix` that is already gone.
    root, remote = tmp_path / "repo", tmp_path / "remote.git"
    root.mkdir()
    init_git(root)
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    commit_all(root, "a")
    bare_remote(root, remote)
    git(root, "push", "-q", "origin", "main", "main:fix")
    git(root, "checkout", "-q", "-b", "a/fix")
    (root / "b.txt").write_text("b\n", encoding="utf-8")
    commit_all(root, "b")
    git(root, "push", "-q", "origin", "a/fix")
    git(root, "checkout", "-q", "main")
    git(root, "fetch", "-q", "origin")

    said: list[str] = []
    delete_remote_branch(root, "fix", "main", said.append, against="origin/main")
    assert said == ["deleted fix on origin"]
    delete_remote_branch(root, "fix", "main", said.append, against="origin/main")
    assert said[-1] == "fix is already gone from origin"
    assert git_out(root, "ls-remote", "origin", "refs/heads/a/fix").strip()


def test_merge_command_quotes_a_hostile_branch_name() -> None:
    branch = "feature/x$(touch pwned);y"
    command = _merge_command(branch)
    assert shlex.split(command) == [
        "git",
        "merge",
        "--no-ff",
        branch,
        "-m",
        f"merge: {branch}",
    ]


def _state(scene: Scene) -> tuple[str, ...]:
    """Everything ``--print-merge`` promises not to touch."""
    return (
        git_out(scene.root, "for-each-ref"),
        git_out(scene.root, "status", "--porcelain"),
        git_out(scene.root, "worktree", "list"),
        git_out(scene.root, "ls-remote", "origin"),
    )


def test_print_merge_prints_the_gh_command_and_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    before = _state(scene)
    # The main checkout's copy has no `pr:`, so this reads the branch's copy.
    result = scene.finish("--print-merge")
    assert result.exit_code == 0, result.output
    assert shlex.split(result.stdout) == [
        "gh",
        "pr",
        "merge",
        "7",
        "--merge",
        "--subject",
        f"merge: PR #7 - {_BRANCH}",
    ]
    assert scene.calls() == []
    assert _state(scene) == before
    _assert_untouched(scene)


def test_print_merge_fetches_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    # A remote that cannot be reached fails any fetch.
    git(scene.root, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    result = scene.finish("--print-merge")
    assert result.exit_code == 0, result.output
    assert "gh pr merge 7" in result.stdout


def test_print_merge_from_the_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    monkeypatch.chdir(scene.worktree)
    result = scene.finish("--print-merge")
    assert result.exit_code == 0, result.output
    assert "gh pr merge 7" in result.stdout


@pytest.mark.parametrize(
    ("pr", "flags"), [(_URL, ("--no-pr",)), (None, ()), ("", ("--no-pr",))]
)
def test_print_merge_without_a_pr_prints_the_local_merge(
    pr: str | None,
    flags: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = Scene(tmp_path, monkeypatch, pr=pr)
    before = _state(scene)
    result = scene.finish("--print-merge", *flags)
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == _merge_command(_BRANCH)
    assert _state(scene) == before


def test_print_merge_cuts_a_long_subject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    long_branch = "feature/" + "x" * 80
    git(scene.root, "branch", "-m", _BRANCH, long_branch)
    plan = scene.root / ".planners" / "plans" / "005-my-thing" / "plan.md"
    plan.write_text(
        plan.read_text(encoding="utf-8").replace(_BRANCH, long_branch),
        encoding="utf-8",
    )
    result = scene.finish("--print-merge")
    assert result.exit_code == 0, result.output
    subject = shlex.split(result.stdout)[-1]
    assert subject == merge_subject(long_branch, 7)
    assert len(subject) == 60
    assert subject.endswith("...")


@pytest.mark.parametrize(
    ("pr", "message"),
    [
        ("", "records no PR"),
        ("https://example.com/owner/repo/merge_requests/7", "names no PR number"),
    ],
)
def test_print_merge_stops_without_a_usable_pr(
    pr: str, message: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch, pr=pr)
    result = scene.finish("--print-merge")
    assert result.exit_code == 1
    assert message in result.output


def _stop_merge_line(result: Result) -> list[str]:
    """The ``gh pr merge`` line of a stop message, as a shell would split it."""
    line = next(ln for ln in result.output.splitlines() if "gh pr merge" in ln)
    return shlex.split(line)


def test_finish_stop_quotes_a_branch_name_a_shell_would_expand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.set_view({**_pr(), "headRefName": "feature/$(touch-me)"})
    result = scene.finish()
    assert result.exit_code == 1
    assert "'merge: PR #7 - feature/$(touch-me)'" in result.output
    assert _stop_merge_line(result)[-1] == "merge: PR #7 - feature/$(touch-me)"


def test_finish_stop_keeps_the_owner_of_a_fork_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = Scene(tmp_path, monkeypatch)
    scene.set_view(_pr(fork=True))
    result = scene.finish()
    assert result.exit_code == 1
    assert _stop_merge_line(result)[-1] == f"merge: PR #7 - owner/{_BRANCH}"

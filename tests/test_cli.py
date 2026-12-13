"""End-to-end tests for the CLI commands via Typer's runner."""

import json
import subprocess
from importlib import metadata
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from planners import cli as cli_mod
from planners.cli import app
from planners.host import HOOKS
from planners.metadata import PlanMetadata
from tests.helpers import commit_all, git, git_out, init_git

runner = CliRunner()


def _write_plan(plans_dir: Path, dirname: str, body: str) -> Path:
    """Write a plan at ``<plans_dir>/<dirname>/plan.md`` and return its path."""
    plan_dir = plans_dir / dirname
    plan_dir.mkdir(parents=True, exist_ok=True)
    path = plan_dir / "plan.md"
    path.write_text(body, encoding="utf-8")
    return path


def _write_file(path: Path, body: str) -> Path:
    """Write an arbitrary (non-plan) file, creating parents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


_VALID_PLAN = (
    "---\nid: 1\nslug: thing\nstatus: active\nbranch: feature/thing\n"
    "created: 2026-06-07T12:00:00-07:00\nconcluded:\npr:\n---\n\n# Thing\n"
)


def test_schema_lists_fields() -> None:
    result = runner.invoke(app, ["schema"])
    assert result.exit_code == 0
    fields = ("id", "slug", "sub", "status", "branch", "created", "concluded", "pr")
    for field in fields:
        assert field in result.output


def test_schema_list_models() -> None:
    result = runner.invoke(app, ["schema", "--list"])
    assert result.exit_code == 0
    assert "PlanMetadata" in result.output


def test_version_flag_prints_metadata_version() -> None:
    expected = metadata.version("planners")
    for flag in ("--version", "-V"):
        result = runner.invoke(app, [flag])
        assert result.exit_code == 0
        assert result.output == f"planners {expected}\n"
    # Eager: answers before the rest of the line is read.
    result = runner.invoke(app, ["--version", "no-such-command"])
    assert result.exit_code == 0
    assert result.output == f"planners {expected}\n"
    # -v is not the version flag.
    assert runner.invoke(app, ["-v"]).exit_code == 2


def test_validate_passes_on_conformant_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", ".planners/plans"])
    assert result.exit_code == 0


@pytest.mark.parametrize(
    ("dirname", "body"),
    [
        # status not in the enum
        ("001-thing", _VALID_PLAN.replace("status: active", "status: bogus")),
        # literal "none"
        ("001-thing", _VALID_PLAN.replace("pr:", "pr: none")),
        # id/slug disagree with the plan directory name
        ("009-other", _VALID_PLAN),
    ],
)
def test_validate_fails_on_violations(
    dirname: str, body: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", dirname, body)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", f".planners/plans/{dirname}/plan.md"])
    assert result.exit_code == 1


def test_validate_names_the_plan_and_both_timestamps_when_out_of_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    created, concluded = "2026-06-07T12:00:00-07:00", "2026-06-07T11:59:00-07:00"
    body = (
        f"---\nid: 3\nslug: bad-order\nstatus: done\nbranch: null\n"
        f"created: {created}\nconcluded: {concluded}\npr: null\n---\n\n# Bad order\n"
    )
    _write_plan(tmp_path / ".planners" / "plans", "003-bad-order", body)
    monkeypatch.chdir(tmp_path)
    path = ".planners/plans/003-bad-order/plan.md"
    result = runner.invoke(app, ["validate", path])
    assert result.exit_code == 1
    assert f"{path}: concluded {concluded} is before created {created}" in result.output


def test_validate_named_plan_dir_checks_its_plan_md(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Naming a plan directory itself (not its plan.md, not the container) must
    # validate the plan.md inside it — not silently report zero files.
    _write_plan(tmp_path / ".planners" / "plans", "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    ok = runner.invoke(app, ["validate", ".planners/plans/001-thing"])
    assert ok.exit_code == 0
    assert "1 file(s) valid" in ok.output

    # and a broken plan named by its dir is flagged, not skipped
    _write_plan(
        tmp_path / ".planners" / "plans",
        "002-bad",
        _VALID_PLAN.replace("status: active", "status: bogus").replace(
            "id: 1", "id: 2"
        ),
    )
    bad = runner.invoke(app, ["validate", ".planners/plans/002-bad"])
    assert bad.exit_code == 1


def test_validate_empty_container_fails_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pointing validate at a directory with no plan dirs (e.g. `.planners`
    # instead of `.planners/plans`) must FAIL — examining zero files is not a
    # vacuous pass. It names the empty directory so the mistaken target is visible.
    (tmp_path / ".planners" / "plans").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", ".planners"])
    assert result.exit_code == 1
    assert "no plans found under" in result.output


def test_validate_repo_root_discovers_plans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `validate .` from a checkout must discover the plans under .planners/plans —
    # not sweep the root for top-level NNN-slug dirs (there are none) and match zero.
    _write_plan(tmp_path / ".planners" / "plans", "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", "."])
    assert result.exit_code == 0, result.output
    assert "1 file(s) valid" in result.output


def test_validate_zero_files_fails_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A repo whose .planners/plans tree is empty: `validate .` matches zero files
    # and must exit non-zero (the vacuous-pass bug that green-lit unexamined repos).
    (tmp_path / ".planners" / "plans").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", "."])
    assert result.exit_code == 1
    assert "no plan files matched" in result.output or "no plans found" in result.output


def test_validate_allow_empty_downgrades_zero_match_to_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # --allow-empty restores warn-and-pass for callers that tolerate an empty set.
    (tmp_path / ".planners" / "plans").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", ".", "--allow-empty"])
    assert result.exit_code == 0, result.output
    assert "0 file(s)" in result.output


def test_add_no_commit_writes_conformant_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app, ["add", "my-feature", "--title", "My Feature", "--no-commit"]
    )
    assert result.exit_code == 0
    path = tmp_path / ".planners" / "plans" / "000-my-feature" / "plan.md"
    assert path.exists()
    meta = PlanMetadata.from_file(path)
    assert meta.id == 0
    assert meta.slug == "my-feature"
    assert meta.title == "My Feature"
    assert meta.validate() == []


def test_add_numbers_increment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_plan(
        tmp_path / ".planners" / "plans",
        "000-first",
        _VALID_PLAN.replace("id: 1", "id: 0").replace("slug: thing", "slug: first"),
    )
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["add", "second", "--no-commit"])
    assert (tmp_path / ".planners" / "plans" / "001-second" / "plan.md").exists()


def test_add_parent_creates_lettered_subplans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    plans = tmp_path / ".planners" / "plans"
    # umbrella first (000-umbrella), then two subplans under it
    assert runner.invoke(app, ["add", "umbrella", "--no-commit"]).exit_code == 0
    first = runner.invoke(app, ["add", "step-one", "--parent", "0", "--no-commit"])
    assert first.exit_code == 0, first.output
    path = plans / "000a-step-one" / "plan.md"
    assert path.exists()
    meta = PlanMetadata.from_file(path)
    assert (meta.id, meta.sub) == (0, "a")
    assert meta.validate() == []

    # the next subplan takes the next free letter
    runner.invoke(app, ["add", "step-two", "--parent", "0", "--no-commit"])
    assert (plans / "000b-step-two" / "plan.md").exists()

    # a top-level add is unaffected by subplans: it still gets the next NUMBER
    runner.invoke(app, ["add", "next-top", "--no-commit"])
    assert (plans / "001-next-top" / "plan.md").exists()


def test_add_parent_requires_existing_umbrella(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["add", "orphan", "--parent", "9", "--no-commit"])
    assert result.exit_code == 1
    assert "no umbrella plan 009" in result.output
    # no subplan directory was created for the missing umbrella
    assert not list((tmp_path / ".planners" / "plans").glob("009*"))


def test_add_parent_clean_error_when_letters_exhausted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An umbrella whose last subplan is 'z' has no next letter; --parent must
    # exit cleanly with a message, not a raw ord() TypeError traceback.
    monkeypatch.chdir(tmp_path)
    plans = tmp_path / ".planners" / "plans"
    assert runner.invoke(app, ["add", "umbrella", "--no-commit"]).exit_code == 0
    _write_plan(
        plans,
        "000z-last",
        "---\nid: 0\nslug: last\nsub: z\nstatus: active\n"
        "branch: feature/last\ncreated: 2026-06-07T12:00:00-07:00\n"
        "concluded:\npr:\n---\n\n# Last\n",
    )
    result = runner.invoke(app, ["add", "overflow", "--parent", "0", "--no-commit"])
    assert result.exit_code == 1
    assert "exhausted" in result.output
    assert not isinstance(result.exception, TypeError)


def test_add_refuses_existing_plan_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A plan dir already at the next number must not be clobbered: its name
    # holds the number even with no plan.md in it, so the new plan moves past it.
    taken = tmp_path / ".planners" / "plans" / "000-my-feature"
    taken.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["add", "my-feature", "--no-commit"])
    assert result.exit_code == 0, result.output
    assert list(taken.iterdir()) == []
    assert (tmp_path / ".planners" / "plans" / "001-my-feature" / "plan.md").exists()


def test_add_does_not_reuse_the_number_of_an_unparseable_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = tmp_path / ".planners" / "plans" / "004-broken" / "plan.md"
    broken.parent.mkdir(parents=True)
    broken.write_text("no frontmatter here\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["add", "next-thing", "--no-commit"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / ".planners" / "plans" / "005-next-thing").is_dir()


def test_add_rejects_unsafe_slug(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["add", "../evil", "--no-commit"]).exit_code == 1
    # the unsafe slug is rejected before any .planners/ directory is created
    assert not (tmp_path / ".planners").exists()


def test_add_commits_by_default_in_git_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["add", "feature-x", "--title", "Feature X"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / ".planners" / "plans" / "000-feature-x" / "plan.md").exists()
    assert (tmp_path / ".planners" / "README.md").exists()
    log = subprocess.run(
        ["git", "log", "--oneline"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "plan [add]: 000 - feature-x" in log


def test_index_updates_readme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["index", "."])
    assert result.exit_code == 0
    readme = (tmp_path / ".planners" / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# Plans\n")
    assert "plans/001-thing/plan.md" in readme
    # idempotent: a second run leaves the file byte-identical
    runner.invoke(app, ["index", "."])
    assert (tmp_path / ".planners" / "README.md").read_text(encoding="utf-8") == readme


@pytest.mark.parametrize("cols", [[], ["--cols", "all"]])
def test_index_without_plans_dir_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cols: list[str]
) -> None:
    # No .planners/ at all: there is nothing to index, so nothing is created.
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["index", ".", *cols])
    assert result.exit_code == 0, result.output
    assert "no .planners/plans/; nothing to index" in result.output
    assert not (tmp_path / ".planners").exists()


def test_index_without_plans_dir_leaves_other_planners_files_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # .planners/ can exist before any plan does (a committed config.toml, a
    # deferred plan in staging); the check is on plans/, not on .planners/.
    config = _write_file(tmp_path / ".planners" / "config.toml", "[remote]\n")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["index", "."])
    assert result.exit_code == 0, result.output
    assert "nothing to index" in result.output
    assert sorted((tmp_path / ".planners").iterdir()) == [config]


def test_index_with_empty_plans_dir_writes_empty_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # plans/ exists with no plan in it (every plan removed, say): the index is
    # still regenerated, as a title and an empty table.
    (tmp_path / ".planners" / "plans").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["index", "."])
    assert result.exit_code == 0, result.output
    assert "updated" in result.output
    readme = (tmp_path / ".planners" / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# Plans\n")
    assert "| # | Plan | Status | Concluded | PR |" in readme


def test_index_with_empty_plans_dir_drops_rows_of_removed_plans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    plan = _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    readme = tmp_path / ".planners" / "README.md"
    assert "plans/001-thing/plan.md" in readme.read_text(encoding="utf-8")

    plan.unlink()
    plan.parent.rmdir()
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    assert "001-thing" not in readme.read_text(encoding="utf-8")


def test_first_add_in_a_fresh_repo_still_commits_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `index` skips a repo with no plans/, but `add` writes the index itself,
    # so the first plan lands with its row in the same commit.
    root = tmp_path / "repo"
    root.mkdir()
    init_git(root)
    monkeypatch.chdir(root)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    assert not (root / ".planners").exists()

    result = runner.invoke(app, ["add", "feature-x", "--title", "Feature X"])
    assert result.exit_code == 0, result.output
    readme = (root / ".planners" / "README.md").read_text(encoding="utf-8")
    assert "plans/000-feature-x/plan.md" in readme
    committed = git_out(root, "show", "--name-only", "--format=", "HEAD").split()
    assert ".planners/README.md" in committed
    assert ".planners/plans/000-feature-x/plan.md" in committed
    assert git_out(root, "status", "--porcelain") == ""


def test_post_merge_index_hook_leaves_a_planless_repo_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A repo that carries the hooks before its first plan: after a clean merge
    # the post-merge hook runs its `index .`, which must not leave an untracked
    # .planners/README.md behind.
    (hook,) = (h for h in HOOKS if h.id == "planners-index")
    root = tmp_path / "repo"
    root.mkdir()
    init_git(root)
    _write_file(root / "a.txt", "a\n")
    commit_all(root, "base")
    git(root, "checkout", "-q", "-b", "side")
    _write_file(root / "b.txt", "b\n")
    commit_all(root, "side")
    git(root, "checkout", "-q", "main")
    git(root, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    monkeypatch.chdir(root)

    result = runner.invoke(app, list(hook.args))
    assert result.exit_code == 0, result.output
    assert git_out(root, "status", "--porcelain") == ""
    assert not (root / ".planners").exists()


def test_index_rejects_bad_cols(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", ".", "--cols", "weird"]).exit_code == 1


def test_validate_directory_ignores_stray_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    # stray content that must not be swept into validation:
    _write_file(plans / "notes.md", "scratch\n")  # stray file, not a plan dir
    _write_file(plans / "scratch" / "notes.md", "scratch\n")  # non-plan dir
    _write_file(plans / "002-wip" / "notes.md", "wip\n")  # plan dir, no plan.md
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", ".planners/plans"])
    assert result.exit_code == 0
    assert "1 file(s) valid" in result.output


def test_validate_explicit_non_plan_file_is_still_flagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The generated index lives at .planners/README.md; naming it (or any
    # non-plan file) directly still validates it, and it fails (no frontmatter).
    _write_file(tmp_path / ".planners" / "README.md", "# Plans\n\nnot a plan\n")
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["validate", ".planners/README.md"]).exit_code == 1


def test_index_ignores_stray_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    _write_file(plans / "scratch" / "notes.md", "# Notes\n")  # non-plan dir
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["index", "."])
    assert result.exit_code == 0
    readme = (tmp_path / ".planners" / "README.md").read_text(encoding="utf-8")
    assert "plans/001-thing/plan.md" in readme
    # the stray file is not rendered as a plan row
    assert "[# Notes]" not in readme


def test_add_commit_failure_exits_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No commit identity here, and git may not invent one: the commit-by-default
    # path must surface a clean Exit, not a raw CalledProcessError traceback.
    subprocess.run(
        ["git", "config", "user.useConfigOnly", "true"], cwd=tmp_path, check=True
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["add", "feature-x", "--title", "Feature X"])
    assert result.exit_code == 1
    assert not isinstance(result.exception, subprocess.CalledProcessError)
    # the plan file was still written before the failed commit
    assert (tmp_path / ".planners" / "plans" / "000-feature-x" / "plan.md").exists()


# --- _git: an unusable root is not reported as a missing git ------------------


def test_git_reports_a_vanished_root_rather_than_blaming_git(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing ``root`` must not masquerade as a missing git binary.

    Pinning the commit to ``root`` means ``cwd=root`` can fail on its own, and a
    directory that is not there raises the *same* ``FileNotFoundError`` as a git
    that is not installed. Without the ``is_dir`` split the user is told to
    install a git they already have.
    """
    with pytest.raises(typer.Exit) as exc_info:
        cli_mod._git(tmp_path / "gone", ["status"])

    assert exc_info.value.exit_code == 1
    err = capsys.readouterr().err
    assert "no longer a directory" in err
    assert "git not found on PATH" not in err


def test_git_turns_an_unusable_root_into_a_cli_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A non-``FileNotFoundError`` OSError on ``root`` is an error, not a traceback.

    A regular file as ``root`` makes ``cwd=root`` raise ``NotADirectoryError``;
    the docstring promises a clear CLI error in every failure mode, so it must
    not escape. (A ``chmod 000`` directory raises ``PermissionError`` the same
    way, but not for root, which a container or CI job may run as.)
    """
    not_a_dir = tmp_path / "not-a-dir"
    not_a_dir.write_text("", encoding="utf-8")
    with pytest.raises(typer.Exit) as exc_info:
        cli_mod._git(not_a_dir, ["status"])

    assert exc_info.value.exit_code == 1
    assert "cannot run git in" in capsys.readouterr().err


def test_git_still_blames_git_when_the_binary_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The original message survives for the case it was written for."""

    def missing(*_args, **_kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(cli_mod.proc, "run", missing)
    with pytest.raises(typer.Exit) as exc_info:
        cli_mod._git(tmp_path, ["status"])

    assert exc_info.value.exit_code == 1
    assert "git not found on PATH" in capsys.readouterr().err


# --- add --defer + finalize: collision-safe batch creation --------------------


def _staged_text(slug: str, created: str, title: str = "", body_extra: str = "") -> str:
    """An unnumbered staged-plan body with a chosen ``created`` (for ordering)."""
    return (
        "---\n"
        "id:\n"
        f"slug: {slug}\n"
        "status: draft\n"
        "branch:\n"
        f"created: {created}\n"
        "concluded:\n"
        "pr:\n"
        "---\n"
        "\n"
        f"# {title or slug}\n"
        f"{body_extra}"
    )


def test_add_defer_stages_unnumbered_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app, ["add", "my-feature", "--title", "My Feature", "--defer"]
    )
    assert result.exit_code == 0, result.output
    # staged under .planners/staging/<time>-<token>-my-feature, no number or commit
    staged = list((tmp_path / ".planners" / "staging").glob("*-my-feature/plan.md"))
    assert len(staged) == 1
    text = staged[0].read_text(encoding="utf-8")
    assert "\nid:\n" in text  # id left blank for finalize to assign
    assert "slug: my-feature" in text
    assert "# My Feature" in text
    # deferred creation never touches plans/ and never commits
    assert not list((tmp_path / ".planners" / "plans").glob("*"))


def test_add_defer_rejects_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["add", "x", "--defer", "--parent", "0"])
    assert result.exit_code == 1
    assert "--defer cannot be combined with --parent" in result.output


def test_finalize_orders_by_created_not_dirname(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two staged plans whose directory order (alphabetical) is the REVERSE of their
    # created order: finalize must number by created, so the older one gets 000.
    staging = tmp_path / ".planners" / "staging"
    _write_plan(
        staging, "aaaa-newer", _staged_text("newer", "2026-06-11T09:00:00-07:00")
    )
    _write_plan(
        staging, "zzzz-older", _staged_text("older", "2026-06-10T09:00:00-07:00")
    )
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["finalize", "--no-commit"])
    assert result.exit_code == 0, result.output
    plans = tmp_path / ".planners" / "plans"
    assert (plans / "000-older" / "plan.md").exists()
    assert (plans / "001-newer" / "plan.md").exists()
    assert PlanMetadata.from_file(plans / "000-older" / "plan.md").validate() == []
    # staging is drained (the root dir is removed) and the self-check reports OK
    assert not staging.exists()
    assert "self-check OK" in result.output


def test_finalize_orders_same_second_defers_by_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two defers in one clock second tie on `created`; the tie follows the order
    # they were staged in, not their random tokens, which here sort the reverse.
    monkeypatch.setattr(cli_mod, "_now", lambda: "2026-06-10T09:00:00-07:00")
    tokens = iter(["ffffffff", "00000000"])
    monkeypatch.setattr(cli_mod.secrets, "token_hex", lambda _n: next(tokens))
    monkeypatch.chdir(tmp_path)
    for slug in ("first", "second"):
        result = runner.invoke(app, ["add", slug, "--defer"])
        assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["finalize", "--no-commit"])
    assert result.exit_code == 0, result.output
    plans = tmp_path / ".planners" / "plans"
    assert sorted(p.name for p in plans.iterdir()) == ["000-first", "001-second"]


def test_finalize_assigns_next_numbers_after_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An existing 000 plan means the batch starts at 001.
    _write_plan(
        tmp_path / ".planners" / "plans",
        "000-existing",
        _VALID_PLAN.replace("id: 1", "id: 0").replace("slug: thing", "slug: existing"),
    )
    staging = tmp_path / ".planners" / "staging"
    _write_plan(
        staging, "tok-fresh", _staged_text("fresh", "2026-06-12T09:00:00-07:00")
    )
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["finalize", "--no-commit"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / ".planners" / "plans" / "001-fresh" / "plan.md").exists()


def test_finalize_commits_batch_atomically_and_self_check_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init_git(tmp_path)
    # Distinct created times so the number<->slug mapping is deterministic (the CLI
    # clock has second precision, which would tie two back-to-back `add --defer`s).
    staging = tmp_path / ".planners" / "staging"
    _write_plan(
        staging, "tok-alpha", _staged_text("alpha", "2026-06-10T09:00:00-07:00")
    )
    _write_plan(staging, "tok-beta", _staged_text("beta", "2026-06-11T09:00:00-07:00"))
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["finalize"])
    assert result.exit_code == 0, result.output
    assert "self-check OK" in result.output
    log = subprocess.run(
        ["git", "log", "--oneline"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    # the batch lands as ONE commit covering the assigned number range
    assert "plan [add]: 000-001 (2 plans)" in log
    assert log.count("plan [add]") == 1
    # a clean tree is part of the self-check; confirm directly too — scoped to the
    # plan files (the conftest's .gitconfig-empty is an unrelated untracked file).
    porcelain = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert [line for line in porcelain.splitlines() if ".planners" in line] == []


def test_finalize_single_plan_uses_add_slug_commit_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A one-plan batch keeps the familiar `plan [add]: NNN - slug` message.
    init_git(tmp_path)
    staging = tmp_path / ".planners" / "staging"
    _write_plan(staging, "tok-solo", _staged_text("solo", "2026-06-10T09:00:00-07:00"))
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["finalize"])
    assert result.exit_code == 0, result.output
    log = subprocess.run(
        ["git", "log", "--oneline"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "plan [add]: 000 - solo" in log


def test_finalize_preserves_drafted_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A body the creator drafted into the staged plan survives materialization.
    staging = tmp_path / ".planners" / "staging"
    body = "\n## Plan\n\nDo the thing carefully.\n"
    _write_plan(
        staging,
        "tok-drafted",
        _staged_text("drafted", "2026-06-12T09:00:00-07:00", body_extra=body),
    )
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["finalize", "--no-commit"]).exit_code == 0
    text = (tmp_path / ".planners" / "plans" / "000-drafted" / "plan.md").read_text(
        encoding="utf-8"
    )
    assert "## Plan" in text
    assert "Do the thing carefully." in text


def test_finalize_no_staged_plans_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["finalize"])
    assert result.exit_code == 1
    assert "no staged plans" in result.output


def test_finalize_duplicate_slug_kept_distinct_by_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two concurrent creators picking the same slug: finalize numbers them
    # distinctly (no clobber) and notes the duplicate.
    staging = tmp_path / ".planners" / "staging"
    _write_plan(staging, "tok1-dup", _staged_text("dup", "2026-06-10T09:00:00-07:00"))
    _write_plan(staging, "tok2-dup", _staged_text("dup", "2026-06-11T09:00:00-07:00"))
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["finalize", "--no-commit"])
    assert result.exit_code == 0, result.output
    plans = tmp_path / ".planners" / "plans"
    assert (plans / "000-dup" / "plan.md").exists()
    assert (plans / "001-dup" / "plan.md").exists()
    assert "duplicate slug" in result.output


def test_finalize_invalid_entry_aborts_before_materializing_any(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A corrupted staged plan (here, an unsafe slug) must abort the whole batch
    # before ANY plan is materialized — validation is hoisted ahead of all
    # filesystem mutation, so a valid earlier plan is never stranded materialized-
    # but-uncommitted. The valid "good" sorts first by created; the bad one second.
    staging = tmp_path / ".planners" / "staging"
    _write_plan(staging, "tok-good", _staged_text("good", "2026-06-10T09:00:00-07:00"))
    _write_plan(
        staging, "tok-bad", _staged_text("Bad-Slug", "2026-06-11T09:00:00-07:00")
    )
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["finalize", "--no-commit"])
    assert result.exit_code == 1
    assert "unsafe or missing slug" in result.output
    # Nothing materialized: the valid plan was NOT moved out of staging.
    plans = tmp_path / ".planners" / "plans"
    assert list(plans.glob("0*-*")) == []
    # Both staged plans remain intact under staging for the user to fix and re-run.
    assert (staging / "tok-good" / "plan.md").exists()
    assert (staging / "tok-bad" / "plan.md").exists()


def test_add_defer_then_finalize_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # End-to-end via the CLI: defer two, finalize, both materialize and validate.
    monkeypatch.chdir(tmp_path)
    assert (
        runner.invoke(app, ["add", "one", "--title", "One", "--defer"]).exit_code == 0
    )
    assert (
        runner.invoke(app, ["add", "two", "--title", "Two", "--defer"]).exit_code == 0
    )
    result = runner.invoke(app, ["finalize", "--no-commit"])
    assert result.exit_code == 0, result.output
    plans = tmp_path / ".planners" / "plans"
    materialized = sorted(p.name for p in plans.glob("0*-*"))
    # Both back-to-back defers may land in the same clock-second, so the
    # number<->slug order is not fixed; assert the set instead: two sequential
    # numbers across the two slugs, each valid.
    assert {n.split("-", 1)[0] for n in materialized} == {"000", "001"}
    assert {n.split("-", 1)[1] for n in materialized} == {"one", "two"}
    for d in materialized:
        assert PlanMetadata.from_file(plans / d / "plan.md").validate() == []
    # staging cleaned up
    assert not (tmp_path / ".planners" / "staging").exists()


# --- activate -----------------------------------------------------------------

_DRAFT_PLAN = (
    "---\nid: 5\nslug: my-thing\nstatus: draft\nbranch:\n"
    "created: 2026-06-07T12:00:00-07:00\nconcluded:\npr:\n---\n\n"
    "# My thing\n\n## Plan\n\nBody text that must survive verbatim.\n"
)


def test_activate_no_commit_flips_status_and_derives_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["activate", "005", "--no-commit"])
    assert result.exit_code == 0, result.output

    text = (tmp_path / ".planners" / "plans" / "005-my-thing" / "plan.md").read_text(
        encoding="utf-8"
    )
    assert "status: active" in text
    assert "branch: feature/005-my-thing" in text
    # The body is preserved verbatim — only the frontmatter is re-rendered.
    assert "Body text that must survive verbatim." in text
    assert "# My thing" in text
    # --no-commit refreshes nothing and commits nothing.
    assert not (tmp_path / ".planners" / "README.md").exists()


def test_activate_accepts_bare_and_padded_numbers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["activate", "5", "--no-commit"]).exit_code == 0


def test_activate_number_does_not_match_by_string_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `5` must not resolve to 050; matching is on the parsed number, not a prefix.
    _write_plan(
        tmp_path / ".planners" / "plans",
        "050-my-thing",
        _DRAFT_PLAN.replace("id: 5\n", "id: 50\n"),
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["activate", "5", "--no-commit"])
    assert result.exit_code == 1
    assert "no plan 005 found" in result.output


def test_activate_resolves_subplan_letter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "005-umbrella", _DRAFT_PLAN.replace("my-thing", "umbrella"))
    _write_plan(
        plans,
        "005a-step-one",
        _DRAFT_PLAN.replace("slug: my-thing", "slug: step-one\nsub: a"),
    )
    monkeypatch.chdir(tmp_path)

    assert runner.invoke(app, ["activate", "005a", "--no-commit"]).exit_code == 0
    # The umbrella is untouched: 005a and 005 are different plans.
    assert "status: draft" in (plans / "005-umbrella" / "plan.md").read_text(
        encoding="utf-8"
    )
    assert "status: active" in (plans / "005a-step-one" / "plan.md").read_text(
        encoding="utf-8"
    )


def test_activate_rejects_malformed_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["activate", "my-thing", "--no-commit"])
    assert result.exit_code == 1
    assert "not a plan reference" in result.output


def test_activate_explicit_branch_overrides_derived_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app, ["activate", "005", "--branch", "spike/other", "--no-commit"]
    )
    assert result.exit_code == 0, result.output
    text = (tmp_path / ".planners" / "plans" / "005-my-thing" / "plan.md").read_text(
        encoding="utf-8"
    )
    assert "branch: spike/other" in text


def test_activate_leaves_populated_branch_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(
        tmp_path / ".planners" / "plans",
        "005-my-thing",
        _DRAFT_PLAN.replace("branch:\n", "branch: feature/already-chosen\n"),
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app, ["activate", "005", "--branch", "feature/ignored", "--no-commit"]
    )
    assert result.exit_code == 0, result.output
    text = (tmp_path / ".planners" / "plans" / "005-my-thing" / "plan.md").read_text(
        encoding="utf-8"
    )
    assert "branch: feature/already-chosen" in text
    assert "feature/ignored" not in text


@pytest.mark.parametrize("parked", ["inactive", "blocked"])
def test_activate_reactivates_an_inactive_or_blocked_plan(
    parked: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A parked plan may be revisited, and a blocked one resumes when the wait is
    # over; the convention says so explicitly.
    _write_plan(
        tmp_path / ".planners" / "plans",
        "005-my-thing",
        _DRAFT_PLAN.replace("status: draft", f"status: {parked}"),
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["activate", "005", "--no-commit"])
    assert result.exit_code == 0, result.output
    assert "status: active" in (
        tmp_path / ".planners" / "plans" / "005-my-thing" / "plan.md"
    ).read_text(encoding="utf-8")


@pytest.mark.parametrize("closed", ["done", "retired"])
def test_activate_refuses_a_closed_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed: str
) -> None:
    original = _DRAFT_PLAN.replace("status: draft", f"status: {closed}").replace(
        "concluded:\n", "concluded: 2026-06-08T12:00:00-07:00\n"
    )
    path = _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", original)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["activate", "005", "--no-commit"])
    assert result.exit_code == 1
    assert "it is closed" in result.output
    # A refusal leaves the plan byte-for-byte untouched.
    assert path.read_text(encoding="utf-8") == original


def test_activate_on_already_active_plan_is_a_noop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = _DRAFT_PLAN.replace("status: draft", "status: active").replace(
        "branch:\n", "branch: feature/my-thing\n"
    )
    path = _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", original)
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")

    result = runner.invoke(app, ["activate", "005"])
    assert result.exit_code == 0, result.output
    assert "already active" in result.output
    # Nothing rewritten and — crucially — no empty commit attempted.
    assert path.read_text(encoding="utf-8") == original
    assert "plan [activate]" not in git_out(tmp_path, "log", "--oneline")


def test_activate_warns_when_branch_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A filled branch: is never overwritten; silence left a session believing the
    # flag had taken, then hand-editing the field into a second activate commit.
    original = _DRAFT_PLAN.replace("branch:\n", "branch: feature/my-thing\n")
    path = _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", original)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app, ["activate", "005", "--branch", "spike/other", "--no-commit"]
    )
    assert result.exit_code == 0, result.output
    assert "--branch spike/other is ignored" in result.output
    assert "branch: feature/my-thing\n" in path.read_text(encoding="utf-8")

    # The same name as the recorded one is no conflict, and says nothing.
    again = runner.invoke(
        app, ["activate", "005", "--branch", "feature/my-thing", "--no-commit"]
    )
    assert "is ignored" not in again.output


def test_activate_commits_by_default_with_slug_subject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")

    result = runner.invoke(app, ["activate", "005"])
    assert result.exit_code == 0, result.output
    # The subject names the slug, not the title ("My thing").
    assert "plan [activate]: 005 - my-thing" in git_out(tmp_path, "log", "--oneline")
    # The index was refreshed and committed alongside the plan.
    readme = (tmp_path / ".planners" / "README.md").read_text(encoding="utf-8")
    assert "active" in readme
    assert (
        subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        == ""
    )


def _count_detects(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Record each mainline detection from here on; the list fills as they run."""
    detect = cli_mod.base_mod.detect
    calls: list[Path] = []

    def counting(root: Path) -> cli_mod.base_mod.Mainline:
        calls.append(root)
        return detect(root)

    monkeypatch.setattr(cli_mod.base_mod, "detect", counting)
    return calls


def test_activate_detects_the_mainline_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The guard and the activation entry share one detection, and the line after
    # the commit reads the branch alone.
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")
    calls = _count_detects(monkeypatch)
    result = runner.invoke(app, ["activate", "005"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert "committed the activation on main" in result.output
    assert "  - Base: `main` at `" in (
        tmp_path / ".planners" / "plans" / "005-my-thing" / "plan.md"
    ).read_text(encoding="utf-8")


@pytest.mark.parametrize("flag", ["--no-commit", "--allow-branch"])
def test_activate_detects_nothing_when_nothing_reads_it(
    flag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An active plan gaining its branch writes no activation entry, and with
    # either flag there is no guard to run, so no detection either.
    path = _write_plan(
        tmp_path / ".planners" / "plans",
        "005-my-thing",
        _DRAFT_PLAN.replace("status: draft", "status: active"),
    )
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")
    calls = _count_detects(monkeypatch)
    result = runner.invoke(app, ["activate", "005", flag])
    assert result.exit_code == 0, result.output
    assert calls == []
    assert "branch: feature/005-my-thing" in path.read_text(encoding="utf-8")


def test_activate_fills_an_empty_branch_on_an_already_active_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The no-op fires only when nothing would change — an empty branch: changes.

    Narrowing the condition to `already_active` alone would leave such a plan
    permanently unbranched, which is exactly the field activate exists to fill.
    """
    path = _write_plan(
        tmp_path / ".planners" / "plans",
        "005-my-thing",
        _DRAFT_PLAN.replace("status: draft", "status: active"),
    )
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["activate", "005", "--no-commit"])
    assert result.exit_code == 0, result.output
    assert "nothing to do" not in result.output
    assert "branch: feature/005-my-thing" in path.read_text(encoding="utf-8")


def test_activate_commits_an_explicit_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--branch travels the committing path, not just the --no-commit one."""
    path = _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")

    result = runner.invoke(app, ["activate", "005", "--branch", "spike/other"])
    assert result.exit_code == 0, result.output
    # The chosen branch lands in the file, not the derived feature/<NNN>-<slug>.
    assert "branch: spike/other" in path.read_text(encoding="utf-8")
    assert "feature/005-my-thing" not in path.read_text(encoding="utf-8")
    # The subject still names the slug, and the index was refreshed alongside it.
    assert "plan [activate]: 005 - my-thing" in git_out(tmp_path, "log", "--oneline")
    assert "active" in (tmp_path / ".planners" / "README.md").read_text(
        encoding="utf-8"
    )


# --- activate: the standard Log entry -----------------------------------------


def _plan_text(tmp_path: Path) -> str:
    return (tmp_path / ".planners" / "plans" / "005-my-thing" / "plan.md").read_text(
        encoding="utf-8"
    )


def test_activate_appends_the_activation_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(
        tmp_path / ".planners" / "plans",
        "005-my-thing",
        _DRAFT_PLAN + "\n## Handoff\n\nWhere to pick up.\n",
    )
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")
    branch, before = (
        subprocess.run(
            ["git", "rev-parse", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        for args in (["--abbrev-ref", "HEAD"], ["--short", "HEAD"])
    )

    result = runner.invoke(app, ["activate", "005"])
    assert result.exit_code == 0, result.output

    text = _plan_text(tmp_path)
    # The Log is created ahead of the Handoff, and holds one generated entry.
    assert text.index("## Log") < text.index("## Handoff")
    assert text.count("— Activated.") == 1
    assert "  - Branch: `feature/005-my-thing`\n" in text
    # The base is the commit the activation sits on: HEAD before it was made.
    assert f"  - Base: `{branch}` at `{before}`\n" in text
    assert "  - Worktree: `.worktrees/005-my-thing`\n" in text
    assert "  - PR: pending\n" in text
    assert "Body text that must survive verbatim." in text


def test_activate_records_a_chosen_worktree_or_the_main_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "005-my-thing", _DRAFT_PLAN)
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app, ["activate", "005", "--worktree", "trees/mine", "--no-commit"]
    )
    assert result.exit_code == 0, result.output
    assert "  - Worktree: `trees/mine`\n" in _plan_text(tmp_path)

    _write_plan(plans, "005-my-thing", _DRAFT_PLAN)
    result = runner.invoke(app, ["activate", "005", "--no-worktree", "--no-commit"])
    assert result.exit_code == 0, result.output
    text = _plan_text(tmp_path)
    assert "  - Worktree: none (main checkout)\n" in text
    # A repository with no commits has a branch but no commit to name.
    assert "  - Base: `main` (no commits yet)\n" in text


@pytest.mark.parametrize(
    "args",
    [
        ["--worktree", "/home/someone/repo/.worktrees/x"],
        ["--worktree", "~/x"],
        ["--worktree", "x", "--no-worktree"],
    ],
)
def test_activate_refuses_a_worktree_it_cannot_record(
    args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["activate", "005", *args, "--no-commit"])
    assert result.exit_code == 1
    # A refusal leaves the plan byte-for-byte untouched.
    assert path.read_text(encoding="utf-8") == _DRAFT_PLAN


def test_activate_writes_no_second_entry_when_only_the_branch_is_filled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(
        tmp_path / ".planners" / "plans",
        "005-my-thing",
        _DRAFT_PLAN.replace("status: draft", "status: active"),
    )
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["activate", "005", "--no-commit"]).exit_code == 0
    assert "Activated." not in _plan_text(tmp_path)


def test_activate_returns_an_implemented_plan_on_its_feature_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(
        tmp_path / ".planners" / "plans",
        "005-my-thing",
        _DRAFT_PLAN.replace("status: draft", "status: implemented").replace(
            "branch:\n", "branch: feature/my-thing\n"
        ),
    )
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")
    subprocess.run(["git", "checkout", "-qb", "feature/my-thing"], cwd=tmp_path)

    # Review sent it back: the return is made where the work is, unguarded.
    result = runner.invoke(app, ["activate", "005"])
    assert result.exit_code == 0, result.output
    text = _plan_text(tmp_path)
    assert "status: active" in text
    assert "— Reactivated" in text
    assert "Activated." not in text
    assert "committed the activation on feature/my-thing" in result.output
    # One reactivation covers the round, and the command says so.
    assert "plan 005 is active for a review round" in result.output
    assert "run `planners implemented 005` when the reviewer says" in result.output


def test_a_first_activation_prints_no_review_round_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")
    result = runner.invoke(app, ["activate", "005"])
    assert result.exit_code == 0, result.output
    assert "review round" not in result.output


@pytest.mark.parametrize("status", ["active", "implemented"])
def test_activate_warns_that_a_worktree_flag_is_not_recorded(
    status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(
        tmp_path / ".planners" / "plans",
        "005-my-thing",
        _DRAFT_PLAN.replace("status: draft", f"status: {status}"),
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app, ["activate", "005", "--worktree", "trees/mine", "--no-commit"]
    )
    assert result.exit_code == 0, result.output
    assert "--worktree and --no-worktree are not recorded" in result.output
    assert "trees/mine" not in _plan_text(tmp_path)


def test_activate_still_guards_a_draft_on_a_feature_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    commit_all(tmp_path, "initial commit")
    subprocess.run(["git", "checkout", "-qb", "feature/my-thing"], cwd=tmp_path)

    result = runner.invoke(app, ["activate", "005"])
    assert result.exit_code == 1
    assert path.read_text(encoding="utf-8") == _DRAFT_PLAN


# --- validate: the index must agree with the frontmatter it is generated from --


def test_validate_flags_an_index_that_disagrees_with_the_frontmatter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    # the index is fresh, so validate passes
    assert runner.invoke(app, ["validate", "."]).exit_code == 0

    # now the index says something the frontmatter does not — the state a merge
    # leaves behind (merge=union can duplicate a row), and the state a plan edited
    # without reindexing leaves behind.
    index = tmp_path / ".planners" / "README.md"
    index.write_text(index.read_text(encoding="utf-8") + "| 099 | stray |\n", "utf-8")

    result = runner.invoke(app, ["validate", "."])
    assert result.exit_code == 1
    assert "stale" in result.output
    assert "planners index ." in result.output


def test_index_links_an_open_plan_s_branch_on_a_github_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _write_plan(tmp_path / ".planners" / "plans", "001-thing", _VALID_PLAN)
    index = tmp_path / ".planners" / "README.md"
    # No origin: no link, and validate agrees with the index as written
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    assert "[branch]" not in index.read_text(encoding="utf-8")
    assert runner.invoke(app, ["validate", "."]).exit_code == 0
    # The same repo once origin is on GitHub: the unlinked index is stale
    git(tmp_path, "remote", "add", "origin", "git@github.com:Owner/Repo.git")
    assert runner.invoke(app, ["validate", "."]).exit_code == 1
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    link = (
        "[branch](https://github.com/owner/repo/blob/feature/thing/"
        ".planners/plans/001-thing/plan.md)"
    )
    assert link in index.read_text(encoding="utf-8")
    assert runner.invoke(app, ["validate", "."]).exit_code == 0
    # Another clone's HTTPS remote, as a CI checkout sets it, reads it current
    git(tmp_path, "remote", "set-url", "origin", "https://github.com/owner/repo")
    assert runner.invoke(app, ["validate", "."]).exit_code == 0


def test_validate_checks_the_index_when_handed_a_single_plan_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # How the pre-commit hook calls it: pre-commit passes the matched *filenames*,
    # never a repo root, so a check that only fired for a directory argument would
    # never fire where it matters most.
    plans = tmp_path / ".planners" / "plans"
    plan = _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    index = tmp_path / ".planners" / "README.md"
    index.write_text("# Plans\n\nnot what the frontmatter says\n", encoding="utf-8")

    result = runner.invoke(app, ["validate", str(plan)])
    assert result.exit_code == 1
    assert "stale" in result.output


def test_validate_no_index_skips_the_stale_check_but_keeps_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A caller validating plans in a repo it does not maintain wants the
    # frontmatter gate without that repo's index hygiene.
    plans = tmp_path / ".planners" / "plans"
    plan = _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    index = tmp_path / ".planners" / "README.md"
    index.write_text("# Plans\n\nnot what the frontmatter says\n", encoding="utf-8")

    # control: without the flag the same tree fails on the index
    assert runner.invoke(app, ["validate", str(plans)]).exit_code == 1

    result = runner.invoke(app, ["validate", "--no-index", str(plans)])
    assert result.exit_code == 0, result.output
    assert "stale" not in result.output

    # the frontmatter gate itself is untouched
    plan.write_text(
        plan.read_text(encoding="utf-8").replace("id: 1", "id: 9"), encoding="utf-8"
    )
    result = runner.invoke(app, ["validate", "--no-index", str(plans)])
    assert result.exit_code == 1
    assert "id 9 != directory prefix 1" in result.output


def test_validate_does_not_invent_a_missing_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Absence is `install`/`add`'s business, not validate's: a checkout that has
    # never generated an index must not be failed for it.
    _write_plan(tmp_path / ".planners" / "plans", "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert not (tmp_path / ".planners" / "README.md").exists()
    assert runner.invoke(app, ["validate", "."]).exit_code == 0


def test_validate_does_not_check_a_plan_outside_the_layout_against_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A plan under some other `plans/` directory, beside a .planners index that
    # was never rendered from it. Matching on `plans` alone would attribute the
    # file to that index and report the index stale.
    plan = _write_plan(tmp_path / "archive" / "plans", "001-thing", _VALID_PLAN)
    (tmp_path / ".planners" / "plans").mkdir(parents=True)
    (tmp_path / ".planners" / "README.md").write_text(
        "# Plans\n\n| 001 | a row the tree does not have |\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", str(plan)])
    assert result.exit_code == 0, result.output


def test_validate_survives_a_plan_file_with_no_room_for_a_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A path too shallow to hold the .planners/plans/<dir>/ shape must read as
    # "not our layout", not index past the end of its parents.
    (tmp_path / "plan.md").write_text(_VALID_PLAN, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", "plan.md"])
    assert result.exit_code == 0, result.output


def test_validate_accepts_an_index_generated_with_cols_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `index --cols all` is a first-class documented option, so a wide index is a
    # legitimate tracked state. Comparing only against the curated rendering
    # reported such a repo stale on every commit, with no edit able to fix it —
    # the pre-commit hook would have blocked the repo outright.
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", ".", "--cols", "all"]).exit_code == 0
    index = (tmp_path / ".planners" / "README.md").read_text(encoding="utf-8")
    assert "Branch" in index  # the wide header, not the curated one

    result = runner.invoke(app, ["validate", "."])
    assert result.exit_code == 0, result.output


def test_validate_warns_once_per_bad_plan_not_once_per_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The stale check re-parses every plan in the repo, so testing it once per
    # matched FILE (dedup after the filter) both made `validate .` quadratic in
    # the plan count and repeated _collect_metas's skip-warning per file — one
    # malformed plan read as many.
    plans = tmp_path / ".planners" / "plans"
    for name in ("001-thing", "002-thing", "003-thing"):
        _write_plan(plans, name, _VALID_PLAN.replace("id: 1", f"id: {name[2]}"))
    _write_plan(plans, "004-bad", "not a plan at all\n")
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["index", "."])

    result = runner.invoke(app, ["validate", "."])
    assert result.exit_code == 1
    assert result.output.count("warning: skipping") == 1


def test_validate_summarizes_a_stale_index_only_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every other failure path ends in a summary line; a stale-index-only run
    # exited 1 with none, leaving the exit code as the only signal.
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    index = tmp_path / ".planners" / "README.md"
    index.write_text(index.read_text(encoding="utf-8") + "| 099 | stray |\n", "utf-8")

    result = runner.invoke(app, ["validate", "."])
    assert result.exit_code == 1
    assert "1 stale index file(s)" in result.output


def test_validate_with_no_argument_checks_the_current_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A missing argument used to be a usage error (exit 2), which in a chained
    # command reads as the check having run.
    _write_plan(tmp_path / ".planners" / "plans", "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    ok = runner.invoke(app, ["validate"])
    assert ok.exit_code == 0, ok.output
    assert "1 file(s) valid" in ok.output

    _write_plan(
        tmp_path / ".planners" / "plans",
        "001-thing",
        _VALID_PLAN.replace("status: active", "status: bogus"),
    )
    bad = runner.invoke(app, ["validate"])
    assert bad.exit_code == 1
    assert "invalid status" in bad.output


def test_validate_with_no_argument_still_fails_on_an_empty_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate"])
    assert result.exit_code == 1
    assert "no plan files matched" in result.output


def test_validate_json_reports_records_as_written(tmp_path: Path) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    closed = (
        "---\nid: 2\nslug: done-thing\nstatus: done\nbranch: null\n"
        "created: 2026-06-07T12:00:00-07:00\nconcluded: 2026-06-08T09:00:00-07:00\n"
        "pr: null\n---\n\n# Done thing\n"
    )
    _write_plan(plans, "002-done-thing", closed)

    result = runner.invoke(app, ["validate", "--json", str(plans)])
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["ok"] is True
    assert document["subplan_errors"] == []
    assert document["stale_index"] == []
    first, second = document["plans"]
    assert first["path"] == str(plans / "001-thing" / "plan.md")
    assert first["errors"] == []
    assert first["plan"] == {
        "id": 1,
        "slug": "thing",
        "sub": "",
        "status": "active",
        "branch": "feature/thing",
        "created": "2026-06-07T12:00:00-07:00",
        "concluded": "",
        "pr": "",
        "title": "Thing",
    }
    # empty (pending) and null (closed, N/A) stay distinct
    assert second["plan"]["branch"] is None
    assert second["plan"]["pr"] is None


def test_validate_json_keeps_the_record_of_a_plan_that_breaks_a_rule(
    tmp_path: Path,
) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN.replace("pr:", "pr: none"))
    _write_plan(plans, "002-broken", "no frontmatter here\n")

    result = runner.invoke(app, ["validate", "--json", str(plans)])
    assert result.exit_code == 1
    document = json.loads(result.stdout)
    assert document["ok"] is False
    invalid, unparsed = document["plans"]
    assert invalid["plan"]["pr"] == "none"
    assert invalid["errors"] == ["pr is the literal string 'none'; use empty or null"]
    assert unparsed["plan"] is None
    assert unparsed["errors"] == ["missing YAML frontmatter"]
    # the violations live in the document, not on stderr
    assert "use empty or null" not in result.stderr


def test_validate_json_reports_a_stale_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    index = tmp_path / ".planners" / "README.md"
    index.write_text("# Plans\n\nnot what the frontmatter says\n", encoding="utf-8")

    result = runner.invoke(app, ["validate", "--json", "."])
    assert result.exit_code == 1
    document = json.loads(result.stdout)
    assert document["ok"] is False
    assert document["plans"][0]["errors"] == []
    assert len(document["stale_index"]) == 1
    assert document["stale_index"][0].endswith(".planners/README.md")


@pytest.mark.parametrize(("flags", "code"), [([], 1), (["--allow-empty"], 0)])
def test_validate_json_on_an_empty_match(
    flags: list[str], code: int, tmp_path: Path
) -> None:
    (tmp_path / ".planners" / "plans").mkdir(parents=True)
    result = runner.invoke(app, ["validate", "--json", *flags, str(tmp_path)])
    assert result.exit_code == code
    document = json.loads(result.stdout)
    assert document["plans"] == []
    assert document["ok"] is (code == 0)


def test_activate_names_the_branch_recorded_and_the_branch_committed_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The old single line, "activated <plan> on <branch>", named the recorded
    # branch in the place a reader expects the branch committed on.
    init_git(tmp_path)
    subprocess.run(["git", "checkout", "-qb", "main"], cwd=tmp_path, check=True)
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    commit_all(tmp_path, "initial commit")
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["activate", "005"])
    assert result.exit_code == 0, result.output
    assert "recorded branch feature/005-my-thing" in result.output
    assert "committed the activation on main" in result.output
    assert " on feature/005-my-thing" not in result.output


def test_activate_no_commit_claims_no_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["activate", "005", "--no-commit"])
    assert result.exit_code == 0, result.output
    assert "recorded branch feature/005-my-thing" in result.output
    assert "committed" not in result.output


def test_activate_on_a_detached_head_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init_git(tmp_path)
    _write_plan(tmp_path / ".planners" / "plans", "005-my-thing", _DRAFT_PLAN)
    commit_all(tmp_path, "initial commit")
    subprocess.run(["git", "checkout", "-q", "--detach"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["activate", "005", "--allow-branch"])
    assert result.exit_code == 0, result.output
    assert "committed the activation on a detached HEAD" in result.output


def test_finalize_refuses_an_invalid_created_before_moving_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init_git(tmp_path)
    staging = tmp_path / ".planners" / "staging"
    _write_plan(staging, "tok-a", _staged_text("alpha", "not-a-date"))
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["finalize", "--no-commit"])
    assert result.exit_code == 1
    assert "staged plan 'tok-a' is not valid" in result.output
    assert "not ISO-8601" in result.output
    # Still staged, so fixing it and re-running finds it.
    assert (staging / "tok-a" / "plan.md").exists()
    assert not (tmp_path / ".planners" / "plans" / "000-alpha").exists()


def test_validate_json_reports_a_missing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["validate", "missing.md", "--json"])
    assert result.exit_code == 1
    doc = json.loads(result.stdout)
    assert doc["ok"] is False
    assert doc["plans"][0]["plan"] is None
    assert "No such file" in doc["plans"][0]["errors"][0]


# --- index column set ----------------------------------------------------------


def test_a_wide_index_stays_wide_through_a_lifecycle_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `validate` accepts a wide index as a tracked state, so the commands that
    # refresh the index must not narrow it back to the curated columns.
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    init_git(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", ".", "--cols", "all"]).exit_code == 0
    commit_all(tmp_path, "initial commit")
    index = tmp_path / ".planners" / "README.md"

    result = runner.invoke(app, ["block", "1"])
    assert result.exit_code == 0, result.output
    text = index.read_text(encoding="utf-8")
    assert "| # | Plan | Status | Branch | Created | Concluded | PR |" in text
    assert "| blocked | feature/thing |" in text

    # The hook's bare `index .` keeps it as well; only --cols changes the set.
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    assert index.read_text(encoding="utf-8") == text
    assert runner.invoke(app, ["index", ".", "--cols", "curated"]).exit_code == 0
    assert "| Branch |" not in index.read_text(encoding="utf-8")
    assert runner.invoke(app, ["validate", "."]).exit_code == 0


# --- add: numbers and letters held by directory name ---------------------------


def test_add_sibling_skips_a_letter_whose_plan_does_not_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 000a's frontmatter is broken, so it is skipped when plans are parsed. Its
    # directory still holds the letter, and the next sibling must not take it.
    plans = tmp_path / ".planners" / "plans"
    umbrella = _VALID_PLAN.replace("id: 1", "id: 0").replace("slug: thing", "slug: umb")
    _write_plan(plans, "000-umb", umbrella)
    _write_plan(plans, "000a-one", "---\nid: 0\nsub: a\nstatus: wip\n---\n\n# One\n")
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(app, ["add", "two", "--parent", "0", "--no-commit"])
    assert result.exit_code == 0, result.output
    assert (plans / "000b-two" / "plan.md").is_file()
    assert not (plans / "000a-two").exists()


def test_add_sibling_of_a_missing_umbrella_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["add", "two", "--parent", "0", "--no-commit"])
    assert result.exit_code == 1
    assert "no umbrella plan 000" in result.output
    # An empty plans/ would make the next `index` write an index of nothing.
    assert not (tmp_path / ".planners").exists()


# --- a plan file that is not text ----------------------------------------------


@pytest.mark.parametrize(
    "args",
    [["validate", "."], ["index", "."], ["block", "1", "--no-commit"]],
    ids=" ".join,
)
def test_a_plan_that_is_not_utf8_is_reported_not_raised(
    args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    plan = _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    plan.write_bytes(plan.read_bytes() + b"\xff\xfe\n")

    result = runner.invoke(app, args)
    assert not isinstance(result.exception, UnicodeDecodeError), result.output
    assert "cannot be read" in result.output


# --- validate: the index check, however the plan is named ----------------------


@pytest.mark.parametrize(
    ("cwd", "target"),
    [
        (".planners/plans", "."),
        (".planners/plans", "001-thing/plan.md"),
        (".planners", "plans"),
    ],
)
def test_validate_finds_a_stale_index_from_inside_the_plans_tree(
    cwd: str, target: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = tmp_path / ".planners" / "plans"
    _write_plan(plans, "001-thing", _VALID_PLAN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["index", "."]).exit_code == 0
    index = tmp_path / ".planners" / "README.md"
    index.write_text("# Plans\n\nnot what the frontmatter says\n", encoding="utf-8")

    monkeypatch.chdir(tmp_path / cwd)
    result = runner.invoke(app, ["validate", target])
    assert result.exit_code == 1
    assert "stale" in result.output

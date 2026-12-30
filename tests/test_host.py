"""The pkgskills host declaration, and the repo wiring planners layers on it."""

import subprocess
from pathlib import Path

import pytest
from pkgskills import Frontmatter, precommit, split_frontmatter
from pkgskills.testing import (
    Sandbox,
    assert_prompt_commands,
    assert_spec_conformant,
    sandbox,
)
from typer.testing import CliRunner

from planners.cli import app
from planners.host import HOST, SKILL_NAMES

pytestmark = pytest.mark.no_repo

runner = CliRunner()


@pytest.fixture
def box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Sandbox:
    """A pinned home and a real repo, with pre-commit's shell-outs unreachable.

    Hook registration shells out; making every such call a missing binary keeps
    the tests deterministic and off the developer's machine state.
    """

    def missing(*args: object, **kwargs: object) -> object:
        raise FileNotFoundError

    monkeypatch.setattr(precommit, "run", missing)
    pinned = sandbox(tmp_path, monkeypatch)
    # The sandbox's `.git` is an empty marker, which the CLI does not count.
    subprocess.run(["git", "init", "-q"], cwd=pinned.repo, check=True)
    return pinned


def test_host_skills_follow_the_agent_skills_spec() -> None:
    assert_spec_conformant(HOST)


def test_prompts_name_only_commands_the_cli_has() -> None:
    assert_prompt_commands(HOST, app)


def test_bare_skill_lists_the_lifecycle_bodies_in_order() -> None:
    result = runner.invoke(app, ["skill"])
    assert result.exit_code == 0, result.output
    assert result.output.split() == list(SKILL_NAMES)


def test_orchestrated_run_guidance_prints_as_a_doc_not_with_implement() -> None:
    doc = runner.invoke(app, ["doc", "orchestrated-run"])
    assert doc.exit_code == 0, doc.output
    assert doc.output.startswith("# An orchestrated run\n")
    assert "{cli}" not in doc.output

    implement = runner.invoke(app, ["skill", "implement"])
    assert implement.exit_code == 0, implement.output
    assert "An orchestrated run" not in implement.output
    assert "doc orchestrated-run" in implement.output


def test_install_local_writes_stub_rule_hooks_and_merge_attribute(
    box: Sandbox,
) -> None:
    result = runner.invoke(app, ["install", "--local"])
    assert result.exit_code == 0, result.output
    repo = box.repo
    assert (repo / ".claude/skills/planners/SKILL.md").is_file()
    rule = (repo / ".claude/rules/planners.md").read_text(encoding="utf-8")
    assert "`uv run planners validate`" in rule
    assert (repo / ".gitattributes").read_text(
        encoding="utf-8"
    ) == ".planners/README.md merge=union\n"

    config = (repo / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    validate, index = config.split("- id: planners-index")
    assert "entry: uv run planners validate" in validate
    assert "files: '^\\.planners/plans/[^/]+/plan\\.md$'" in validate
    assert "pass_filenames" not in validate
    assert "stages: [pre-commit]" in validate
    assert "entry: uv run planners index . --after-merge\n" in index
    assert "stages: [post-merge]" in index
    assert "always_run: true" in index
    assert "pass_filenames: false" in index
    assert "wrote planners-validate" in result.output
    assert "post-merge hook: unavailable" in result.output


@pytest.mark.parametrize(
    ("flags", "mode"),
    [(["--global"], "global"), (["--local"], "local"), ([], "global")],
    ids=["global", "local", "no-flag"],
)
def test_install_scope_flags_write_to_their_scope(
    box: Sandbox, flags: list[str], mode: str
) -> None:
    """A provisioning script passes these, and 0.6.x once dropped `--global`."""
    result = runner.invoke(app, ["install", *flags])
    assert result.exit_code == 0, result.output

    written, untouched = (
        (box.home, box.repo) if mode == "global" else (box.repo, box.home)
    )
    rule = (written / ".claude/rules/planners.md").read_text(encoding="utf-8")
    command = "planners validate" if mode == "global" else "uv run planners validate"
    assert f"`{command}`" in rule
    assert (written / ".claude/skills/planners/SKILL.md").is_file()
    assert (written / ".agents/skills/planners/SKILL.md").is_file()
    assert not (untouched / ".claude/rules/planners.md").exists()
    assert not (untouched / ".claude/skills/planners/SKILL.md").exists()
    assert not (untouched / ".agents/skills/planners/SKILL.md").exists()


@pytest.mark.parametrize(
    ("flags", "mode"),
    [(["--global"], "global"), (["--local"], "local")],
    ids=["global", "local"],
)
def test_install_scope_flags_are_accepted_with_check(
    box: Sandbox, flags: list[str], mode: str
) -> None:
    assert runner.invoke(app, ["install", *flags]).exit_code == 0
    checked = runner.invoke(app, ["install", *flags, "--check"])
    assert checked.exit_code == 0, checked.output
    assert f"ok      {mode}" in checked.output


def test_flagless_check_finds_a_flagless_install(box: Sandbox) -> None:
    assert runner.invoke(app, ["install"]).exit_code == 0
    checked = runner.invoke(app, ["install", "--check"])
    assert checked.exit_code == 0, checked.output
    assert "ok      global" in checked.output
    assert "ok      local" not in checked.output


def test_printed_bodies_render_the_installed_mode(box: Sandbox) -> None:
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    skill = runner.invoke(app, ["skill", "add"])
    assert skill.exit_code == 0
    assert "uv run planners add" in skill.output
    rule = runner.invoke(app, ["rule", "planners"])
    assert rule.exit_code == 0
    assert "uv run planners index ." in rule.output


def test_reinstall_keeps_an_existing_hook_entry(box: Sandbox) -> None:
    config = box.repo / ".pre-commit-config.yaml"
    config.write_text(
        "repos:\n  - repo: local\n    hooks:\n      - id: planners-validate\n"
        "        name: custom\n        entry: uv run planners validate\n"
        "        language: system\n",
        encoding="utf-8",
    )
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    text = config.read_text(encoding="utf-8")
    assert text.count("planners-validate") == 1
    assert "name: custom" in text
    assert "planners-index" in text


_INDEX_HOOK = (
    "repos:\n  - repo: local\n    hooks:\n      - id: planners-index\n"
    "        name: regenerate plan index after merge\n        entry: {entry}\n"
    "        language: system\n        stages: [post-merge]\n"
)


def test_install_gives_an_earlier_index_entry_the_after_merge_option(
    box: Sandbox,
) -> None:
    # An entry a release before the option wrote: present, so `wire` leaves it.
    config = box.repo / ".pre-commit-config.yaml"
    config.write_text(
        _INDEX_HOOK.format(entry="uv run planners index ."), encoding="utf-8"
    )
    checked = runner.invoke(app, ["install", "--local", "--check"])
    assert "outdated" in checked.output
    assert "runs without --after-merge" in checked.output

    result = runner.invoke(app, ["install", "--local"])
    assert result.exit_code == 0, result.output
    assert "updated planners-index in .pre-commit-config.yaml" in result.output
    text = config.read_text(encoding="utf-8")
    assert "entry: uv run planners index . --after-merge\n" in text
    assert text.count("planners-index") == 1

    again = runner.invoke(app, ["install", "--local"])
    assert "updated planners-index" not in again.output
    assert config.read_text(encoding="utf-8") == text
    checked = runner.invoke(app, ["install", "--local", "--check"])
    assert "outdated" not in checked.output


def test_install_leaves_an_index_entry_someone_changed(box: Sandbox) -> None:
    config = box.repo / ".pre-commit-config.yaml"
    custom = _INDEX_HOOK.format(entry="uv run planners index . --cols all")
    config.write_text(custom, encoding="utf-8")
    result = runner.invoke(app, ["install", "--local"])
    assert result.exit_code == 0, result.output
    assert "entry: uv run planners index . --cols all\n" in config.read_text(
        encoding="utf-8"
    )
    assert (
        "outdated" not in runner.invoke(app, ["install", "--local", "--check"]).output
    )


def test_install_leaves_a_config_it_cannot_safely_edit(box: Sandbox) -> None:
    config = box.repo / ".pre-commit-config.yaml"
    flow_list = "repos: [{repo: local, hooks: []}]\n"
    config.write_text(flow_list, encoding="utf-8")

    result = runner.invoke(app, ["install", "--local"])
    assert result.exit_code == 0, result.output
    assert config.read_text(encoding="utf-8") == flow_list
    assert "left alone" in result.output
    assert "wrote planners-validate" not in result.output

    checked = runner.invoke(app, ["install", "--local", "--check"])
    assert checked.exit_code == 0, checked.output
    assert "add the entry by hand" in checked.output


def test_check_passes_and_reports_hooks_without_gating(box: Sandbox) -> None:
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    checked = runner.invoke(app, ["install", "--local", "--check"])
    assert checked.exit_code == 0, checked.output
    assert "hook planners-validate" in checked.output
    assert "hook planners-index" in checked.output


def test_check_gates_on_a_missing_index_attribute(box: Sandbox) -> None:
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    (box.repo / ".gitattributes").unlink()
    checked = runner.invoke(app, ["install", "--local", "--check"])
    assert checked.exit_code == 1
    assert "merge=union" in checked.output


def test_a_drifted_attribute_is_left_alone_until_forced(box: Sandbox) -> None:
    attrs = box.repo / ".gitattributes"
    attrs.write_text(".planners/README.md merge=ours\n", encoding="utf-8")
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    assert "merge=ours" in attrs.read_text(encoding="utf-8")
    assert runner.invoke(app, ["install", "--local", "--force"]).exit_code == 0
    assert attrs.read_text(encoding="utf-8") == ".planners/README.md merge=union\n"


HOLDER = Path(".claude/skills/planners/SKILL.md")
RULE = Path(".claude/rules/planners.md")
CORE_RULE = Path(".claude/rules/planners-core.md")
CODEX_HOLDER = Path(".agents/skills/planners/SKILL.md")
# Every file an install generates, at either location.
GENERATED = (HOLDER, CODEX_HOLDER, RULE, CORE_RULE)


def _plant(root: Path, relative: Path, stamp: str) -> Path:
    """Write a file that opens with ``stamp``; the holder keeps its frontmatter."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    head = (
        "---\nname: planners\ndescription: old\n---\n\n" if relative == HOLDER else ""
    )
    path.write_text(f"{head}{stamp}\n\nold body\n", encoding="utf-8")
    return path


def _row(output: str, relative: Path) -> list[str]:
    """The status and mode `install --check` prints for the file at ``relative``."""
    rows = [
        line.split()[:2]
        for line in output.splitlines()
        if line.split()[2:3] and line.split()[2].endswith(relative.as_posix())
    ]
    assert len(rows) == 1, output
    return rows[0]


# The stamp planners wrote before it adopted pkgskills. It is not recognized.
PRE_PKGSKILLS_STAMP = (
    "<!-- generated by planners 0.6.1 (mode=local); do not edit — run: "
    "uv run planners install --force -->"
)


def test_a_pre_pkgskills_stamp_is_reported_and_replaced_only_by_force(
    box: Sandbox,
) -> None:
    """Both generated files, and what `install --check` says about them."""
    holder = _plant(box.repo, HOLDER, PRE_PKGSKILLS_STAMP)
    rule = _plant(box.repo, RULE, PRE_PKGSKILLS_STAMP)

    checked = runner.invoke(app, ["install", "--local", "--check"])
    assert checked.exit_code == 1
    assert _row(checked.output, HOLDER) == ["foreign", "local"]
    assert _row(checked.output, RULE) == ["foreign", "local"]
    hints = [
        line
        for line in checked.output.splitlines()
        if line.startswith(("repair:", "overwrite:"))
    ]
    assert len(hints) == 1, checked.output
    assert hints[0].startswith("overwrite:")
    assert "--force" in hints[0]

    assert runner.invoke(app, ["install", "--local", "--force"]).exit_code == 0
    for path in (holder, rule):
        text = path.read_text(encoding="utf-8")
        assert PRE_PKGSKILLS_STAMP not in text
        assert "old body" not in text


@pytest.mark.parametrize(
    "stamp",
    [
        pytest.param(
            "<!-- generated by other 1.0.0 (mode=local); do not edit — run: "
            "uv run other install --force -->",
            id="another-dist",
        ),
        pytest.param("# Written by hand", id="no-stamp"),
        pytest.param(PRE_PKGSKILLS_STAMP, id="pre-pkgskills"),
    ],
)
def test_anything_else_is_refused_until_forced(box: Sandbox, stamp: str) -> None:
    holder = _plant(box.repo, HOLDER, stamp)
    planted = holder.read_text(encoding="utf-8")

    refused = runner.invoke(app, ["install", "--local"])
    assert refused.exit_code == 1
    assert "--force" in refused.output
    assert holder.read_text(encoding="utf-8") == planted

    assert runner.invoke(app, ["install", "--local", "--force"]).exit_code == 0
    assert holder.read_text(encoding="utf-8") != planted


def test_a_global_install_removes_the_local_copies_a_harness_would_load_twice(
    box: Sandbox,
) -> None:
    """The README's upgrade note: the rules and the Codex stub go, and the Claude
    Code stub, which the global one takes precedence over, stays."""
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    for path in GENERATED:
        assert (box.repo / path).is_file(), path

    assert runner.invoke(app, ["install", "--global"]).exit_code == 0

    for path in GENERATED:
        assert (box.repo / path).exists() == (path == HOLDER), path
        assert (box.home / path).is_file(), path


def test_a_kept_local_stub_that_drifts_is_cleared_by_a_local_uninstall(
    box: Sandbox,
) -> None:
    """The README's remedy: a global install leaves the kept stub as it was."""
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    stub = box.repo / HOLDER
    stub.write_text(
        stub.read_text(encoding="utf-8") + "\nan earlier body\n", encoding="utf-8"
    )
    drifted = stub.read_text(encoding="utf-8")

    assert runner.invoke(app, ["install"]).exit_code == 0
    assert stub.read_text(encoding="utf-8") == drifted
    checked = runner.invoke(app, ["install", "--check"])
    assert checked.exit_code == 1, checked.output
    assert "drifted local" in checked.output

    done = runner.invoke(app, ["uninstall", "--local", "--yes"])
    assert done.exit_code == 0, done.output
    assert not stub.exists()
    checked = runner.invoke(app, ["install", "--check"])
    assert checked.exit_code == 0, checked.output


def test_a_global_install_keeps_what_a_named_install_wrote(box: Sandbox) -> None:
    assert runner.invoke(app, ["install", "planners", "--local"]).exit_code == 0
    assert runner.invoke(app, ["install", "--global"]).exit_code == 0
    for path in GENERATED:
        assert (box.repo / path).is_file(), path


def test_a_named_install_brings_the_rules_but_not_the_repo_wiring(
    box: Sandbox,
) -> None:
    """The skill declares the rules it needs, so its name covers them."""
    result = runner.invoke(app, ["install", "planners", "--local"])
    assert result.exit_code == 0, result.output

    for path in GENERATED:
        assert (box.repo / path).is_file(), path
    assert not (box.repo / ".gitattributes").exists()
    assert not (box.repo / precommit.CONFIG).exists()

    named = runner.invoke(app, ["install", "planners", "--local", "--check"])
    assert named.exit_code == 0, named.output
    (box.repo / CORE_RULE).unlink()
    named = runner.invoke(app, ["install", "planners", "--local", "--check"])
    assert named.exit_code == 1, named.output


def test_uninstall_lists_then_removes_the_files_and_keeps_the_wiring(
    box: Sandbox,
) -> None:
    """The README's account of `uninstall`."""
    assert runner.invoke(app, ["install", "--local"]).exit_code == 0
    wiring = [box.repo / ".gitattributes", box.repo / precommit.CONFIG]
    before = [path.read_text(encoding="utf-8") for path in wiring]

    listed = runner.invoke(app, ["uninstall", "--local"])
    assert listed.exit_code == 1, listed.output
    for path in GENERATED:
        assert path.as_posix() in listed.output
        assert (box.repo / path).is_file(), path

    done = runner.invoke(app, ["uninstall", "--local", "--yes"])
    assert done.exit_code == 0, done.output
    for path in GENERATED:
        assert not (box.repo / path).exists(), path
    assert [path.read_text(encoding="utf-8") for path in wiring] == before

    empty = runner.invoke(app, ["uninstall", "--local"])
    assert empty.exit_code == 0, empty.output
    assert "nothing" in empty.output


def test_permissions_ladder() -> None:
    assist = runner.invoke(app, ["permissions", "--global"])
    assert assist.exit_code == 0, assist.output
    assert "Bash(planners:*)" in assist.output
    assert "Bash(git push:*)" not in assist.output
    local = runner.invoke(app, ["permissions", "--level", "confirm"])
    assert "Bash(git push:*)" in local.output
    assert "Bash(planners:*)" not in local.output
    full = runner.invoke(app, ["permissions", "--level", "full"])
    assert "Bash(gh pr merge:*)" in full.output


SCOPE = 'paths:\n  - "**/.planners/**"\n'


def _front(path: Path) -> Frontmatter:
    """The frontmatter block of an installed rule."""
    front, _ = split_frontmatter(path.read_text(encoding="utf-8"))
    assert front is not None, path
    return front


@pytest.mark.parametrize("mode", ["global", "local"])
def test_the_full_rule_is_scoped_and_the_core_rule_is_always_on(
    box: Sandbox, mode: str
) -> None:
    """`paths` is what the harness reads; without it a rule loads everywhere."""
    root = box.home if mode == "global" else box.repo
    assert runner.invoke(app, ["install", f"--{mode}"]).exit_code == 0

    full = _front(root / RULE)
    assert SCOPE in full.inner
    assert full.metadata_field("pkgskills-host") == "planners"

    core = _front(root / CORE_RULE)
    assert "paths:" not in core.inner
    assert core.metadata_field("pkgskills-host") == "planners"


def test_the_core_rule_stays_short_and_points_at_the_full_one(box: Sandbox) -> None:
    assert runner.invoke(app, ["install", "--global"]).exit_code == 0
    core = (box.home / CORE_RULE).read_text(encoding="utf-8")
    full = (box.home / RULE).read_text(encoding="utf-8")
    assert "`planners rule planners`" in core
    # It loads into every session, so it is held to a fraction of the full rule.
    assert len(core) < len(full) / 5


def test_rule_needs_a_name_now_that_there_are_two() -> None:
    listed = runner.invoke(app, ["rule", "--list"])
    assert listed.exit_code == 0, listed.output
    assert listed.output.split() == ["planners", "planners-core"]

    bare = runner.invoke(app, ["rule"])
    assert bare.exit_code == 1
    assert "planners-core" in bare.output

    core = runner.invoke(app, ["rule", "planners-core"])
    assert core.exit_code == 0, core.output
    assert "always-on part" in core.output


@pytest.mark.parametrize("mode", ["global", "local"])
def test_an_unscoped_rule_from_an_earlier_release_upgrades(
    box: Sandbox, mode: str
) -> None:
    """Releases before the split wrote one stamped rule with no `paths`."""
    root = box.home if mode == "global" else box.repo
    flag = f"--{mode}"
    assert runner.invoke(app, ["install", flag]).exit_code == 0
    rule = root / RULE
    text = rule.read_text(encoding="utf-8")
    assert SCOPE in text
    rule.write_text(text.replace(SCOPE, ""), encoding="utf-8")
    (root / CORE_RULE).unlink()

    before = runner.invoke(app, ["install", flag, "--check"])
    assert before.exit_code == 1
    assert _row(before.output, RULE) == ["drifted", mode]
    assert _row(before.output, CORE_RULE) == ["missing", mode]

    assert runner.invoke(app, ["install", flag]).exit_code == 0
    after = runner.invoke(app, ["install", flag, "--check"])
    assert after.exit_code == 0, after.output
    assert SCOPE in _front(rule).inner
    assert _row(after.output, CORE_RULE) == ["ok", mode]

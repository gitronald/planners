---
id: 34
slug: worktree-recorded-symlinks
status: done
branch: feature/034-worktree-recorded-symlinks
created: 2026-12-08T10:55:18-08:00
concluded: 2026-12-30T18:13:03-08:00
pr: https://github.com/gitronald/planners/pull/96
---

# Make a repo's recorded symlinks in a new worktree

## Plan

### Goal

A repo that keeps data outside git reaches it through a gitignored symlink, and
`git worktree add` does not carry one over. Today `planners start` only reports
the gap: its worktree setup lists each top-level symlink the main checkout has
and the worktree lacks, as a note, and makes none. The session then has to
remember to make the link, and a run that forgets fails at its first read, some
way into the work. A tool that creates its output folder does worse: it makes a
real folder where the link should be, and what it writes never reaches the
synced one.

When the repo has recorded its symlinks, make them during setup, so a worktree
from `planners start` is ready to read its data.

### What is there today

`set_up_worktree` in `planners/start.py`:

- Runs `.planners/hooks/post-worktree` when the repo has one, **in place of**
  the default setup. A repo that writes the hook only to make a link has to
  redo the `.claude/` copy and `uv sync` in it, and those copies drift
- Otherwise copies an untracked `.claude/`, runs `uv sync` when there is a
  `uv.lock`, and returns notes
- `_missing_links` reads the main checkout's direct children only, so a nested
  link (`data/external`) is not seen, and a stray link reads the same as a
  needed one

### The record

[repotemplates](https://github.com/gitronald/repotemplates) defines a committed
`.symlinks.toml`: one `[[symlink]]` table per link, naming the synced folder the
way its drive names it and never a machine's path. Its `repotemplates symlink
create` makes every recorded link in a checkout, copying the target from
another checkout of the same repo that already has it, and then checks each
one. `repotemplates symlink check` reports them and changes nothing.

The record is the opt-in. A repo with no `.symlinks.toml` gets today's
behaviour, unchanged.

### Approach

In the default setup, after the environment sync, when the worktree has a
`.symlinks.toml`:

1. Run `uvx repotemplates symlink create --json` from the worktree. `uvx` uses
   the installed `repotemplates` when there is one and fetches it otherwise, so
   the repo does not need it as a dependency
2. On success, report `made the recorded symlinks` among the steps that ran
3. On failure, on a timeout, or when `uvx` is not found, do not stop the run.
   Add a note with the command to run by hand (without `--json`) and, for each
   link that is not `ok`, its state and detail from the JSON. The last printed
   line is not enough: with two links it can describe the one that worked. The
   command also exits 1 when it made a link whose mount is down or whose folder
   is empty, so the note gives the state and does not call that link missing.
   When the output is not JSON of the expected shape, the note says only that the
   links were not made or not checked, with the command and what it printed.
   A dropped mount or a first-time question about where a drive is mounted is
   the user's to answer, and the branch and its PR are still worth having
4. Look for missing links after the command has run, not before. A link it made
   then gets no "is a symlink in the main checkout and not in the worktree"
   note, and a top-level link the record does not name still does

The command is run non-interactively (stdin closed), so a link that needs an
answer fails into the note in step 3 and does not hang an unattended run. It
also gets a 60-second limit: the command reads through the link, and a read from
a stalled mount can hang with nothing to answer. A healthy run takes under a
second.

### Decisions to settle before building

All three were settled as leaned on 2026-12-30. `repotemplates` is not a
dependency of the package: planners relies on the record's file name, the one
command, and the state and detail fields of its JSON, and a failure of any of
them ends in a note.

1. **Whether planners names another tool.** The alternative is a generic
   "extra setup commands" list in the repo that runs after the default setup,
   with no tool named. **Lean: name the record.** The generic list needs a file
   in every repo, which is the per-repo copy this plan removes, and planners
   already knows about symlinks, `.claude/`, and `uv`. The coupling is one file
   name and one command, and it is inert in a repo without the record
2. **Whether the hook path gets it too.** A repo with a `post-worktree` hook
   has taken setup over. **Lean: no.** The hook stays the whole of setup, and
   its author calls the command in it
3. **Whether planners reads the record itself** and makes the links without the
   other tool. **Lean: no.** Finding a drive's mount on a machine is that
   tool's work, and a second reader of the format would drift from it. Planners
   checks only that the file exists

### Out of scope

- Defining or validating the record's format
- Making a link in a worktree that `planners start` did not make. A repo's own
  guard, an error that names the command at the place its code resolves the
  path, covers that
- Removing a worktree's links in `planners finish`: `git worktree remove` takes
  them with the directory

### Order

1. Settle the three decisions
2. `set_up_worktree`: detect the record, run the command with stdin closed and
   a time limit, and fold the result into the step's output and notes
3. Tests in `tests/test_cli_start.py`, with a stand-in executable on `PATH`:
   the record absent (unchanged), present and the command succeeds, present
   and the command fails (the run goes on, with the note), present with two
   links of which one fails (the note names that one), present and the command
   times out, present and `uvx` missing, present with a hook (the hook runs, the command does not),
   and a re-run after the setup marker exists (nothing runs again)
4. The `implement` skill's worktree section and the rule's Worktrees text name
   the new step, and the changelog records it. The docs say that `uvx` fetches
   and runs `repotemplates` when it is not installed, and only in a repo with
   the record

### Risks

- **An unattended run that waits.** Closed stdin guards against a question and
  the time limit against a stalled mount. The tests for a failing command and
  for a timeout cover them
- **A wrong link that looks right.** Planners does not judge the link. The
  command's own check does, from what the record says must exist through it,
  and its failure reaches the user as the note
- **Setup that takes longer.** One more process per new worktree, and only in
  a repo with the record

## Log

- **2026-12-30T18:04:18-08:00** — Activated.
  - Branch: `feature/034-worktree-recorded-symlinks`
  - Base: `dev` at `33d735d`
  - Worktree: `.worktrees/034-worktree-recorded-symlinks`
  - PR: pending
- **2026-12-30T18:07:24-08:00** — PR opened: https://github.com/gitronald/planners/pull/96
- **2026-12-30T18:07:34-08:00** — Built as planned. `planners/links.py` runs `uvx repotemplates symlink create --json` in the new worktree, and `proc.run_bounded` closes stdin and enforces the 60-second limit.
    - The command runs in a process group of its own, which is killed whole at the limit: `uvx` runs the tool as a child, which would otherwise outlive it.
    - A symlink that was made and failed its check (a dropped mount) is told apart from one that was not made by looking in the worktree, not by a list of the tool's state names.
    - A recorded symlink the note already covers gets no second "is a symlink in the main checkout" note.
    - Checks at `e5ad5b5`: 1095 tests passed, run in parallel parts; the combined coverage is above the floor, with `links.py` at 100%. ruff, pyrefly, and `planners validate` pass.
    - Run once for real, with the installed `repotemplates` 0.22.2 in a scratch repo: one symlink made and one drive not found, then a record with only the first. Not run against a stalled mount: the limit was tested with a command that sleeps.
- **2026-12-30T18:07:36-08:00** — Implemented: 5 commits ahead of `dev`.
- **2026-12-30T18:13:15-08:00** — Reviewed PR #96 at medium level and posted the review there.
  - Review follow-up: 6 findings, all fixed, none skipped.
  - Fixed with tests: a crash on Python 3.11 to 3.13 when a recorded symlink's folder cannot be read, a note that quoted the border of an error box, a step that read as skipped after symlinks were made, and exit 0 taken as proof that symlinks were made.
  - Fixed in wording: which symlinks get the missing-symlink note, and that the whole process group is killed on POSIX only.
  - Checks at `7e388b3`: 1100 tests passed on Python 3.14, run in parallel parts with `links.py` at 100% coverage, and the setup and subprocess tests on 3.11. ruff, pyrefly, and `planners validate` pass.

## Handoff

- **State:** built, reviewed, and ready to merge; no question is open
- **Done at the close:** the untracked `.claude/CLAUDE.md` in the main checkout has
  the `links.py` line in its package tree
- **After a release:** `planners install`, since the rule and the `implement` skill
  changed
- **Not verified:** a run against a stalled mount. The limit was tested with a command
  that sleeps

## Retrospective

- The three decisions held: one file name, one command, and a few JSON fields were
  enough, and nothing about finding a drive had to move into planners
- Killing the command at the limit took more than the plan said. `uvx` runs the tool as
  a child, so the command needed a process group of its own
- The review's findings were mostly notes that said something untrue: symlinks made
  that were not, or nothing done when something was. Reading the worktree for what is
  there was more reliable than inferring it from the exit code
- The stand-in for `uvx` printed tidy errors, so the tests missed that the real tool
  ends an error with a box border. Running the real tool's failures early would have
  shown it
- `Path.is_symlink` raises for an unreadable folder before Python 3.14 and does not on
  3.14, so a local run on 3.14 alone cannot catch it

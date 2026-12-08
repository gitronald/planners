---
id: 34
slug: worktree-recorded-symlinks
status: draft
branch:
created: 2026-12-08T10:55:18-08:00
concluded:
pr:
---

# Make a repo's recorded symlinks in a new worktree

## Plan

### Goal

A repo that keeps data outside git reaches it through a gitignored symlink, and
`git worktree add` does not carry one over. Today `planners start` only reports
the gap: its worktree setup lists each top-level symlink the main checkout has
and the worktree lacks, as a note, and makes none. The session then has to
remember to make the link, and a run that forgets fails at its first read, some
way into the work.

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

1. Run the command that reads it, from the worktree:
   `uv run repotemplates symlink create` when the worktree has a `uv.lock`
   that names `repotemplates`, and `repotemplates symlink create` from `PATH`
   otherwise
2. On success, report `made the recorded symlinks` among the steps that ran
3. On failure, or when the command is not found, do not stop the run. Add a
   note with the command to run by hand and the last line of what it printed.
   A dropped mount or a first-time question about where a drive is mounted is
   the user's to answer, and the branch and its PR are still worth having
4. Drop the "is a symlink in the main checkout and not in the worktree" note
   for a name the record covers and the command made. Keep it for a top-level
   link the record does not name

The command is run non-interactively (stdin closed), so a link that needs an
answer fails into the note in step 3 and does not hang an unattended run.

### Decisions to settle before building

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
2. `set_up_worktree`: detect the record, pick the command, run it with stdin
   closed, and fold the result into the step's output and notes
3. Tests in `tests/test_cli_start.py`, with a stand-in executable on `PATH`:
   the record absent (unchanged), present and the command succeeds, present
   and the command fails (the run goes on, with the note), present and the
   command missing, present with a hook (the hook runs, the command does not),
   and a re-run after the setup marker exists (nothing runs again)
4. The `implement` skill's worktree section and the rule's Worktrees text name
   the new step, and the changelog records it

### Risks

- **An unattended run that waits on a question.** Closed stdin is the guard,
  and the test for a failing command covers it
- **A wrong link that looks right.** Planners does not judge the link. The
  command's own check does, from what the record says must exist through it,
  and its failure reaches the user as the note
- **Setup that takes longer.** One more process per new worktree, and only in
  a repo with the record

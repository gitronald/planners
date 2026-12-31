# planners

Tools for managing plain-text plans with a documented schema, CLI commands, and an installable skillstub. It is designed to automate the mechanical components of generating and updating plain-text plans with standardized frontmatter for a given project. To facilitate tracking and reviewing plans, it also automatically generates and maintains an index table of all existing plans and their statuses.

These tools can be used manually via CLI commands, but they are largely intended to be used in conjunction with a language model. To guide usage by a language model, it ships with built-in [skills](https://agentskills.io/home) and [rules](https://code.claude.com/docs/en/memory#organize-rules-with-claude/rules/) that offer an opinionated approach to managing the full plan-file lifecycle and automating usage of this package. These skills and rules can be installed on your system via the CLI commands listed in the instructions below. Once installed, the rules will enforce conventions around how plan files are named, filled, and updated, and the skills will facilitate the addition, implementation, and closing out of plans, which includes the use of git branches and worktrees as specified by the user. While its core functionality and plan files are model-agnostic, its built-in support varies by tool: the skill stub installs for Claude Code and Codex, and the rule file for Claude Code only.

## Getting Started

`planners` is designed to run as a **global uv tool**, but you can also install it as a per-project dependency.

1. **Install the CLI as a uv tool** (once per machine), so `planners` is on your `PATH`:

   ```bash
   uv tool install planners
   ```

   Or (re)install from GitHub:
   ```bash
   uv tool install --force git+https://github.com/gitronald/planners.git
   ```

2. **Install the global rules and skills** — This installs a global Claude Code rule file and a skills stub for Claude Code and Codex: the actual skills are included within this package and are accessible via the CLI; the skills stub just tells the model how to access them and allows you to use the skills via slash commands.

   Run it from inside a git repository, since it also wires that repository:

   ```bash
   planners install
   ```

   This will:
   - (Re)generate the global `~/.claude/skills/planners/SKILL.md` and
     `~/.agents/skills/planners/SKILL.md` holders and the two convention rules,
     `~/.claude/rules/planners.md` and `~/.claude/rules/planners-core.md`, which can
     change as the package version advances.
   - Wire the `planners-validate` (pre-commit) and `planners-index` (post-merge, which regenerates the index and puts the repair into the merge commit) hooks into the project folder/repo's `.pre-commit-config.yaml` (registering them when `pre-commit` is available).
   - Give the generated index its merge semantics: a `.planners/README.md merge=union`
     line in the repo's `.gitattributes`, so a **local** merge whose two sides both
     added or closed plans stops conflicting on it. `union` is built into git, so the
     one committed line is the whole fix — nothing to configure per clone. GitHub's
     server-side merge does not apply it, so a PR can still report a conflict on the
     index; merging the base in locally then resolves it without hand-editing a
     generated file.

   `planners install --check` reports each part (the skill stubs, the rule, and the
   `.gitattributes` line) and exits non-zero unless all are `ok`, plus a row per hook
   saying whether it is actually registered **in this clone** — registration is
   per-clone state that a fresh clone silently lacks, so it is reported rather than
   assumed. The hooks only fire once `pre-commit` is available: in a uv project, run
   `uv add --dev pre-commit` once, then re-run `planners install`. A
   `.pre-commit-config.yaml` that install cannot safely add to, such as one with a
   non-empty flow-style `repos` list, is left alone, and its hook rows say to add the
   entries by hand.

   Run `planners install` without a skill name: the form that takes one leaves out the
   hooks and the `.gitattributes` line, and a later global install does not remove the
   local files it wrote.

   `planners uninstall` lists the generated files it would remove and exits 1, and `--yes`
   removes them. With nothing to remove it says so and exits 0. It leaves the hooks and the
   `.gitattributes` line in place.

   These commands (`install`, `uninstall`, `skill`, `doc`, `rule`, `permissions`)
   come from [pkgskills](https://pypi.org/project/pkgskills/), which planners
   declares itself to as a host.

   **Upgrading.** A plain `planners install` upgrades files from any release since 0.7.0,
   so no `--force` is needed. `install --check` reads `drifted` and exits 1 until you run it,
   and prints `planners install` as the repair. The install treats those files as
   generated, which has two effects:
   - It overwrites edits made to them. Their stamp said not to edit them.
   - A global install removes the repo's local rules and its local Codex skill stub. It
     keeps the local Claude Code skill stub, which the global one takes precedence over. If
     the repo tracks `.claude/` or `.agents/`, the removals show as deletions in `git status`.
     It does not update the stub it keeps, so when a release changes the stub,
     `install --check` reads `drifted` for it and exits 1. Run
     `planners uninstall --local --yes` to remove a local stub the repo does not need.

   `--force` is still needed for a file it does not recognize as generated: one with no
   stamp, another package's stamp, an altered stamp, or the stamp of a release before
   0.7.0. `install --check` prints that form on an `overwrite:` line, naming what it would
   replace.

3. **Start planning** — scaffold your first plan using the `add` command.

   This can be done within a Claude Code terminal via the installed `/planners` skill and its `add` subcommand:
   ```
   /planners add my first feature
   ```

   Or via the CLI directly in your preferred terminal:
   ```bash
   planners add my-first-feature --title "My first feature"
   ```

   Either case will create a new plan file (`.planners/plans/000-my-first-feature/plan.md`) and refresh the index (`.planners/README.md`), though using the skill may produce a slightly different filename.

## Usage

```bash
planners add <slug> --title "<Title>"    # scaffold a new plan (--defer: stage it unnumbered)
planners finalize                        # number and commit the deferred batch, in one commit
planners start <NNN>                     # run a plan's start-up steps, resuming: activate, branch, worktree, setup, draft PR
planners activate <NNN>                  # flip a plan to active, fill branch:, log where the work is, and commit
planners set-pr <NNN> <url>              # record a plan's PR, log it, refresh the index, and commit
planners implemented <NNN>               # mark pushed work implemented, log it, and take the PR out of draft
planners log <NNN> "<note>"              # append a Log entry stamped from the clock, and commit (- reads stdin)
planners handoff <NNN>                   # commit a rewritten Handoff section; refuses when the plan changed anywhere else
planners block <NNN>                     # mark a draft or active plan blocked, refresh the index, and commit
planners conclude <NNN>                  # close a plan as done: concluded from git, null fields, index, commit
planners finish <NNN>                    # after the merge: remove the worktree, pull, delete the branch, re-point hooks (runs from the worktree too)
planners finish <NNN> --print-merge      # print the merge command for the session to run; changes nothing
planners retire <NNN>                    # close a plan as retired (--into <NNN>: where the work went)
planners add <slug> --parent <NNN> --nested   # scaffold a nested subplan under an umbrella (--needs <letter>: what it depends on)
planners subplans <NNN>                  # list nested subplans; fail if the umbrella's table disagrees
planners subplans <NNN> --start <letter>     # set a nested subplan active and commit it; refuses while it is blocked or needs one that is not done
planners subplans <NNN> --finish <letter>    # log a nested subplan's result from stdin and set it done, to commit with the work (--commit: commit it alone)
planners subplans <NNN> --open           # print what the subplans' Logs hold under Deferred, Gaps, Not verified, and Surprises; reads only
planners list                            # print the open plans as a table (-s <status> or -s all for others, --json); reads only
planners review                          # report what changed around each open plan (-s all, --json); reads only
planners base                            # print the repo's mainline branch (--all: every one)
planners remote                          # classify origin (github, single-branch, other-forge, bare, none) and what changes
planners index .                         # regenerate .planners/README.md in the column set it is already in (--cols curated|all changes it; writes nothing when the repo has no .planners/plans/)
planners validate                        # validate plan frontmatter (and that the index agrees; --no-index skips the index check; --json prints parsed records)
planners schema                          # show the plan metadata schema
planners skill <name>                    # print a bundled skill body
planners doc <name>                      # print a bundled reference document (--list names them)
planners rule <name>                     # print a bundled convention rule body
planners install                         # install holder + rule + repo hook + merge attr (--local: per-repo)
planners uninstall                       # list the generated files it would remove (--yes removes them; --local: per-repo)
planners permissions --level assist      # print an automation-level permission profile (--apply to write it)
```

> **Run it inside a git repository.** Outside one, every command exits 1 and changes nothing,
> including `install` and `uninstall` in all their forms. `skill`, `doc`, `rule`, `schema`, `validate`,
> `permissions`, and `--help` run anywhere, and `index`, `list`, `base`, and `remote` check
> the path they are given.

> **`start` can run another tool.** In a repo with a committed `.symlinks.toml` and no
> `.planners/hooks/post-worktree`, it makes the recorded symlinks in the new worktree with
> `uvx repotemplates symlink create`, and `uvx` fetches
> [repotemplates](https://github.com/gitronald/repotemplates) when it is not installed.
> It is not a dependency of planners, and a failure ends in a note, not a stop.

> **Plan commits land on the mainline.** `add`, `finalize`, and `activate` refuse to commit when `HEAD` is off it,
> so a plan is recorded on the mainline even if the feature branch never merges. The accepted set is
> `dev` (when that branch exists) plus the repo's default branch — `planners base --all` prints it.
> Detection reads git's current refs and goes inert rather than blocking a repo it can't resolve;
> `--allow-branch` overrides the refusal where the mainline isn't detectable by name.

> **Batch creation (`--defer` + `finalize`).** A plain `add` numbers a plan as max(existing) + 1, so
> several `add`s running at once (e.g. parallel agents each drafting one plan of a split) can read the
> same max and collide on a number. Instead, have each creator run `planners add <slug> --defer`, which
> writes an unnumbered plan to its own directory under `.planners/staging/` with no commit and no shared
> state. Once every creator is done, run `planners finalize` once: it orders the staged plans by
> `created`, assigns sequential numbers, moves them under `plans/`, refreshes the index, commits the
> batch (`plan [add]: NNN-MMM (N plans)`), and self-checks the result. `--defer` is for top-level
> plans only; subplans (`--parent`) are numbered against their umbrella and use a plain `add`.

> **Nested subplans.** A plan that outgrows one file is split into an umbrella `plan.md` and one
> file per step under its own `subplans/` directory (`subplans/a-<step>.md`, `b-<step>.md`, ...).
> Each subplan carries a small frontmatter of its own (`status` and `branch`, with `pr`, `needs`,
> and `moved_to` optional), and that frontmatter is the status of record: the umbrella's table is
> generated from it, between two marker comments. `planners subplans <NNN>` lists the subplans and
> exits non-zero when the table disagrees; `--write` regenerates the table's Status column and
> leaves the hand-written columns alone; `--start <letter>` and `--finish <letter>` take one
> subplan through its work, changing its status and the table in the same step;
> `--set <letter>=<status>` makes any other status change; `--require-closed` is the check an
> umbrella passes before it closes.
> Nested subplans stay out of the index and out of `validate` unless `validate --subplans` opts in.
> `--parent` without `--nested` still makes a lettered sibling plan (`010a-<slug>/`), for a step
> that needs a branch, PR, and lifecycle of its own.

> **Reviewing plans (`review`).** `planners review` reports, for each open plan (`active`, `implemented`,
> `draft`, `blocked`; `-s <status>` or `-s all` for others, or one plan by number), the commits and tags since
> it was created or last reviewed, the backticked paths and `module.function` names it mentions and
> whether they still exist, the plans it names, and for an active, implemented, or blocked plan its branch,
> worktree, and PR state. A summary table by status opens the report. It never writes: the
> `/planners review` skill reads the evidence, gives each plan a verdict (still open, narrowed,
> accounted for, moot, unclear), and appends a `Review: <verdict>.` Log entry, which the next review
> uses as the start of its window. `planners review --commit` then commits those Log entries alone,
> on the mainline, and refuses active, implemented, or blocked plans, whose files a review never edits.

> **Per-repo (local) mode.** To pin planners as a project dependency instead of a global tool, add
> it with `uv add --dev planners` and run everything as `uv run planners …`; then `planners install --local`
> writes the holders and rule into the repo's own `.claude/` and `.agents/` rather than `~/.claude/`
> and `~/.agents/`.

## Plans

Each plan is a directory under `.planners/plans/` (`{NNN}-{slug}/plan.md`) and can carry scoped
sidecar files, and nested subplans under `subplans/` once it is split. The generated [`.planners/README.md`](.planners/README.md) is the plans index, which
GitHub auto-renders on folder browse.

## Convention rule

`planners install` writes two version-stamped rules under `~/.claude/rules/` (global) or
`.claude/rules/` (per-repo):

- `planners.md` is the full convention. Its `paths` frontmatter scopes it to plan files, so Claude
  Code loads it when a session reads or writes a file under `.planners/` inside its working
  directory, and not before.
- `planners-core.md` is short and loads into every session. It holds what has to apply before a plan
  file is open: plans go through the skill and the CLI, the `plan [add]` and `plan [activate]`
  commits belong on the mainline, and a plan carries no personal or local specifics.

`planners rule planners` prints the full convention for a session that needs it sooner. Both rules
are **owned by the package** — edit the convention in the package and reinstall; don't hand-edit the
installed files.

See [`CHANGELOG.md`](CHANGELOG.md) for release notes.

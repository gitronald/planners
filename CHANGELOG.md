# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.22.1] - 2026-12-30

### Changed

- Maintenance only: the test and release workflows, the development tooling, and the
  locked dependencies are brought up to date. The commands, the skills, and the rules are
  unchanged.

## [0.22.0] - 2026-12-30

### Added

- `planners start` makes the symlinks a repo records in `.symlinks.toml` in the new
  worktree, by running `uvx repotemplates symlink create`. `uvx` fetches `repotemplates`
  when it is not installed. A symlink that cannot be made or read, or a command that takes
  over 60 seconds, ends in a note with the command to run, and the run goes on. A repo with
  no `.symlinks.toml`, or with a `.planners/hooks/post-worktree`, is set up as before.
- `planners subplans <NNN> --start <letter>` sets a nested subplan `active`, regenerates
  the umbrella's table, and commits `plan [activate]: {NNN}<letter> - <step>`, which a
  session used to write by hand. It refuses a `blocked` subplan, printing the table's
  Note, one that needs a subplan that is not `done`, an umbrella that is not `active`,
  and a checkout that is not on the branch of the work. A subplan already set `active`
  with `--set` and not committed has that change committed.
- `planners subplans <NNN> --finish <letter>` appends the Log entry given on stdin, sets
  the subplan `done`, and regenerates the table. It leaves the files uncommitted, to go
  in with the work, and prints the `git add` line for them; `--commit` commits them alone
  as `plan [log]: {NNN}<letter> - <step>`. Run again with the same note after a commit
  that failed, it does not write the entry twice. It prints a reminder when the umbrella's
  Handoff still names that subplan as the next one. It refuses a note that names a local
  path, as `log` does, unless `--allow-local-paths` is given, and, like `--start`, a
  checkout that is not on the branch of the work.
- `--start`, and `--finish` with `--commit`, refuse while another subplan of the umbrella
  has a status that is not committed, and print the `git add` line for it: the commit
  carries the umbrella's table, whose row would otherwise precede the subplan's file.
- `planners handoff <NNN>` commits a rewritten `## Handoff` as
  `plan [handoff]: {NNN} - <slug>`. It refuses when the plan file changed anywhere
  outside that section, and when the section did not change.
- `planners subplans <NNN> --open` prints, by letter, what each subplan's Log holds under
  *Deferred*, *Gaps*, *Not verified*, and *Surprises*, and names the subplans that hold
  nothing there. It only reads.

### Changed

- The `add` skill gives three tests to run before a split into nested subplans is
  committed: whether a later subplan deletes what an earlier one builds, which files
  more than one subplan edits, and where the branch could merge and be used.
- The rule and the `add` skill say that an umbrella's Handoff names the next subplan and
  leaves the statuses to the generated table, and that a question a subplan waits on sets
  that subplan `blocked`, with the question's number in the table's Note column.
- The `implement` skill says that a session may end after any subplan, that a run of more
  than a few should, and what the next session starts from.
- `planners implemented` on an umbrella warns when a nested subplan is `draft`, `active`,
  or `blocked`.

## [0.21.0] - 2026-12-30

### Added

- `planners uninstall` removes the files `planners install` generated, at one
  location (`--global`, the default, or `--local`). Without `--yes` it lists what it
  would remove and exits 1, or exits 0 when there is nothing to remove. The pre-commit
  hooks and the `.gitattributes` line are left in place. Like `install`, it refuses to
  run outside a git repository.

### Changed

- Requires pkgskills 0.9.1. A global install keeps a repo's local Claude Code skill
  stub, which the global one takes precedence over, and does not update it. It still
  removes the repo's local rules and its local Codex skill stub, unless an install with
  a skill name wrote them.
- `planners install` accepts a skill name, and `planners install planners` writes the
  skill stubs and both rules but not the hooks or the `.gitattributes` line. The
  install without a name is the supported form.
- `planners finish` runs from inside the plan's worktree: it moves to the main checkout
  before it removes anything, where it used to stop. It still stops when it runs from the
  environment installed in that worktree, and prints the command to run instead.
- The `close` skill and the convention rule say that the session runs the cleanup itself
  and does not end its turn by handing `planners finish` to the user.
- The `implement` skill reaches the plan's worktree through a subshell, as `close` and
  `pipeline` do, so a session that goes on to close the plan is on the main checkout.

## [0.20.0] - 2026-12-29

### Added

- The index links each open plan's copy on its feature branch. A plan that is
  `active`, `implemented`, or `blocked` and records a `branch` gets a `[branch]`
  link after its title, to the plan file on that branch on GitHub, where its Log
  and Handoff are current while it is open. The links are written only when
  `origin` is a repository on github.com, and are built from the frontmatter and
  `origin`'s URL (SSH and HTTPS forms give one lower-cased `owner/repo`), so
  every clone generates the same index. A repo with open plans regenerates its
  index once under this release (`planners index .`); until every clone runs
  it, `validate` in a clone on the other release reads the index as stale.
- `planners list` prints a repo's plans in the terminal: number, status, branch,
  and title, in the index's order. It lists open plans (`active`, `implemented`,
  `blocked`, and `draft`) unless `-s <status>` (repeatable) or `-s all` says
  otherwise, takes a repo path like `index`, and prints the plan records as a JSON
  array with `--json`. It only reads, and shows the plan files in the current
  checkout.

### Changed

- `planners -V` is the short form of `--version`. `-v` is no longer accepted.
- The `planners` rule says where a note for another plan goes: a feature branch
  edits only its own plan, and the note is logged in the writing plan or where the
  other plan lives.

## [0.19.1] - 2026-11-20

### Changed

- The `close` skill's no-PR path says what to run for each kind of remote. It is
  taken when the user asks or when `planners remote` reports a kind other than
  `github`, its `gh` calls are for a GitHub remote only, and a table gives the
  pushes and the pull each kind takes: none with no remote, and on a
  `single-branch` remote no push of the feature branch and a push of the base
  only once the user has agreed. Before, the section ran `gh pr list`,
  `git pull`, and two pushes whatever the remote was.
- The always-on rule and the full rule name the plan commits that land off the
  mainline (a nested subplan added or activated under an `active` umbrella, a
  plan returned to `active` on its own branch) and the plan subjects a session
  writes by hand because a skill gives them (`add --no-commit`, a nested
  subplan's `subplans --set`). The full rule also gives the subject of a batch
  `finalize` and of `review --commit`. Before, the rule forbade what the `add`
  and `implement` skills instruct.
- The `add` skill says where the first nested `add` puts the subplans table when
  `## Plan` has no subsections (at the end of the section, as the code does), and
  what a `finalize` leaves behind when its commit fails: the plans numbered and
  staging empty, to be committed by hand, not finalized again.
- The `pipeline` skill says that a `done` plan whose `finish` stops with a merge
  command was interrupted before the merge, and resumes at `close` step 6.
- A first `planners activate` detects the mainline once, for the guard and the
  activation entry both, and reads only the branch name after its commit. It
  detected it three times, each up to six git calls.
- `planners review` reads each file at a revision, and runs each history query,
  once per review. It repeated the same `git show` and `git log` for every
  reference that led to them.

### Fixed

- `planners review` no longer ends in a `UnicodeDecodeError` traceback when a
  plan file is not valid UTF-8, or cannot be read. The plan is reported as
  skipped, like one that fails to parse, and the rest are reviewed.
- `planners log` commits an index that was already regenerated and left
  uncommitted (by the `post-merge` hook, or by `planners index .`). It checked
  only whether the working file was stale, so it left such a repair out, and
  the validate hook could then reject the commit of the plan alone.
- A re-run of `planners start` commits a PR record whose `plan [pr]` commit was
  refused. Before, it reported the PR step as done as soon as the plan file held
  the URL, and left the record uncommitted.
- `planners finish` on the no-PR path, in a repo with no remote, prints the merge
  to run without `&& git push`. It asked for a push with nowhere to push to.
- `planners finalize` numbers plans staged within the same second in the order
  they were staged. `add --defer` now leads the staging directory's name with the
  staging time in nanoseconds; before, the tie followed the name's random token,
  so two such plans could be numbered in reverse.

## [0.19.0] - 2026-11-19

### Changed

- The `/planners` skill description is about half as long (424 characters, from
  779). It loads into every session's skill listing, and still names each
  subcommand.
- The `pipeline` skill keeps the driving session's context small. The session
  runs the lifecycle commands, the gate, and the merge; the work and the review
  each run in a worker (a subagent, or a headless session), one at a time, and
  hand back a short report. It checks each handoff by command, reads the plan's
  frontmatter instead of the whole file, and resumes from the plan on disk after
  an interruption. A plan of a few edits still runs in one session.
- A reactivation covers a review round, not a review item. The `implement` and
  `update` skills and the rule now say that the first change asked for on an
  `implemented` plan returns it to `active` once, that it stays `active` through
  the follow-ups, and that it is marked `implemented` again when the reviewer
  says the round is done (or not at all when the next request is the close).
  Before, the `implement` skill said to mark it implemented again after each
  follow-up, which cost three plan commits per small change. `planners activate`
  on an `implemented` plan prints a line saying the same.
- The `implement` and `update` skills say to write a Log entry that records a
  change with `planners log --no-commit` and commit it with that change, so the
  entry and the change are one commit. `planners log` on its own stays for an
  entry with no change beside it.
- `planners start` stops once for its pushes. A first run does every local step
  (the branch, the worktree, the setup) and then prints both pushes on one
  line, the base first: `git push origin <base> && git push -u origin <branch>`.
  Before, it stopped for the base's push and again for the branch's. A base that
  carries commits other than the plan's own still stops first, before the
  branch exists. A re-run from the plan's branch now stops when the base was
  left unpushed, since the draft PR links the plan on the base.
- The `post-merge` hook puts the regenerated index into the merge commit: same
  parents, message, and author. Before, the repair was left as an uncommitted
  change to commit by hand. It is still left uncommitted, with the reason
  printed, after a fast-forward or a squash, when a remote branch already holds
  the merge commit, when the commit is signed or merges a signed tag, or while
  another operation is in progress.
- The `implement` skill separates a check of your own work, which comes before
  `planners implemented`, from the review, which comes after it.

### Added

- `planners index --after-merge`, which the `post-merge` hook passes. A plain
  `planners index` never rewrites a commit, and neither does the option run by
  hand, outside the hook.
- `planners install` gives a `planners-index` hook entry written by an earlier
  release the `--after-merge` option, and `planners install --check` reports an
  entry without it as `outdated`. An entry someone changed by hand is left alone.

## [0.18.0] - 2026-11-19

### Removed

- Support for the old `docs/plans/` + `TODO.md` layout. The full rule's `paths` no
  longer match `**/docs/plans/**`, so it stops loading in repos that have an
  unrelated `docs/plans/` directory, and `review` reports a repo with no
  `.planners/plans/` as having no plans directory.
- The upgrade path from installs written before planners adopted pkgskills (0.7.0).
  A file carrying the old HTML-comment stamp is no longer recognized as generated:
  `install` refuses it until `--force`. An old `plan-files.md` rule is left in place
  for you to delete. Upgrades from 0.7.0 and later are unchanged.
- The convention's note on the `completed` key, which `concluded` replaced in 0.2.0.
- `scripts/install.sh`, the multi-repo rollout script. `planners install` does what
  it did.

## [0.17.0] - 2026-11-18

### Changed

- The generated convention rule is scoped to plan files. `planners.md` now
  carries `paths` frontmatter (`**/.planners/**` and the legacy
  `**/docs/plans/**`), so Claude Code loads it when a session reads or writes a
  plan file inside its working directory instead of into every session.
  `planners install` rewrites the installed rule, and `install --check` reports
  the earlier unscoped file as drifted until it runs.
- `planners rule` needs a name now that there are two rules: `planners rule
  planners` prints the full convention, and a bare `planners rule` lists the
  names and exits 1.

### Added

- A short always-on rule, `planners-core.md`, installed beside the scoped one.
  It holds what a session applies before it has opened a plan file: the
  lifecycle goes through the skill and the CLI, the `plan [add]` and
  `plan [activate]` commits belong on the mainline, tool-written commit
  subjects, no personal or local specifics in a plan, and how to print the full
  convention (`planners rule planners`).

## [0.16.2] - 2026-11-14

### Changed

- `planners index` with no `--cols` keeps the column set the index is already in, and
  writes the curated set for a new index. The lifecycle commands do the same when they
  refresh it. Before, each of them, and the `post-merge` hook, rewrote an index made
  with `--cols all` back to the curated columns. `--cols curated` narrows a wide index
- `planners retire` finishes an earlier run that wrote the plan and then failed to
  commit, as `block`, `implemented`, and `conclude` do, where it refused the plan as
  already closed. A `--note` of several lines nests its later lines under the Log entry
- `planners implemented` ends by asking for a push only where there is a remote to push
  to: with the PR wording for a GitHub origin and with plain wording for another forge or
  a bare remote. With no remote, or a single-branch one, it prints no push line
- `planners set-pr` with the URL the plan already records writes no second
  `PR opened` entry when only the spelling of the frontmatter differs

### Fixed

- The `concluded` field's schema description said it could be `null` when not
  applicable. It is never `null`: empty while the plan is open and a timestamp once
  the plan is closed, which is what `validate` enforces
- A subplan row added to an umbrella's table landed after a blank line left ahead of
  the end marker, outside the table
- The `planners subplans` listing lost its column alignment on `implemented`
- `planners log` reported a local path with the sentence punctuation that followed it
- `planners start` on a single-branch remote no longer reports `0 commit(s) unpushed`
  when the base is level with its upstream
- `planners finish` judged the wrong branch on the remote when another branch's name
  ended in the plan's (`a/fix` beside `fix`), and stopped on every run. Run from the
  plan's worktree, it named that worktree as the main checkout to run from
- `planners review --commit` accepts a Log that `planners log` added ahead of a
  `## Handoff` or `## Retrospective` in a plan that had no `## Log`. It refused that
  plan as changed outside its Log. A change beside the new Log, a removed Log, and a
  Log moved past another section are still refused
- `planners validate` checks for a stale index when a plan is named from inside
  `.planners/` (`validate .` run in `.planners/plans/`). It skipped the check there
- A `plan.md` that cannot be read, or is not UTF-8, is reported the way an unparseable
  one is. `validate`, `index`, and most lifecycle commands ended in a traceback
- `planners index` writes nothing in a repo with no `.planners/plans/` directory, and
  prints `no .planners/plans/; nothing to index`. The `planners-index` post-merge hook
  runs it after every clean merge, so a repo that carried the hooks before its first
  plan was left with an untracked `.planners/README.md` holding an empty table. A repo
  whose `.planners/plans/` exists and is empty still gets its index regenerated, and
  `add` and `finalize` still write the index with the first plan. A refused `add` or
  `finalize` no longer leaves an empty `.planners/plans/` behind
- In a repo whose mainline does not resolve (no `dev`, `main`, `master`, or
  `origin/HEAD`), `implemented` and `conclude` refused every plan with a branch,
  reading HEAD as detached, and `activate` logged its base as `a detached HEAD`
- `planners add --parent <N>` could hand out a sibling letter already held by a plan
  whose frontmatter does not parse
- `planners set-pr`, `activate`, `block`, `implemented`, `conclude`, and `retire` read
  `HEAD` to tell a run that failed to commit from a later edit. In a repo whose plans sit
  in a folder below the repository root that read found nothing, so a re-run took work that
  was already committed for a run that had failed to commit, and repeated or refused it
- `planners review --commit` found no changed Log in a repo whose plans sit in a folder
  below the repository root, and left the review's entries uncommitted
- In the same layout, `activate` and `start` counted the plan's own unpushed commits as
  other work, and `conclude` dated a plan from its last paperwork commit rather than its
  last work commit. `planners review` reported a symbol in a tracked file as missing

## [0.16.1] - 2026-11-13

### Changed

- Template maintenance: the repotemplates stamp moves to 0.15.0 (the `pyproject.toml`
  table is now `[tool.repotemplates]`), and the ruff pre-commit rev, the lock, the
  `setup-uv` pin, and the Dependabot guide link are bumped
- The command list in the CLI module docstring now names `block`, `log`, `conclude`, and
  `doc`. A paragraph of the planners rule is rewrapped, with its wording unchanged

## [0.16.0] - 2026-11-01

### Added

- `planners block <NNN>` marks a draft or active plan blocked, refreshes the index, and
  commits, in place of the hand edit the `update` skill described
- `planners finish <NNN> --print-merge` prints the merge command for the session to run,
  with the subject already formatted, and changes nothing
- `planners add ... --parent <N> --nested --needs <letter>` (repeatable) writes the
  subplan's `needs:` line, and refuses a letter that closes a cycle

### Changed

- `planners activate` returns a blocked plan on the branch it records, after an earlier
  activation, without the mainline guard, and logs `Reactivated`. The only route before
  was the mainline, where the new activation entry conflicted with the branch's Log at
  merge. Elsewhere a blocked plan is guarded as before
- Requires pkgskills 0.6.3. A `planners-validate` entry that `planners install` adds now
  says `stages: [pre-commit]`, so it no longer takes the config's `default_stages`.
  Entries already in a config stay as they are

### Fixed

- `planners install` no longer breaks a valid `.pre-commit-config.yaml` (`repos: []`, a
  key after `repos`, an unindented list), finds a hook entry however it is written instead
  of adding a duplicate, and keeps each line's own ending. A config it cannot safely add
  to is left alone with a note, and `install --check` says to add the entry by hand
- The `close` skill said a `finish` stop leaves the state as it was. The steps before
  the stop stay done, and it now says so. A branch that holds commits the base lacks,
  the stop that comes after the worktree is removed and the base is pulled, is back in
  its list of causes
- The planners rule said `--no-worktree` records a worktree; it records the main checkout
- `planners implemented` and `planners conclude`, re-run on a plan already `implemented`
  or `done` at HEAD, committed any uncommitted edit to its file under their own subject.
  They now refuse, and still finish a run whose own commit failed
- `planners activate` and `planners set-pr` did the same on a plan HEAD already has active
  on that branch, or with that URL. They now do nothing and leave the edit in place, and
  `planners start` stops on it as a dirty tree
- The merge command in `finish`'s stop message is now shell-quoted, so a branch name
  holding `$(...)` is safe to paste. The subject prints in single quotes
- `planners doc orchestrated-run` now covers a plan with no subplans, since the
  `implement` skill sends any plan there

## [0.15.0] - 2026-11-01

### Added

- `planners doc` prints a bundled reference document; `--list` names them

### Changed

- Requires pkgskills 0.6.1. `install --check` and the skill stub now give the plain
  `planners install` as the repair, and print the `--force` form only on an `overwrite:`
  line that names what it would replace. The stub changes with this, so `install --check`
  reads `drifted` until a plain `planners install` has run
- The planners rule is shorter: the nested-subplan authoring guidance, the index merge
  cases, and the close-out procedure each have one home (the `add`, `index`, and `close`
  skills), the rule describes the generated frontmatter and Log entries instead of
  reproducing them, and *Automation levels* says what each level adds and leaves the
  options to `planners permissions --help`
- The skill bodies no longer restate what the CLI prints or enforces: `start`'s step
  table, `finish`'s step list, and `conclude`'s dating rule are each a sentence, the
  `review` skill writes every Log entry through `planners log`, and the `backfill` skill
  points at the rule for the status glossary
- `planners permissions` is described as printing a profile unless `--apply` is given,
  which is what it does
- The guidance for an orchestrated run moved out of the `implement` skill into
  `planners doc orchestrated-run`, which a session prints when the user asks for subagents
  or a workflow. Sessions that do not fan out no longer load it

### Removed

- The unused `planners.cli.main` wrapper; the console script targets `planners.cli:app`

## [0.14.0] - 2026-10-31

### Added

- `planners start <NNN>` runs a plan's mechanical start-up steps in order: check the
  base, activate, ignore the worktree directory, create the branch and worktree, set
  the worktree up, and open the draft PR. Each prints `done`, `ran`, or `skipped` with
  the reason, and a re-run resumes where the last one stopped. It publishes no code:
  at each push it stops and prints the command to run, so the permission profile
  still governs it

### Changed

- Requires pkgskills 0.6.0. Upgrading needs no `--force`: a plain `planners install`
  refreshes files from any earlier release, and `install --check` exits 1 until it
  has run. That covers the stamp planners wrote before it adopted pkgskills, in either
  mode, so edits under that stamp are overwritten, a global install removes the repo's
  local copies, and an install removes a stamped `plan-files.md` from the scope it
  writes to. A file with any other stamp, or none, is still refused without `--force`
- `planners install` also writes the skill stub for Codex, at
  `.agents/skills/planners/SKILL.md` under the home directory or the repo. The stamp
  moves into the frontmatter `metadata`, so the rule file gains a frontmatter block
- The implement skill runs `planners start` instead of walking through its steps in
  prose
- `planners` refuses to run outside a git repository: it exits 1, changes nothing,
  and says so. A stray empty `.git` does not count. `install` is refused in every
  form, so a first install has to run inside a repository, and `install --check`
  no longer sends a session outside one to a repair that left `.gitattributes` and
  `.pre-commit-config.yaml` behind. `skill`, `rule`, `schema`, `validate`,
  `permissions`, and `--help` run anywhere, and `index`, `base`, and `remote` check
  the path they are given
- `planners activate` defaults the branch to `feature/<NNN>-<slug>`, so its
  suffix matches the plan's worktree, `.worktrees/<NNN>-<slug>`. It warns when
  `--branch` is ignored because the plan already records a branch
- `planners log` refuses a note that names an absolute or home-directory path
  (`/tmp/probe.py`, `~/scratch`, `C:\...`), so the append-only Log never needs a
  rewrite to remove one; `--allow-local-paths` overrides
- The implement skill says when to merge the base: once, before the final
  checks, with the commit they ran at named in the Log
- `planners validate` fails a plan whose `concluded` is earlier than its
  `created`, comparing instants across UTC offsets. `planners conclude` and
  `planners retire` write `created` when the date they read from git is older
  than the plan, so a plan written after its work can still close

### Fixed

- `planners log` refreshes a stale tracked index and commits it with the entry.
  A local merge's union-duplicated row, or an uncommitted `post-merge` repair,
  previously made the validate hook reject the Log commit

## [0.13.4] - 2026-10-20

### Changed

- Plan worktrees are named for the plan's directory, `.worktrees/<NNN>-<slug>`
  (e.g. `.worktrees/026-dependency-apply`), instead of the branch suffix. The
  activation Log entry, the `--worktree` default, the implement, update, and
  close skills, and the installed rules use the new name

## [0.13.3] - 2026-10-11

### Added

- `planners log <NNN> <note>` appends a Log entry stamped from the clock and
  commits it. It takes a nested subplan (`005d`), reads a multi-line note from
  stdin with `-` (later lines nest under the first), and has no option that
  sets the time
- `planners conclude <NNN>` closes a finished plan as `done`: `concluded` from
  the authored date of the branch's last work commit (not the plan's own
  paperwork after it), `null` for a `branch` or `pr` never filled (`--no-pr`
  forces `pr: null` for a local merge), a refreshed index, and a
  `plan [close]` commit

### Changed

- The `update`, `close`, `implement`, `add`, and `review` skills and the plans
  rule write Log entries and `concluded` through `log` and `conclude` instead
  of telling the agent to type a timestamp
- Nested subplan letters start at `a` and follow creation order. `a` is no
  longer held back for an investigation, so `add --parent <NNN> --nested`
  gives the first subplan `a`, and an investigation takes the next free letter
  like any other step

## [0.13.2] - 2026-10-10

### Changed

- The plans rule says to record what the user said as the decision it set, in
  the plan's own voice
- The `close` skill's minimal review gate no longer asks for a paired
  regression test with each fix
- The skill bodies read more plainly, with the same instructions. Four
  ambiguous passages now match the CLI: which `single-branch` push publishes
  and which is rejected (`implement`), plan identity from the directory name
  (`backfill`), the index sort direction (`index`), and the draft PR on GitHub
  only (`pipeline`)

## [0.13.1] - 2026-10-09

### Security

- `planners remote` masks a credential in `origin`'s URL (an HTTP(S) userinfo,
  or any password part) before printing it, including in `--json`
- The remote classifier never passes `ssh -G` a host starting with `-`, and
  ends `ssh`'s options with `--` before the host, and skips `ssh` entirely
  when an override already decides the kind
- `finish` and `implemented` shell-quote the `git merge`, `git push`, and
  `git log` commands they print to paste, so a branch name holding `$(...)` or
  `;` cannot run anything when the line is pasted

## [0.13.0] - 2026-10-09

### Added

- `planners remote` classifies `origin` as `github`, `single-branch`,
  `other-forge`, `bare`, or `none` from its URL and `gh`'s configured hosts,
  without contacting it; `[remote] kind` in a committed `.planners/config.toml`
  overrides the built-in host table for every clone, and
  `git config planners.remoteKind` for one clone

### Changed

- `implemented` no longer requires the feature branch to have an upstream when
  `origin` is not GitHub
- `finish --no-pr` on a single-branch remote takes the local merge as the merge
  and leaves the base unpushed, since that push publishes into the live document
- The `implement`, `close`, `update`, and `pipeline` skills skip the draft PR
  off GitHub, close through the no-PR path, and ask before pushing the base to
  a single-branch remote

## [0.12.1] - 2026-10-09

### Fixed

- `finish` judges the remote branch by the tip `ls-remote` reports and deletes
  it under a lease on that tip, so a push made after the last fetch stops the
  deletion instead of being lost.
- Lifecycle commits (`add`, `finalize`, `activate`, `set-pr`, `implemented`,
  `retire`, and `finish`'s index commit) take only their own files; anything
  else already staged stays staged and out of the plan's commit.
- `implemented` refuses on a branch other than the one the plan (or the
  subplan, or its umbrella) records.
- `finalize` validates each staged plan before moving any, so an invalid
  value such as an unparseable `created` leaves the batch in staging.
- `retire` refuses an umbrella whose subplans cannot be read, instead of
  treating them as finished.
- `review` ignores fenced example `Review:` markers in a Log, and subplan table
  updates ignore fenced example tables between the markers.
- Setting a frontmatter key that a hand edit left twice rewrites the first
  line and drops the later copy, which the parser would otherwise read.
- `validate` reports a missing or unreadable file as a violation (and in the
  `--json` document) instead of crashing.
- `add` and `finalize` take the next plan number from the directory names, so
  a plan whose frontmatter does not parse keeps its number instead of having
  it reused.
- A timestamp with no UTC offset is read as UTC everywhere. `review` and
  `finalize` read it in the machine's local zone, so their order could differ
  from the index's and from one machine to another.

## [0.12.0] - 2026-10-09

### Added

- `planners validate --json` prints one JSON document on stdout: each plan's
  path, its parsed frontmatter and title (`null` when the frontmatter does not
  parse), and its violations, plus subplan errors, stale index files, and an
  `ok` that agrees with the exit code. A caller can read plans through the CLI
  instead of carrying its own copy of the frontmatter parser.

## [0.11.0] - 2026-10-09

### Added

- An `implemented` status: the implementation is finished and pushed, and
  its PR waits on review. It is open, sorts after `active` in the index, and
  an umbrella cannot close or retire over a subplan in it.
- `planners implemented <NNN>` flips an active plan or nested subplan to
  `implemented`, logs how many commits the branch carries past its base,
  commits on the feature branch, and takes the PR out of draft. It refuses
  while the branch has uncommitted or unpushed work, and on the mainline or a
  detached HEAD. A re-run finishes a run whose commit failed.
- `planners activate` appends a standard Log entry naming the branch, the
  base and commit, the worktree, and the PR. `--worktree <path>` records a
  repo-relative worktree, and `--no-worktree` the main checkout.
- `planners set-pr` appends a `PR opened` Log entry.
- `planners finish <NNN>` runs the cleanup after a closed plan's branch is
  merged, from the main checkout. It removes the worktree (running
  `.planners/hooks/pre-worktree-remove` first), pulls the base, deletes the
  branch on the remote and locally when the base contains it, commits a stale
  plan index, and re-installs any hook whose `INSTALL_PYTHON` points into
  `.worktrees/`. It stops on a branch that is not merged yet (printing the
  merge command), a worktree with uncommitted changes or commits the base
  lacks, a hand-edited plan index, or a refused call, and a re-run skips the steps already done. The
  merge itself stays the session's own `gh pr merge` or `git merge`, so the
  automation level still governs it.

### Changed

- The `close` skill's last step is now: commit and push the closing edit, merge,
  then `planners finish`. The `close` and `pipeline` skills and the rule say
  that the session runs every cleanup step itself, and hands one to the user
  only after a call to it was refused.
- `planners activate` returns an `implemented` plan to `active` on its
  feature branch, without the mainline guard, and logs `Reactivated`.
- `planners review` includes `implemented` plans by default and treats them
  as work in progress, like `active` and `blocked`.
- The `implement` and `pipeline` skills end with `planners implemented`, and
  `close` accepts an `implemented` or `active` plan.

### Fixed

- `planners review` passes a plan's branch or PR to `gh pr view` after
  `--`, so a value starting with `-` is read as the target, not a flag.

## [0.10.0] - 2026-10-09

### Added

- `planners review` reports what changed in the repo around each plan, and
  writes nothing. For each open plan (`active`, `draft`, and `blocked` by
  default; `--status/-s` selects others or `all`, and a plan number selects
  one) it lists the commits and tags since the plan was created or last
  reviewed, the backticked paths and `module.function` names the plan
  mentions with whether each still exists and what changed it, the other
  plans it names with their status, and for an active or blocked plan its
  branch, worktree, and PR state, judged at the branch tip. A summary table
  by status opens the report. `--json` emits it for the new `review` skill,
  with a `now` timestamp to stamp Log entries with; `--stale-days` sets when
  an idle branch is flagged. Missing `gh`, a missing remote, or a shallow
  clone reports the affected fields as unknown. A repo on the legacy
  `docs/plans/` layout is refused.
- `planners review --commit` commits the Log entries a review wrote, as
  `plan [review]: <N> plans`, on the mainline only (`--allow-branch`
  overrides). It refuses when a changed plan file differs outside its Log or
  is an active or blocked plan.
- A `review` skill (`/planners review`): it checks each plan's claims against
  the code, gives a verdict (still open, narrowed, accounted for, moot, or
  unclear), appends a dated `Review: <verdict>.` Log entry that the next
  review starts its window from, and proposes retirements for the user to
  confirm. Active and blocked plans are only reported on, never edited.
- `planners activate` reports the base's unpushed commits after its commit:
  how many sit ahead of the upstream as last fetched, how many are the plan's
  own (every path under the plan's directory or the index), and how many are
  other, listed one per line. The `implement` skill reads that line to decide
  whether the push that follows needs confirming, instead of sorting the
  commits by eye. The report is withheld when the base has no upstream, and
  `--no-commit` prints none.
- The `close` skill has an explicit no-PR path: "no PR" merges the branch into
  the base with a local `git merge --no-ff`, records `pr: null`, and
  regenerates the index after the merge. When a PR already exists for the
  branch, the skill stops and asks whether to merge through it or close it
  unmerged, rather than reading "no PR" as "merge the PR". "minimal review"
  selects a lighter review gate (the project checks plus a diff skim, nothing
  posted) in place of the full review loop. `pipeline` names how a no-PR
  request meets its always-opened draft PR.

## [0.9.0] - 2026-10-06

### Added

- `planners validate --no-index` skips the stale-index comparison and checks
  frontmatter alone. Since 0.6.0 `validate` has also failed when a repo's
  `.planners/README.md` disagrees with its frontmatter, which is right for the
  repo's own hook but makes one unregenerated index abort a caller that
  validates plans across repos it does not maintain and cannot reindex.

### Changed

- The first nested `add` places the generated subplans table near the top of
  the umbrella's `## Plan` section, after its first subsection (the opening
  summary) or after the lead paragraph when there are none, instead of at the
  end of the spec. The table summarizes the steps, so it now comes before the
  decisions and risks it summarizes. An umbrella that already has a table, or a
  pre-placed pair of markers, is left where it is.

## [0.8.0] - 2026-09-29

### Added

- **Nested subplans.** A plan can be split into files under its own directory
  (`subplans/<letter>-<step>.md`) instead of into lettered sibling plans. Each
  subplan carries a minimal frontmatter (`status` and `branch`, with `pr`,
  `needs`, and `moved_to` optional) and stays out of the index. The rule and the
  skills make this the default shape whenever a plan is split; lettered sibling
  plans stay supported, on request.
- `planners subplans <NNN>` lists a plan's nested subplans and exits non-zero
  when the umbrella's table disagrees with the subplan frontmatter. `--write`
  regenerates the table's Status column between two marker comments,
  `--set <letter>=<status>` changes one subplan and the table in the same step,
  and `--require-closed` fails while a subplan is `draft`, `active`, or
  `blocked`. The commands that change a subplan (`--set`, `add --nested`, and
  `retire`) check everything that can refuse before they write, so a refusal
  leaves every file as it was.
- `planners add <slug> --parent <NNN> --nested` scaffolds a nested subplan and
  adds its row to the umbrella's table. It takes the next free letter from `b`;
  `--letter a` makes the investigation.
- `planners set-pr <NNN> <url>` records a plan's PR, refreshes the index, and
  commits.
- `planners retire <NNN>` closes a plan as retired: frontmatter, Log entry,
  index, and commit. `--into <NNN>` records where the work went. Given a nested
  subplan (`retire 012d --into 015`), it writes `moved_to` and updates the
  umbrella's table. It refuses an umbrella that still has a `draft`, `active`,
  or `blocked` subplan.
- A `blocked` status, for work that is waiting on a person. It is an open state:
  `concluded` stays empty, and it sorts after `active` in the index.
- `planners validate --subplans` also checks nested subplan frontmatter. It is
  off by default, so a plan with free-form files under `subplans/` keeps passing.
- The `implement` and `pipeline` skills carry guidance for an orchestrated run,
  used when the user asks for subagents or a workflow, and `implement <NNN><letter>`
  starts one nested subplan on its own.
- The rule documents a `## Handoff` section, between Log and Retrospective, for
  the state an effort is left in between sessions.
- The `implement` and `close` skills run a repo's `.planners/hooks/post-worktree`
  and `.planners/hooks/pre-worktree-remove` scripts when they exist.

### Changed

- `planners validate` with no argument validates the current directory. It used
  to exit with a usage error.
- `planners activate` prints the branch it recorded and the branch it committed
  on as two lines, where one line named only the recorded branch.
- `planners activate <NNN><letter>` on a nested subplan points to
  `planners subplans <NNN> --set <letter>=<status>`.
- The `close` skill refuses to close an umbrella with unfinished nested
  subplans, and confirms a merge with `git merge-base --is-ancestor` before it
  deletes the branch.
- The `implement` skill confirms before a push that would publish unpushed
  commits on the base, finds a base that lives in its own worktree, and creates
  the worktree under the main repo root.
- The length guidance applies to each file on its own: the umbrella, and every
  subplan.

## [0.7.0] - 2026-09-12

### Changed

- The prompt-packaging and install machinery now comes from
  [pkgskills](https://pypi.org/project/pkgskills/) (`>=0.5.1`), a new runtime
  dependency (it brings in PyYAML). `skill`, `rule`, `install`, and `permissions`
  are mounted from it; plan files, the index, and the lifecycle commands are
  unchanged. `pkgskills hosts` now discovers planners through the
  `pkgskills.hosts` entry point.
- **Every existing install reports `foreign` after upgrading, not `drifted`.**
  The generated stamp gains a `via pkgskills X` token, so a holder or rule written
  by an earlier release cannot be verified as generated. A bare `install` refuses
  to overwrite it; run `planners install --force` (`--local --force` for a
  per-repo install) once to replace both. The existing `.pre-commit-config.yaml`
  entries and `.gitattributes` line need nothing.
- `install --check` prints the pkgskills table: one row per artifact, one for the
  `.gitattributes` line, and a non-gating row per hook (`hook planners-validate`,
  `hook planners-index`), replacing the `holder:`/`rule:`/`gitattr:`/`hook:` lines.
- The generated `/planners` stub quotes its `name` and `description` frontmatter
  and uses the pkgskills dispatcher body; the rule is unchanged apart from the stamp.

### Removed

- `install --full`, `--no-activate`, and `--no-rule`. The hooks are always
  registered and the rule always written; instead of `--full`, run
  `uv add --dev pre-commit` once.
- The interactive confirmation before `install --force` overwrites a file; a bare
  `install` over a file it did not generate now refuses with a pointer to `--force`.
- `planners.get_skill` and `planners.list_skills` from the package's public API.

### Added

- `install` now wires a `planners-index` hook at `post-merge`, so the plan index
  is regenerated automatically after a merge instead of being left for whoever
  remembers. The `merge=union` attribute keeps a local merge from conflicting on
  the generated index, but can leave a row duplicated when both sides rewrote the
  same one — repairable only by regenerating from the plan files, and only after
  the merge, once both sides' plans are on disk. Until now that step was manual
  and its omission silent: a duplicated row surfaces as a `validate` failure some
  commits later, well after the merge that caused it. Registration is included —
  `pre-commit install` wires only the `pre-commit` hook, so activation now also
  runs `--hook-type post-merge`, without which the config entry would never fire.
  A config carrying only `planners-validate` predates this and has the new hook
  appended on its next `install`, leaving its committed entry untouched.

  Two limits, both documented in the generated rule: git skips `post-merge` when
  a merge stops on conflicts (finish it by hand and run `planners index .`
  yourself), and the regenerated index lands as an uncommitted change, since git
  writes the merge tree before the hook runs — commit it alongside.

## [0.6.1] - 2026-09-09

### Fixed

- `install` no longer raises on a `.gitattributes` it cannot read. The file was
  read unguarded on the write path while the matching check guarded the same
  read, so a repo whose `.gitattributes` was unreadable or not valid UTF-8 got a
  traceback out of `install` and a misleading `gitattr: missing` out of
  `install --check`. Both now report `unreadable` as its own status, and the
  file is left untouched — with or without `--force`, since every write either
  appends to or edits one line of text that was read, and there is none.

## [0.6.0] - 2026-09-09

### Fixed

- `dependabot.yml` now sets `target-branch: dev` for both ecosystems, so
  dependency-update PRs open against the active branch instead of `main`. They
  previously targeted the default branch, so each batch had to be retargeted by
  hand before it could merge into `dev`, and Dependabot resolved manifests
  against `main` rather than the tree the updates would merge into. Because
  Dependabot reads its config from the default branch, this takes effect once
  the change reaches `main`.

### Added

- `install` now gives the generated plan index its merge semantics: a
  `.planners/README.md merge=union` line in the repo's `.gitattributes`. A local
  merge whose two sides both added or closed plans used to conflict on the index
  and leave every repo to invent its own fix. `union` is a built-in git driver,
  so the one committed line is the whole fix — nothing to configure per clone,
  and it works in a fresh clone that has never run `install`. Other attribute
  lines are preserved; a line that names the index but says something else (such
  as a hand-rolled `merge=ours` stopgap) is reported rather than clobbered, and
  `install --force` rewrites it. Note that GitHub's server-side merge does not
  apply the attribute, so a PR can still report a conflict on the index; merging
  the base in locally now resolves it without hand-editing a generated file.
- `install --check` reports the attribute as a `gitattr:` line and gates on it,
  alongside `holder:` and `rule:`. It also prints a `hook:` line saying whether
  the `planners-validate` git hook is actually registered **in this clone** —
  per-clone state a fresh clone silently lacks, so a hook that never fires used
  to be indistinguishable from one that fires and finds nothing wrong. That line
  is reported, never gated: a consumer without `pre-commit` is correctly
  installed, just unguarded.
- `validate` now fails when the tracked index disagrees with the plan
  frontmatter it is generated from, naming `planners index .` as the fix. It
  works when handed individual plan files, which is how the pre-commit hook
  calls it. This is also the repair signal for the one thing `union` gets wrong:
  when both branches rewrote the *same* row, it keeps both, listing a plan
  twice. A repo with no index yet is not failed for its absence, and a legacy
  `docs/plans/` layout is left alone.

## [0.5.2] - 2026-09-08

### Added

- `activate` command — `planners activate 005` flips a plan to `active`, fills
  `branch:` (`feature/<slug>` by default, `--branch` to choose), refreshes the
  index, and commits `plan [activate]: 005 - <slug>`. Activation was the last
  lifecycle mutation still done by hand-editing frontmatter, which is why the
  mainline guard shipped in 0.5.0 could not cover it; it now carries the same
  guard and the same `--allow-branch` escape hatch as `add`. Closed plans
  (`done`/`retired`) are refused; a parked `inactive` plan may be reactivated.
  Takes a subplan reference (`005a`) as well as a plan number, and re-running it
  is a no-op unless an earlier run wrote the plan but failed to commit.

## [0.5.1] - 2026-09-08

### Fixed

- The publish workflow rejected the release wheel and never uploaded `0.5.0` to
  PyPI. `hatchling` is unpinned and now emits `Metadata-Version: 2.5`, which the
  twine bundled in `pypa/gh-action-pypi-publish` v1.14.0 (twine 6.1.0, packaging
  25.0) refuses. The action is pinned to v1.14.2 (twine 7.0.0, packaging 26.2),
  which accepts it. The break was latent since the backend started emitting 2.5 —
  it would have hit whichever tag came next, not something 0.5.0 introduced.

## [0.5.0] - 2026-09-08

### Added

- `base` command printing the repo's mainline branch — the branches a plan commit
  belongs on. `--all` lists every one in resolution order; it exits non-zero when
  no mainline resolves, so a script can branch on it.
- `add` and `finalize` now refuse to commit when `HEAD` is off the mainline,
  so a plan is recorded there even if the feature branch never merges. The
  accepted set is `dev` (when that branch exists) plus the repo's default branch.
  `--allow-branch` overrides the refusal for a repo whose mainline is not
  detectable by name.

### Changed

- The convention rule and the `add`/`implement` skills now state that plan
  commits land on the mainline before the branch or worktree is created, and
  point at `base --all` instead of assuming `dev`.
- Plan commit subjects are documented as naming the **slug**, not the title, so
  the hand-written `activate`/`close`/`retire` subjects match what `add` and
  `finalize` write. The convention is stated once in the rule.
- `close` returns to the mainline via `base` rather than a hardcoded `git
  checkout dev`, and its cleanup warning covers every mainline branch.
- The convention rule documents the subplan-only `sub:` key and its position in
  the frontmatter (directly after `slug`).

### Fixed

- The `add` skill's own title placeholders were Title Case while the same file
  required sentence case; its `## Umbrella + subplans` and `## Batch / deferred
  creation` sections also sat between steps 1 and 2, so the remaining steps read
  as part of batching. Steps 1–3 are now contiguous.
- The `implement` skill's worktree example named a `plan/<NNN>-<slug>` branch
  while the same skill derives `feature/<slug>`.
- `add` and `finalize` could commit a plan into a **different repository** than
  the one they ran in. An ambient `GIT_DIR` — which git exports to every hook it
  runs, so a hook or wrapper inherits it without anyone setting it — outranks the
  working directory, so the `plan [add]` commit landed in another repo's history
  while the plan files stayed uncommitted here. Every git shell-out is now pinned
  to an explicit repo root with the location variables stripped, including the
  hook-detection helpers and `pre-commit install`.

## [0.4.0] - 2026-07-09

### Added

- `permissions` command that maps an automation level (`none`, `assist`,
  `confirm`, `full`, with numeric aliases `0`-`3`) to the Bash allow-rules in
  `settings.json`, pre-authorizing the shell commands each level unlocks so the
  lifecycle skills prompt less. Grants are additive and never downgrade an
  existing `deny`/`ask` rule, and are mode-aware for global vs. local installs.
- `validate` check that flags malformed PR URLs in plan frontmatter.

### Changed

- The close-gate check now aligns with CI and points at the `permissions`
  command for reducing prompts.

### Fixed

- `permissions` apply is now a no-op when there is nothing to add.
- Fixed the pipeline review-gate note prose wrap.

## [0.3.1] - 2026-06-28

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

---
id: 35
slug: list-command
status: done
branch: feature/list-command
created: 2026-12-29T13:46:24-08:00
concluded: 2026-12-29T13:54:38-08:00
pr: https://github.com/gitronald/planners/pull/90
---

# Add a list command that prints a repo's plans in the terminal

## Plan

### Goal

`planners list` prints a repo's plans as a table in the terminal: number, status,
branch, and title. Today the table exists only as the generated
`.planners/README.md`, whose rows are markdown links and are hard to read outside a
renderer. `planners index` writes that file and prints no table, and `planners review`
reports the evidence around each plan, which is more than a lookup needs.

### Interface

```bash
planners list                      # open plans in the current repo
planners list -s all               # every plan
planners list -s draft -s blocked  # by status (repeatable)
planners list ~/repos/example      # another repo
planners list --json               # JSON in place of the table
```

```
plan  status   branch                title
012   active   feature/example-work  Do the example work
014   blocked  feature/other-work    Wait on a decision
015   draft    -                     Write up the next thing
```

### Decisions

1. **Open plans by default.** With no `--status`, list the statuses `review` covers by
   default: `active`, `implemented`, `blocked`, and `draft`. Closed plans soon
   outnumber open ones, and a full listing buries them. `-s all` lists every plan,
   `inactive` ones included
2. **The index's order.** Rows go through `index.sort_plans`, so the table and
   `.planners/README.md` agree: active first, closed last
3. **The repo is an optional path argument**, as in `planners index`, default `.`. The
   command joins `_NOT_GUARDED` and calls `_require_repository` on that path itself,
   because the group's guard checks only the working directory
4. **A path with no `.planners/plans/` is an error.** It exits 1 and names the directory
   it looked in. Run from a subdirectory of a repo, "no plans" would be false
5. **An empty result is not an error.** When plans exist and none match, say so, name
   `-s all`, and exit 0. With `--json`, print `[]`
6. **`--json` prints an array of `PlanMetadata.to_record()`**, the existing record
   shape, in the table's order. Warnings go to stderr, so stdout stays valid JSON
7. **Reads only.** No index refresh and no commit
8. **Titles are not truncated.** A long one wraps in the terminal, and piped output
   keeps the full text

### What to reuse

- `_collect_metas` reads the plans, and skips an unreadable one with a warning
- `index.sort_plans` orders them
- `review` parses `--status` inline (`all`, repeats, an invalid value). Move that into a
  helper both commands call, with `review`'s behavior and messages unchanged
- `review.DEFAULT_STATUSES` is the default set. Use it, and do not write a second list
- `_STATUS_WIDTH` and the padding in `subplans` are the precedent for aligned output. No
  table library is needed

### Implementation order

1. Tests first, in `tests/test_cli_list.py`: the default set, `-s` once, repeated, and
   `all`, an invalid status, the order against `sort_plans`, column alignment, a plan
   with no branch, a lettered sibling plan, the path argument from outside a repo, no
   `.planners/plans/`, no match, an unreadable plan, `--json`, and that the working tree
   is unchanged after a run
2. Move the `--status` parsing out of `review` into the shared helper, with the existing
   review tests passing unedited
3. Add the command to `planners/cli.py`, beside `index`
4. README: a line in the Usage block, and `list` wherever the text names the commands
   that take a path. Check whether the `planners` rule should point to it
5. Changelog entry under `[Unreleased]`

### Risks

- **The table shows this checkout's copy.** An open plan's later status changes land on
  its feature branch, so the mainline can list a plan as `active` that its branch has
  marked `implemented`. Say so in the help text. Reading other branches is out of scope
- **The name shadows a builtin.** A function named `list` in `cli.py` would break the
  `list[str]` annotations in that module. Name it `list_plans` and register it with
  `@app.command(name="list")`

### Out of scope

- Listing several repos at once
- Rows for nested subplans, which `planners subplans <NNN>` prints
- Color, paging, and a choice of columns

## Log

- **2026-12-29T13:48:35-08:00** — Activated.
  - Branch: `feature/list-command`
  - Base: `dev` at `dc0707b`
  - Worktree: `.worktrees/035-list-command`
  - PR: pending
- **2026-12-29T13:51:06-08:00** — Added `planners list` with its tests, after moving the `--status` parsing out of `review` into a helper both commands call; the review tests pass unedited. The `planners` rule now names `list` among the commands that check the path they are given, and points to it for lookups. The full suite (925 tests), ruff, and pyrefly passed on this change. The activation commit had to be made with the repo's own version (`uv run planners`): the installed 0.19.1 renders the index without the branch links added since, and the validate hook rejects that.
- **2026-12-29T13:51:12-08:00** — PR opened: https://github.com/gitronald/planners/pull/90
- **2026-12-29T13:51:16-08:00** — Implemented: 4 commits ahead of `dev`.
- **2026-12-29T13:54:38-08:00** — Reviewed PR #90 and fixed what it found, before the merge.
  - Review follow-up: three findings, all actioned, each with a regression test in `tests/test_cli_list.py`. `list` said "no plans" when every plan was unreadable, and now says "no readable plans". `list --json` depended on the output encoding and raised an error on a non-UTF-8 one, and now escapes non-ASCII text as `review --json` does. The `--status` help was written by hand in both `review` and `list`, and is now built from the statuses themselves. No conscious no-ops.
  - The table itself still prints titles as written, so a title the terminal's encoding cannot hold is an error there.
  - The full suite (929 tests), ruff, and pyrefly passed on this change.

## Retrospective

- The plan's decisions held: the command shipped with the interface, order, and default set as written, and none was reopened
- Moving the `--status` parsing first, with the `review` tests unedited, showed the move changed nothing. The help text beside it was copied instead of shared, and the review caught that
- `_collect_metas` drops an unreadable plan, so an empty result has two causes. A command that reports on an empty result has to tell them apart
- JSON output should keep the default ASCII escaping: it is valid in any output encoding, and `review --json` already did so
- The installed `planners` lagged the repo, whose index format had changed, so lifecycle commits here had to run through `uv run planners`

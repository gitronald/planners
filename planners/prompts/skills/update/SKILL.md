---
name: update
description: Update a plan's lifecycle state — activate, log, or transition status. Maps "abandon" to retired.
metadata:
  version: "1.0.0"
---

# update — lifecycle transitions

Set a plan's `status` in frontmatter and refresh the index. There is no
checklist file to tick. Parse the plan number or path from the request, then
infer the action from the user's words or the plan's current state.

| Action | Triggers | Effect |
|--------|----------|--------|
| **activate** | "start", "activate", "begin" | `{cli} activate {NNN}` — on the mainline |
| **implemented** | "implemented", "ready for review", "work is done" | `{cli} implemented {NNN}` — on the feature branch |
| **reactivate** | "back to work", "review asked for", the first change asked for on an `implemented` plan | `{cli} activate {NNN}` on an `implemented` plan, once per review round — on the feature branch |
| **log** | "log", "note", "update" | Append a dated entry to the `## Log` section |
| **handoff** | "update the handoff", "leave this for the next session" | Rewrite `## Handoff`, then `{cli} handoff {NNN}` |
| **close** | "close", "finish", "done", "complete" | Hand off to `/planners close` (review gate, merge, cleanup) |
| **block** | "block", "waiting on", "stuck on" | `{cli} block {NNN}`; say what it waits on |
| **retire** | "abandon", "drop", "cancel", "retire", "supersede" | `{cli} retire {NNN}` |

An abandon, drop, or cancel request maps to `status: retired` (neutral terminal
closure) — there is no separate failed status.

## Steps

### 1. Find the plan

Glob `.planners/plans/{NNN}-*/plan.md`. Read its `# Title`, current frontmatter, and
whether a `## Log` section exists.

A reference with a letter that matches no plan directory (e.g. `012d`) names a
**nested subplan**, `subplans/d-*.md` inside umbrella `012`. Its status changes
go through `{cli} subplans`, not a hand edit:

```bash
{cli} subplans 012 --start d          # draft to active, committed
{cli} subplans 012 --finish d         # to done, with its Log entry on stdin
{cli} subplans 012 --set d=blocked    # every other change of status
```

Each changes the subplan's frontmatter, which is the status of record, and
regenerates the umbrella's table in the same step. `--start` commits both files.
`--finish` leaves them to ride with the last commit of the work, unless
`--commit` is given. `--set` commits nothing. `--start` and `--finish` refuse off
the branch of the work, and a commit by either refuses while another subplan has
a status that is not committed, naming the files to commit first. Several
`--set` options are applied together or not at all, and a file with no
frontmatter is refused rather than given one. The subplan's log entries go in
its own `## Log`.
`retire`, `set-pr`, and `implemented` take the lettered reference directly
(`{cli} retire 012d --into 015`).

### 2. Apply the action

**Activate** — run `{cli} activate {NNN}` (`--branch <name>` to override the
derived `feature/<NNN>-<slug>`; a branch the plan already records is kept, and
`--branch` then only warns). It sets `status: active`, fills `branch` if empty,
appends the activation entry to the Log (branch, base and commit, worktree, PR;
`--worktree <path>` or `--no-worktree` when the work is not in
`.worktrees/<NNN>-<slug>`), refreshes the index, and commits
`plan [activate]: {NNN} - <slug>`. **It commits on the mainline**, before the
branch or worktree exists, and refuses if HEAD is elsewhere. `{cli} base --all`
prints the branches that qualify, so switch to one first rather than reaching
for `--allow-branch`. Do not hand-edit the frontmatter for this; the CLI owns
it. When `{cli} remote` says `single-branch`, do not follow it with a routine
`git push` of the base: that push publishes into the live document, so show the
ahead count and ask.

**Implemented** — once the work is finished, committed, and pushed, run
`{cli} implemented {NNN}` on the feature branch, then `git push`. It sets
`status: implemented`, appends `Implemented: <n> commits ahead of <base>` to the
Log, refreshes the index, commits `plan [implemented]: {NNN} - <slug>`, and
takes the PR out of draft. It refuses a plan that is not `active`, and it
refuses a branch with uncommitted or unpushed work, naming which. It runs only
on the feature branch, never the mainline. Off GitHub (`{cli} remote` is not
`github`) a branch with no upstream is not refused, since there is no PR to see
it, and on a `single-branch` remote only uncommitted changes are checked.
`implemented` closes nothing; that stays with `/planners close`.

**Reactivate** — when review asks for more work on an `implemented` plan, run
`{cli} activate {NNN}` on the feature branch. The return from `implemented` is
not guarded, and it logs a short `Reactivated` entry rather than a second
activation entry. A nested subplan returns with
`{cli} subplans {NNN} --set <letter>=active`, and `--start <letter>` then commits
the change.

One reactivation covers the whole review round. A further change asked for on
a plan that is already `active` is a commit, a push, and a Log entry, with no
status change. Mark it `implemented` again when the reviewer says the round is
done, not after each follow-up, and not at all when the next request is the
close, which takes an `active` plan.

**Log** — run the command; do not write the entry by hand:

```bash
{cli} log {NNN} "<note>" --summary "<brief summary>"
```

It appends `- **<now>** — <note>` under `## Log` (creating the section before
`## Handoff` and `## Retrospective` when absent), with `<now>` read from the
clock as the entry is written, and commits `plan [log]: {NNN} - <brief
summary>` (the slug when `--summary` is left out). No option sets the time:
an entry is dated when it is written. For a nested subplan pass
`{NNN}<letter>`, and the entry goes in the subplan's own Log. For a note of more
than one line, pass `-` and give it on stdin. The first line is the entry's
sentence, and each later line is indented under it as written, so `- ` lines
become sub-bullets:

```bash
{cli} log {NNN} - --summary "<brief summary>" <<'EOF'
<sentence>
- <detail>
EOF
```

`--no-commit` writes only. Use it for an entry that records a change you are
about to commit, and commit the plan file with that change, so the entry and
the change are one commit:

```bash
{cli} log {NNN} "<note>" --no-commit
git add <the changed files> .planners/plans/{NNN}-<slug>/plan.md && git commit -m "<the change>"
```

The committing form is for an entry with no change beside it: a decision, an
answer, a result. There is no mainline guard: a Log entry belongs on
the feature branch, with the work. When the tracked index is stale (a local
merge left a duplicated row), the command refreshes it and commits it with the
entry. An index that was already regenerated and left uncommitted (a
`post-merge` repair, or `{cli} index .` run by hand) goes into the same commit.
It refuses a note that names an absolute or home-directory path; describe the
file, or copy it into the plan's directory as a sidecar (`--allow-local-paths`
overrides).

**Block** — set `status: blocked` for work that is waiting on a person: a
decision, a manual check, access only they have. It is an open state, so
`concluded` stays empty.

- **A plan:** write what it waits on, and who, in the plan's `## Handoff`
  section, then run `{cli} block {NNN}` on the plan's feature branch, or on the
  mainline for a plan with no branch yet. It sets `status: blocked`
  from `draft` or `active`, refreshes the index, and commits
  `plan [block]: {NNN} - <slug>` with the plan file as it stands, so the Handoff
  goes in with it. `block` has no guard and commits on whatever branch it runs on.
  When the wait is over, run `{cli} activate {NNN}` in the same place to set it
  back to `active`. On the branch the plan records, after an earlier activation,
  that is not guarded and logs `Reactivated`. Anywhere else it carries the mainline
  guard and writes a new activation entry, so do not block and reactivate on the
  mainline a plan whose feature branch has Log entries: the new entry conflicts
  with them when the branch merges.
- **A nested subplan:** `{cli} subplans {NNN} --set <letter>=blocked`. Write
  what it waits on in the Note column of its row in the umbrella's table, by
  hand: the command writes the Status column and no other. When the wait is a
  question, write it in the umbrella's `## Handoff`, give its number in the Note
  (`question 2`), and make both edits and the status change together, since a
  question that only the Handoff records does not stop the subplan. Commit
  `plan [block]: {NNN}<letter> - <step>`. When the wait is over, clear the Note by
  hand and set the status back: `--set <letter>=draft` for a subplan that had not
  started, which `--start` then takes, or `--set <letter>=active` for one that
  was under way, whose change `--start` commits. `activate` does not take a
  nested subplan.

**Retire** — run `{cli} retire {NNN}`, with `--into <NNN>` when the work moved
to another plan and `--note "<sentence>"` for why. It sets `status: retired`,
fills `concluded` from the authored date of `HEAD` (or `created`, when that date
is older than the plan), writes `null` for a
`branch`/`pr` that was never filled, appends the Log entry, refreshes the index,
and commits `plan [retire]: {NNN} - <slug>`. Do not hand-edit the frontmatter
for this; the CLI owns it. The Log entry already says "Retired. The work moved
to plan NNN.", so `--note` carries the reason and does not repeat that. A nested
subplan keeps an empty `branch`, which for it means the umbrella's branch.

`--into` names a plan that exists **on the branch where `retire` runs**. A
follow-up plan made during the work is added on the mainline, as every plan is,
so from a feature branch it is not there yet. The order is:

1. Add the follow-up plan from the base's checkout (`{cli} add <slug>`).
2. Merge the base into the feature branch (`git merge --no-ff <base>`), from the
   feature branch's worktree.
3. Retire with `--into`, from that worktree. `retire` refuses an umbrella that
   still has a `draft`, `active`, `implemented`, or `blocked` nested subplan:
   finish each, or retire it first (`{cli} retire {NNN}<letter>`).

**Handoff** — for an effort that spans sessions, keep a `## Handoff` section
between Log and Retrospective, **rewritten in place**: the one exception to
append-only, because it describes the present and the Log keeps the history.
*Handoff* in the planners rule lists what it holds (`{cli} rule planners` prints it).
Commit the rewrite with `{cli} handoff {NNN}`, which writes the subject
(`plan [handoff]: {NNN} - <slug>`) and commits on the current branch. It refuses
when the plan file changed anywhere outside the section: commit that change first,
or commit the two together with the work they belong to. A nested subplan has no
Handoff of its own; the umbrella's covers it.

**Close** — defer to `/planners close`, which runs the review gate and merge.

### 3. Refresh the index

```bash
{cli} index .
```

Commit the regenerated `.planners/README.md` if the status change moved the row.
`activate`, `implemented`, `block`, `retire`, and `set-pr` refresh and commit the index themselves, so
this step is for the hand-written actions.

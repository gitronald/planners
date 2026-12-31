---
name: close
description: Close a finished plan — review gate, final log, retrospective, frontmatter, merge, and cleanup.
metadata:
  version: "1.0.0"
---

# close — finish a plan end to end

Run a final review, document what happened, set the closing frontmatter, refresh
the index, then merge the PR branch and clean up. Parse the plan number or path
from the request.

The default close merges through the plan's PR. Two phrases in the request
change the steps, and each is read literally rather than reinterpreted:

- **"no PR"** (or "merge locally", "just merge into dev") selects the **no-PR
  path**: the branch is merged into the base with a local `git merge --no-ff`,
  the PR steps are skipped, and `pr: null` is recorded. *Merging the existing
  PR* is not a no-PR close, however similar the outcome. See *The no-PR path*
  for the steps and for the rule when a PR already exists.
- **"minimal review"** selects the **minimal review gate** in step 2: the
  project checks and a diff skim, with nothing posted. It replaces the
  review → post → fix → verify loop, not the gate itself; a close never merges
  unreviewed.

Both can be combined ("no PR, minimal review, just merge into dev"). When the
request is silent, run the default.

**The remote can select the no-PR path too.** Run `{cli} remote` in step 1. Any
kind other than `github` has no PR to merge through, so it takes the no-PR path
without the user saying "no PR", and the gate summary says so ("origin is
single-branch: closing through the no-PR path"). On a `single-branch` remote,
the push of the base in the no-PR step 6 publishes into the live document:
show what it would publish and ask before running it. `{cli} finish` takes the
local merge as the merge there, so it does not need that push to clean up, and
it says the base was left unpushed.

## Steps

### 1. Read the plan and gather context

**This session runs the close to the end, `{cli} finish` included.** Do not end
the turn with a cleanup command for the user to run. Reach the plan's worktree
with a subshell (`(cd .worktrees/<NNN>-<slug> && ...)`), not a bare `cd`, from
the first command on. A session whose shell is already in the worktree runs
`{cli} finish {NNN}` from there: it moves to the main checkout itself.

Read the plan's `# Title`, `status`, `branch`, and existing Log/Retrospective.
The status is normally `implemented`, set by `{cli} implemented` when the work
was pushed and the PR left draft. An `active` plan is accepted too: it skipped
that step, and the gate below takes its PR out of draft. Any other status is not
ready to close; stop and say which it is.
Run `git log --oneline` for recent commits and `git diff --stat HEAD`; if there
are uncommitted changes, stop and tell the user.

**An umbrella does not close over unfinished subplans.** For a plan with nested
subplans, run:

```bash
{cli} subplans {NNN} --require-closed
```

It exits non-zero and lists every subplan that is `draft`, `active`,
`implemented`, or `blocked`, and any row where the umbrella's table disagrees
with the subplan frontmatter. Refuse to close while it fails. Resolve each listed
subplan by finishing it or moving it:

- **Finished** — its checks ran and passed, and
  `{cli} subplans {NNN} --finish <letter> --commit` records it, with its Log
  entry on stdin, and commits it, since the work is already committed. It takes
  an `active` or `implemented` subplan. For a `draft` or `blocked` one whose work
  is in fact done, run `{cli} subplans {NNN} --set <letter>=active` first; the
  one commit then carries both changes.
- **Moved** — a step that waits on people (a decision, a manual check, someone
  else's input) often outlasts the code and is carried to a follow-up plan. Its
  subplan closes as `retired` with `moved_to`:
  `{cli} retire {NNN}<letter> --into <follow-up NNN>`. The follow-up plan is
  added on the mainline and merged into the feature branch first, or `--into`
  does not find it; `{cli} skill update` gives the order. A step that was partly
  done closes as `done`, with what moved named in the table's Note column. The
  subplan's Log maps each open item to its place in the follow-up. The follow-up
  plan lists what it inherits, and sorts the inherited "not verified" items into
  those it will check and those it leaves open.

### 2. Review gate (review → fix → verify) — MANDATORY, BEFORE MERGE

Do not merge — `gh pr merge` or a local `git merge` alike — until this gate has
run and every finding is fixed or recorded as a conscious no-op. Running the
review and resolving its findings is what gates the merge; **posting the review
to the PR is best-effort** — a blocked post never stalls the close.

**Minimal review.** When the user asked for a minimal review, the gate is:

1. the full check gate below (lint, format check, type check, tests), run until
   clean;
2. a skim of the branch's diff against the base (`git diff <base>...HEAD`) for
   anything the checks cannot see: a leftover debug line, a path or name that
   is machine-specific, a plan file edit that was not meant to ship.

Nothing is posted and no review skill runs. Fix what the skim finds at the
source, or record an intentional skip as a conscious no-op, as the full gate
does. Unlike the full gate, a fix here needs no paired regression test. Say in
the final log entry that the review was minimal, and at whose request. The user
chooses the lighter gate; it is never the default, and a session does not
downgrade to it on its own.

```bash
gh pr list --head "$(git branch --show-current)" --state open --json number --jq '.[0].number'
```

- Review the PR diff with the project's review skill (`/code-review`, or
  `/review PR <number>`).
- Post it: `gh pr comment <number> --body-file <file>`. Under Claude Code's
  auto-permission mode, the classifier often **blocks** this self-authored
  external write (closing a plan doesn't obviously request posting a comment).
  If it's denied, don't retry or stall — surface the review inline and note it
  wasn't posted, then carry on. The `assist` profile
  (`{cli} permissions --level assist --apply`) pre-authorizes `gh pr comment`
  and `gh pr ready`; `gh pr merge` is irreversible and stays behind the
  classifier below the `full` level (see *Automation levels* in the planners
  rule).
- Fix actionable findings at the source, each with a paired regression test.
  Record intentional skips as conscious no-ops.
- Run the full check gate until clean, then commit fixes and push. **Mirror the
  repo's CI** so a green local run can't fail CI — for this repo that is
  `uv run ruff check . && uv run ruff format --check . && uv run pyrefly check &&
  uv run pytest` (the `ruff format --check` is easy to omit locally and is the
  usual reason CI fails a run that passed on the machine).
- `gh pr ready <number>` — `{cli} implemented` usually did this already. Run it
  for a plan that skipped that step (still `active`); it is harmless on a PR
  that is already ready. It is also a self-authored write, so the classifier can
  block it the same way. If it's denied, don't retry in a loop: report that the
  PR is still a draft and stop before the merge (a draft can't be merged). The
  user can mark it ready by hand.

### 3. Final log entry

If commits (including review fixes) are not yet in `## Log`, append an entry
with `{cli} log`, which stamps it from the clock and commits it. If the gate
produced fixes, include a **"Review follow-up"** sub-entry: what was raised,
what was actioned (with tests), what was a conscious no-op. A note of more than
one line goes on stdin, and each line after the first nests under it:

```bash
(cd .worktrees/<NNN>-<slug> && {cli} log {NNN} - --summary "final log" <<'EOF'
<what the commits did>
- Review follow-up: <raised>, <actioned, with tests>, <conscious no-ops>.
EOF
)
```

Never write the entry's timestamp by hand, and never back-fill entries from
commit times.

### 4. Handoff and retrospective

For an umbrella with nested subplans, run `{cli} subplans {NNN} --open` first: it
prints, by letter, what each subplan's Log leaves open.

If the plan has a `## Handoff` section, bring it current, rewriting it in place:
every open question is answered (with the answer and its date beside it) or
handed to another plan by name, and what is still not verified is said in those
words. A plan does not close with a question nobody owns.

Append a concise `## Retrospective` (3–6 bullets): what went as planned vs.
changed, key decisions, and what would help next time. Insight, not a summary.

### 5. Closing frontmatter and index

Check `pr:` first. `implement` records it with `{cli} set-pr` when the PR
opens, so it is usually filled already; when it is not, run `{cli} set-pr {NNN}
<url>` with the URL from `gh pr list --head "$(git branch --show-current)"
--state all --json url --jq '.[0].url'`. Then, on the feature branch:

```bash
(cd .worktrees/<NNN>-<slug> && {cli} conclude {NNN})
```

It sets `status: done`, fills `concluded` from git (the authored date of the
branch's last work commit, never earlier than `created`), writes `null` for a
`branch` or `pr` never filled, refreshes the index, and commits
`plan [close]: {NNN} - <slug>` with the plan file as it stands, so the Handoff
and Retrospective from step 4 go in with it. Do not write `concluded` by hand.
On the no-PR path pass `--no-pr`, which writes `pr: null` even when a PR was
opened and then closed unmerged in favor of the local merge (see *The no-PR
path*). It refuses a plan that is not `active` or `implemented`, an umbrella
with an unfinished subplan, and a HEAD off the plan's recorded branch; when its
commit fails (a rejecting hook), fix the cause and run it again.

### 6. Commit, then merge and finish

The session runs this step itself, start to finish. See *Who runs the
cleanup* below.

First push the closing commit `conclude` made on the feature branch. Reach the
worktree with a subshell, so the session's shell stays on the main checkout:

```bash
(cd .worktrees/<NNN>-<slug> && git status --short && git push)
```

Then merge the PR and finish:

```bash
{cli} finish {NNN} --print-merge   # prints the gh pr merge command; run that
{cli} finish {NNN}
```

`--print-merge` fetches nothing and changes nothing, and the command it prints
carries the repo's merge subject, `merge: PR #<N> - <branch>`, with the branch cut
with a trailing `...` past 60 characters. It reads the PR from the plan and asks
GitHub nothing, so for a PR from a fork, put `<owner>/` before the branch in the
subject. Leave out `--delete-branch`, as the printed command does. On some
`gh` versions it removes the branch's worktree as well, and `finish` deletes the
branch itself. Right after a push, GitHub can report a PR as not mergeable while
it recomputes. Poll `gh pr view <N> --json mergeable,mergeStateStatus` until it
reads `MERGEABLE`, then merge.

The merge is the session's own command, not part of `finish`, so the
automation level still governs it: below `full`, it goes to the permission
prompt or the classifier.

`finish` does the rest in order and prints a line per step: it confirms the PR
reads `MERGED` (else it stops and prints the merge command), checks the worktree
has nothing uncommitted and no commit the merged base lacks, runs
`.planners/hooks/pre-worktree-remove` when the repo defines one, removes the
worktree, checks the base out and fast-forwards it, deletes the branch on the
remote and then locally (each only when the base contains it, never with `-D`,
never a mainline), commits the plan index when the merge left it stale (it does
not push: run `git push` when it says it committed), and re-installs any
`.git/hooks/` hook whose `INSTALL_PYTHON` points into `.worktrees/`.

**When `finish` stops**, it exits 1 and names what to look at: an unmerged
branch, a worktree with uncommitted changes or commits the base lacks, a branch
that holds such commits, an uncommitted edit to the index, or a refused `git` or
`gh` call. The steps before the stop stay done, and the one it stopped on is left
undone: a branch that holds such commits stops it after the worktree is removed
and the base is pulled. Deal with what it names, then run `{cli} finish {NNN}`
again; each step already done is skipped.

Report: review run, plan closed, PR merged, and what `finish` printed.

### Who runs the cleanup

- **The session runs every cleanup step itself.** None of them needs a
  decision, and the review gate has already passed.
- **Hand a step to the user only after a call to it was refused**, and quote the
  refusal. Never hand one off because a block seems likely.
- **`finish` needs no change of directory.** Run from the plan's worktree, it
  moves to the main checkout before it removes anything, so a shell that ended
  up in the worktree, or a session told to stay there, is no reason to hand it
  off. The shell's directory is gone afterwards; run the next command from the
  main checkout. It stops when the `{cli}` that runs is the one installed in the
  worktree (`uv run {cli}` there), and prints the command to run instead: run it.
- **Keep the shell on the main checkout.** Reach the worktree with a subshell
  (`(cd .worktrees/<name> && ...)`) or a pathspec, not with a bare `cd` in the
  persistent shell. After a bare `cd`, the harness can report the worktree as
  the session's working directory for the rest of the session.

## The no-PR path

Used when the user asks for it, or when `{cli} remote` reports a kind other
than `github` (see the opening). Steps 1 through 5 run as written, with step 2
at whichever gate the user chose, minus the PR steps:

- **In the gate**, there is no PR to look up, none to post the review to, and
  none to mark ready. The full gate on this path is review -> fix -> verify
  with the review surfaced inline, and the `gh pr list`, `gh pr comment`, and
  `gh pr ready` calls are skipped.
- **In step 5**, skip the `pr:` check. There is no URL to record, and
  `conclude --no-pr` writes `pr: null`.

What changes after that is step 6, and one check that comes before anything
else.

**When a PR already exists, stop and ask.** This check is for a `github` remote,
where the user asked for the no-PR path. Any other kind has no PR, and `gh`
cannot ask it, so skip the check there. Before any step, look:

```bash
gh pr list --head "$(git branch --show-current)" --state open --json number,url
```

If that returns a PR, the request and the state disagree: "no PR" was asked for,
and a PR is open. Do not pick for the user, and do not merge the PR as if that
were what "no PR" meant. Ask which they want, naming both:

- **merge via the existing PR** — the default close from step 2 on, with the
  PR URL kept in `pr:`; or
- **close the PR unmerged and merge locally** — the steps below, with
  `pr: null`; the PR itself is closed in step 6, once the gate has passed.

Either answer is fine; the point is that the instruction and the action match.
Ask before step 1, but do not close the PR yet: a gate that finds a blocker
can still end the close, and a PR closed early with a "merging locally"
comment would then say something false.

**Step 6 on the no-PR path.** Which pushes and pulls run depends on the remote,
so read the row for the kind `{cli} remote` printed in step 1:

| Remote kind | Closing commit on the feature branch | Base, before the merge | Base, after the merge |
|---|---|---|---|
| `github`, `other-forge`, `bare` | `git push` | `git pull` | `git push` |
| `single-branch` | no push: the remote takes no feature branch | `git pull` | `git push` only once the user has agreed to it |
| `none` | no push | no pull | no push |

Push the closing commit on the feature branch where the row says to, as in
step 6 (`conclude --no-pr` made it in step 5). Then, when the user chose to
close an existing PR unmerged, close it now:

```bash
gh pr close <number> --comment "Closing unmerged; the branch is merged locally into $({cli} base)."
```

Then, from the **main checkout**, merge the branch, push, and finish. Leave out
the `git pull` and the `git push` where the row says to:

```bash
git checkout "$({cli} base)" && git pull
{cli} finish {NNN} --no-pr --print-merge   # prints the git merge command; run that
git push
{cli} finish {NNN} --no-pr
```

On a `single-branch` remote the push of the base is a publish into the live
document, as the opening says: show what it would publish, ask, and run it only
on a yes. `finish` does not wait for it. With no remote (`none`) both commands
fail, since there is nothing to pull from or push to.

For a merge made without a PR, the printed subject names the branch, cut with a
trailing `...` past 60 characters. The plan records `pr: null`, which takes the
no-PR path without the flag; the flag says so out loud. `finish` checks that the
base's upstream contains the branch, and stops with the merge command if it
does not. On a `single-branch` remote, and with no remote, it checks the local
base instead. The rest is the same as step 6: the worktree, the branches, the
index, and the hooks.

The index is marked `merge=union`, so the local merge does not conflict on it,
and `finish` regenerates and commits it when the merge left it stale.

Report: review run (and at which gate), plan closed, branch merged locally with
no PR (or: existing PR closed unmerged, then merged locally), branch and
worktree cleaned up.

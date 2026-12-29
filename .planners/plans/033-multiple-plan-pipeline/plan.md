---
id: 33
slug: multiple-plan-pipeline
status: draft
branch:
created: 2026-12-08T03:09:05-08:00
concluded:
pr:
---

# Drive several plans through one pipeline

## Plan

### Background

Four related draft plans were taken through one pipeline, in one orchestrating
session, in a repo that uses planners. Each plan had its own branch, worktree, and
PR. The session ran five stages over the four: an investigation of each plan while
it was still a draft, the implementation, a review of each by a worker that had not
written it, a fix round, and one review across all four. It then stopped at one
review gate for the four. Every stage but the last fanned out to one subagent per
plan.

The run worked, and each stage changed the result. The `pipeline` skill and
`planners doc orchestrated-run` describe one plan. Reading the run back against
them gives the places where the session had to invent a step, or where time went.
Plan 032 does the same for an umbrella's nested subplans run in order. The two
runs share problems (shared files, a stale Handoff, a summary collected by hand),
and this plan says where one decision should serve both.

- **Parallel branches that each append to a numbered record cannot pass alone.**
  The repo keeps an append-only log whose entries are numbered, with a test that
  the numbers have no gap. Three plans each added one entry. The orchestrator gave
  out the numbers up front, and the branches holding the second and third failed
  the suite until the first was merged into them. Plan numbers have `add --defer`
  and `finalize` for this. A repo's own numbered records have nothing, and the
  session did not see the collision until the workers reported it
- **The fix was to chain the branches, and the tool knows nothing of a chain.**
  Each branch took the one before it by a merge. `start` bases a plan on the
  mainline only. Nothing records that a plan's branch holds another plan's, so the
  merge order lived in the orchestrator's notes. A chain also changes what a plan's
  diff and PR show, and `conclude` on an earlier plan edits a file the later
  branches hold a copy of
- **A fix round on a chain costs one full check per branch, in sequence.** The
  review across plans produced fixes for all four branches. Each fix had to land
  on its own branch, then travel up by merges, with the suite run at every tip,
  since every intermediate merge must pass. Four rounds ran one after another
  where independent branches would have run at once
- **Several plans edited one document.** Each brief named the rows and sections
  its plan owned, and that kept the merges small. It did not cover the sections
  nobody owned (a sources list, a summary table), which went stale until the
  review across plans, and it did not stop one plan's section from contradicting
  another plan's record. Plan 032 found the same with subplans, and its decision 6
  tests a split for shared files
- **A sealed record was reviewed after it was sealed.** The repo's checks fail an
  unsealed log entry, so each worker sealed its entry before `implemented`, and
  the review came after. Every entry then took review fixes by a withdrawal and a
  second commit. The brief had told workers to leave entries unsealed, written
  without first reading what the repo's checks allow
- **An investigation stage has no place in the lifecycle.** The session ran each
  plan's first step as a read-only subagent on the draft, from the main checkout,
  and logged the result on the mainline before `start`. It changed all four plans.
  The spec stays as written, so the Log entry and the spec then disagreed, and
  every later brief had to say which governs. The implementing workers and the
  reviewers later found errors in all four investigations. Nothing marks a
  logged figure as a lead that has not been re-derived
- **`start` stops on the orchestrator's own log commits.** Logging to draft plans
  on the mainline, then starting the plans, met the check for unpushed plan
  commits on the base each time
- **A worker on a feature branch cannot add a plan.** One plan's work was to
  design two later plans. `add` refuses off the mainline, so the worker wrote the
  bodies to scratch files, and the orchestrator added them and later replaced
  their bodies with the reviewed versions. A plan never points at a scratch path,
  so the hand-over had no durable record
- **A hand-off between plans was written and never delivered.** One plan's
  Handoff gave an item to another plan. The receiving plan had no record of it,
  and its own text listed the subject as out of scope. A branch edits only its own
  plan, so the delivery is the orchestrator's, and nothing prompted it. The review
  across plans caught it
- **Work that outlasts the merge has no owner.** Two of the four plans ended with
  a step that waits on something outside the run (later data, a reply from a
  person). A plan closes when it merges. The choice was a follow-up plan or a
  line in a closed plan's Handoff, and the tool offers neither by name
- **One gate for several plans.** The `pipeline` skill pauses at a review gate
  for its plan. The session put one question to the user for four plans, with an
  order of merges and six decisions. When the user paused the run there, the
  state lived in the session, four Handoffs, and scratch files. A new plan was
  written to hold it
- **The review across plans found what no single review could.** Its findings
  were between the plans: the undelivered hand-off, a code path one plan's record
  missed and another plan's design would have used, and a term used in two senses
  on one generated page. It found nothing broken in the combined code. No stage in
  the `pipeline` skill is this one
- **The briefs repeated what a reviewer should not report.** Each review brief
  carried a list of known states (the gap in the numbered log, the sealed entries).
  Without it, every reviewer would have reported them
- **The orchestrator's shell moved.** A `cd` into a worktree inside a compound
  command left the session's shell there, three times. The orchestrated-run doc
  says to use a subshell. The slip is easy to make
- **`log` refused a note that named an API endpoint path.** The check for absolute
  paths reads any token starting with a slash as one
- **Subagents' side effects were audited by hand.** Each report was asked to list
  refused commands and actions beyond reading. One investigator had tried a
  recursive delete in its scratch directory, which the harness refused. The
  orchestrator learned of it only from that agent's report

### Decisions

1. **A run over several plans gets its own plan.** `planners doc orchestrated-run`
   gains a section for a run over more than one plan. The orchestrator adds a run
   plan first, which lists the plans, the stages, and the merge order, and whose
   Handoff is the run's state at every stage boundary. A paused run then resumes
   from that plan. Plan 032's decision 4 (a subplan boundary is a stopping point)
   is the same rule for an umbrella, and the two share their wording
2. **`start` can base a plan on another plan's branch.**
   `planners start <NNN> --on <MMM>` creates the branch from plan MMM's branch and
   records `base_plan` in the frontmatter. `finish --print-merge` refuses while the
   base plan is not `done`, and prints the order. The index shows the chain
3. **A collision check before parallel work starts.** The orchestrated-run doc
   says to ask, for each set of plans run at once: which files more than one plan
   edits, and whether any plan appends to a numbered or ordered record. Shared
   documents get named owners by section, with the unowned sections given to the
   last plan in the order. A numbered record means the plans are chained, or the
   record is added after the merges. This is plan 032's decision 6 applied across
   plans, and the test lives once, in the `add` skill, with both docs pointing to it
4. **An investigation is a logged stage with a status of its own.** The `pipeline`
   skill names an optional first stage, run on a draft. `planners log` gains
   `--kind investigation`, which marks the entry, and the skill says what such an
   entry is: a lead that governs where it contradicts the spec, and whose figures
   are re-derived before they are used. `start` does not stop on unpushed commits
   that are `plan [log]` commits alone; it pushes them or says so
5. **A note for another plan is a command.** `planners note <NNN> --to <MMM>`
   records the item in plan NNN's Log and writes a pending note file under
   `.planners/`, off both plans' files. On the mainline, `planners note --deliver`
   appends each pending note to its plan's Log and removes the file. `conclude`
   refuses while a plan has an undelivered note
6. **A plan body written off the mainline has a place.** A worker stages a new
   plan with `add --defer --allow-branch`, which writes under `.planners/staging`
   on its branch. `finalize` on the mainline, after the merge, numbers it. The
   reverse case (the plan is needed before the merge) stays the orchestrator's
7. **The pipeline names two more stages.** A review by a worker that did not write
   the work, with its fix round, and, for a run over several plans, one review
   across them after the fix rounds. The doc gives the brief for the second: read
   every plan's Handoff and Log, and look for hand-offs not received, terms used
   in two senses, records one plan's change bypasses, and sections nobody owns
8. **Work that outlasts the merge is named at the gate.** The `close` skill's gate
   asks, for each step that waits on something outside the run, who owns it: a
   follow-up plan, added before `conclude` so the closing Handoff can name it, or
   an accepted gap. `conclude` prints a reminder when the Handoff says "waits on"
   and names no plan
9. **Shared brief text ships with the package.** `planners doc worker-brief`
   prints the parts every brief in this run repeated: where to work, the commands
   a worker must not run, the report's form (refused commands and actions beyond
   reading included), and a "known, do not report" section to fill. The
   orchestrated-run doc says to read the repo's own checks before writing a brief
   that tells a worker what state to leave a record in
10. **`log` accepts an endpoint path.** The path check refuses a token that
    resolves under a home or root directory on the machine, or begins with a known
    root (`/home`, `/Users`, `/mnt`, `/tmp`), not every token with a leading slash

### Shared with plan 032

- The stopping-point rule (decision 1 here, decision 4 there)
- The shared-files test (decision 3 here, decision 6 there)
- A collected summary of what each unit left open: plan 032's
  `subplans <N> --open` reads subplan Logs. The same reader, given a list of plan
  numbers, serves a run over several plans (`planners open <NNN> <MMM> ...`)
- Whichever plan is implemented first builds the shared part, and the other
  uses it

### To check first

- What `start` does today when the current branch is another plan's branch
- Whether `add --defer` works off the mainline, with or without `--allow-branch`
- Whether `finish` and `conclude` on a chained plan leave the later branches
  mergeable, with a test that builds a two-plan chain
- The run that prompted this plan is not closed. Its remaining steps (four
  closes in chain order) are a test of decisions 2 and 8, and what they show is
  added to the Background before this plan is activated

### Order

1. The checks above
2. Decisions 1, 3, 7, 8, and 9: doc and skill text, with `planners install`
3. Decisions 4 and 10
4. Decision 2
5. Decisions 5 and 6
6. Tests for each command, the changelog, and the guide's command table

### Open questions

1. Whether a run plan is a plain plan or an umbrella whose rows are other plans.
   An umbrella's table would hold the statuses, which plan 032's decision 3 wants
   out of the Handoff
2. Whether decision 5's pending notes are worth a new directory, or a note is
   only printed for the orchestrator to log
3. Whether a chain is something to support (decision 2) or to steer away from:
   decision 3 could say that plans which append to one numbered record run in
   sequence, each merged before the next starts
4. Whether the investigation stage belongs in `pipeline` or in a skill of its own

### Out of scope

- An umbrella's nested subplans; plan 032
- Running the workers: models, fleets, and billing are the session's
- A repo's own numbered records: the collision check names them, and the repo
  numbers them

## Log

- **2026-12-11T09:54:31-08:00** — The run that prompted this plan closed on 2026-12-11: a new session resumed it from its run plan three days after the pause, put the gate's decisions to the user, and closed the four chained plans in order. What the closes showed, for the Background and the checks under To check first.
  - Decision 1 held. The new session had only the run plan and each plan's own Handoff, and needed nothing from the paused session. The run plan's table of branch tips let it confirm in one command that nothing had moved.
  - A chain closes cleanly with one rule: merge the mainline into the next branch before writing that plan's closing entries. `conclude` on an earlier plan edits a file the later branches hold a copy of, and in all three later closes that merge had no conflict, since the later branches had not touched the file. `finish` deleted each earlier branch though later branches still held its commits, and did not stop. So decision 2's refusal (no merge while the base plan is not done) matches what worked; the merge-in step is what the tool could print or run.
  - The forge and the local merge disagreed on the index. Before any close, the forge reported two of the four PRs as conflicting and a local merge of each was clean: the index is marked for a union merge, which the forge does not apply. After the mainline was merged into a branch, its PR read as mergeable. A session reading only the forge's state would have gone looking for a conflict that the documented step already clears. The close skill could say that a conflict reported on the index alone is expected before the merge-in.
  - Decision 8 worked as written, done by hand: the follow-up plans were added on the mainline before the first `conclude`, and each closing Handoff names its plan. Two things it does not cover. One follow-up plan took steps from two closing plans, so "a follow-up plan" is not one per plan. And an action the closing plan described and did not run (a rewrite of shared data that needs the user's go-ahead) is a third kind beside "waits on later data" and "waits on a person": it became a draft plan of its own.
  - The run plan's list of decisions went stale while the run was paused. One of its six questions (push a commit in another repo) had no action left by the resume: the commit was already on that repo's remote. The session asked the user before checking. The orchestrated-run doc could say: on resume, check each listed decision against the current state before asking it.
  - The decisions were not all the gate's. Two of the six belonged to later work (a threshold to set once data exists, a rule in a not-yet-run plan). The question dialog takes four questions, which forced the sort: four were asked, and the two went to the plans that own them. A run plan's decision list could separate what the merge waits on from what is held for a named later plan.
  - The close skill has no words for a gate that ran on an earlier day. Step 2 says no merge before the review gate; here the reviews and fix rounds were recorded three days before, and the only change since was the mainline merged in. The session reran the project checks at each merged tip, ran no second review, and said so in each final Log entry. The skill could name this case: a recorded gate stands if the branch has gained nothing but the mainline, with the checks rerun.
  - Sections of a shared document that no plan owned were fixed on the last branch of the chain, before its close. That is decision 3's rule (unowned sections go to the last plan in the order) and it cost one small commit.
  - The orchestrator's shell moved again, twice, on a command that began with a change of directory into a worktree, within an hour of reading the lesson in the run plan. Writing the rule down did not prevent it. A command that runs something in a plan's worktree by plan number, from the main checkout, would remove the reason to change directory at all.
  - Four closes took four full check runs in sequence, each after its merge-in. With the suite at about a minute and a half that was not the cost here; on a slow suite it is the cost of a chain at the close as well as in the fix rounds.
  - Another session added a plan on the mainline during the closes. Nothing collided: the index regenerated at each merge-in.

## Handoff

- **State:** draft. Written from one run that is paused at its review gate
- **Next:** the checks under *To check first*, after the prompting run closes and
  its last lessons are added
- **Open questions:** the four above

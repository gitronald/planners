---
id: 32
slug: umbrella-run-cost
status: implemented
branch: feature/032-umbrella-run-cost
created: 2026-12-08T01:45:31-08:00
concluded:
pr: https://github.com/gitronald/planners/pull/95
---

# Cut the cost of running an umbrella's subplans in order

## Plan

### Background

One umbrella of ten nested subplans was run in order, in one session, on one branch
with one PR, in a repo that uses planners. The run finished and its checks passed,
and it took far longer than the work in it. Reading the run back against the `add`
and `implement` skills and the rule gives nine places where time went. Some are
things the text already asks for and the session did not do, which says the text is
easy to miss or the step is awkward. The rest are things the text does not cover.

- **An early subplan built a bridge that the last one tore down.** A subplan added a
  compatibility layer, with its checks and tests, so that part of the change could be
  left to the final subplan. The final subplan removed the layer and rewrote those
  tests. Run straight after the early one, it would have made the layer unnecessary.
  The `add` skill says to split by order when order and workstream disagree. It has
  no test for this case
- **Four subplans edited the same documents.** The guides, the READMEs, and the
  changelog were rewritten each time the code under them moved. The skill's suggested
  arc ends with documentation. The split had a documentation subplan in the middle
  of the order, and every code subplan after it went back through the same files
- **Three commands and up to two hand-written commits per subplan.** A subplan is
  activated with `subplans --set` and a `plan [activate]` commit the session writes,
  logged with `log`, and set `done` with `subplans --set` again. Over ten subplans
  the activation commit was skipped twice, so those status changes rode in a later
  subplan's log commit, and most Log entries were committed alone, though the
  `implement` skill says an entry rides with the change it describes
- **A Handoff rewrite has no commit subject.** The rule names two subjects a session
  writes by hand. A rewritten Handoff is neither, and the session made one up in the
  tool's format, which the rule forbids
- **The Handoff was stale for the whole run.** It was written at the split, listed
  every subplan as not started, and was next touched at the end. The session's
  context was compacted partway, and the resume came from the session's own summary,
  not from the plan. The Handoff also restated statuses the generated table holds
- **Nothing says where an umbrella run may stop.** The `implement` skill says to
  work through the subplans in order. Ten ran in one session
- **A held question did not hold.** The Handoff recorded a question about a name,
  with a note to ask before the subplan that used the name. That subplan was
  activated and built with the question open, and the name was changed afterwards
  in a review round, across code, tests, and documents. `blocked` exists as a status,
  and nothing ties a question to the subplan it stops
- **Nothing was exercised for real until every subplan was done.** The work could
  not be run end to end from a worktree, and nested subplans land through one PR, so
  the later subplans were built on earlier ones that had only passed tests. Two of
  the early subplans stood alone and could have merged first
- **The end-of-run summary was collected by hand.** What was not verified, what was
  deferred, and what was left open sat in ten subplan Logs. The final Handoff and
  the report to the user were assembled from memory and rereading

### Decisions

1. **One command starts a subplan and one finishes it.**
   `planners subplans <N> --start <letter>` sets it `active`, regenerates the table,
   and commits `plan [activate]: {NNN}<letter> - <step>`. It refuses while a subplan
   in its `needs` is not `done`, and while the subplan is `blocked`.
   `planners subplans <N> --finish <letter>` takes the Log entry on stdin, sets the
   subplan `done`, and regenerates the table. By default it leaves the plan files
   uncommitted, to ride with the work's last commit, and prints the `git add` line;
   `--commit` commits them alone under a subject the tool writes. `--set` stays for
   every other status change
2. **A Handoff rewrite gets a command.** `planners handoff <NNN>` commits the plan
   file under a subject the tool writes, and refuses when anything outside the
   Handoff section changed. The rule's list of tool subjects gains it
3. **The Handoff names the next step, not the statuses.** The rule and the `add`
   skill say that an umbrella's Handoff points to the subplan table for status and
   holds only what the table cannot: the next subplan and why, the questions, and
   what is not verified. `--finish` prints a reminder when the Handoff's text names
   the subplan just finished as the next one
4. **A subplan boundary is a stopping point.** The `implement` skill says an
   umbrella run may end a session after any `--finish`, once the Handoff is current
   and pushed, and that a run of more than a few subplans should. It says what the
   next session starts from: `planners subplans <N>` and the Handoff
5. **A question that stops a subplan blocks it.** When a Handoff question must be
   answered before a subplan starts, the subplan is set `blocked` when the question
   is written, with the question's number in the table's Note column. `--start`
   refuses a `blocked` subplan and prints the Note. No parsing of the Handoff's prose
6. **The split is checked for throwaway work and shared files.** The `add` skill's
   *What goes where* gains three tests to run before a split is committed:
   - For each subplan, whether a later one deletes what it builds. If so, move the
     later one up or merge the two. A bridge kept on purpose is a numbered decision
     in the umbrella, with what it costs
   - Which files more than one subplan edits. Documents that describe the finished
     state go in one last subplan, and the code subplans change only docstrings and
     help text
   - Where the branch could merge and be used. When later subplans rest on behavior
     that cannot be exercised from a worktree, the order marks a landing point: the
     subplans before it take a sub-branch and a PR of their own, or the umbrella
     names the step that exercises them and who runs it
7. **One command collects what the subplans left open.**
   `planners subplans <N> --open` prints, by letter, the lines each subplan's Log
   holds under *Deferred*, *Gaps*, *Not verified*, and *Surprises*, for the Handoff
   and the report at the end. It reads the headings the `add` skill suggests and
   says which subplans have none

### To check first

- Whether `planners implemented` on an umbrella looks at its subplans. If it does
  not, it warns when one is `draft`, `active`, or `blocked`
- Whether `planners log {NNN}<letter>` without `--no-commit` writes the subject the
  rule gives for a nested subplan, so `--finish --commit` can share that code

### Order

1. The checks above
2. Decisions 3, 4, 5 (the text), and 6: skill and rule wording, with `planners
   install` to regenerate the installed copies
3. Decision 1, with decision 5's refusal in `--start`
4. Decisions 2 and 7
5. Tests for each command, the changelog, and the guide's command table

### Open questions

1. The subject `--finish --commit` writes. `plan [log]: {NNN}<letter> - <step>` is
   what a subplan's Log commit reads today; a `plan [done]` subject would say more
   and is a new form
2. Whether `--finish` should refuse, not remind, when the Handoff still names the
   finished subplan as next
3. Whether decision 4 gives a number ("after three subplans") or leaves it to the
   session

### Out of scope

- Subplans fanned out to subagents; `planners doc orchestrated-run` covers that
- Lettered sibling plans
- Changing the default that nested subplans land through one PR

## Log

- **2026-12-30T14:23:53-08:00** — Activated.
  - Branch: `feature/032-umbrella-run-cost`
  - Base: `dev` at `5aad9ee`
  - Worktree: `.worktrees/032-umbrella-run-cost`
  - PR: pending
- **2026-12-30T14:24:07-08:00** — Run as a pipeline. No review or close was named, so the defaults apply: one full review by a worker that did not write the code, a stop for the owner's approval, then the close through the PR into dev. Open questions 1 to 3 were not answered before the start; the work takes a reversible default for each and lists it in the Handoff for that stop.
- **2026-12-30T14:27:07-08:00** — Ran the plan's first checks against the code at `eeef996`, and reread its claims there.
  - `planners implemented` on an umbrella never reads its subplans. `conclude` and `retire` refuse over an unfinished one, so `implemented` gets the warning the plan describes, for one that is `draft`, `active`, or `blocked`.
  - `planners log {NNN}<letter>` already commits `plan [log]: {NNN}<letter> - <step>`, so `--finish --commit` shares that code, along with the check for local paths and the repair of a stale index.
  - The rule names two subjects a session writes by hand, as the plan says, but there is a third: the `update` skill gives `plan [block]: {NNN}<letter> - <step>` for a nested subplan set to `blocked`. The rule will list it. The hand-written `plan [activate]` subject goes away, since `--start` writes it.
  - The guide's command table is the Usage section of `README.md`.
  - The base has not moved since the activation. The suite passes there: 940 tests, coverage 95%.
  - Open questions, with the default taken for each: (1) `--finish --commit` keeps the `plan [log]` subject, which exists already; (2) `--finish` reminds and does not refuse, as decision 3 says; (3) the skill says that a run of more than a few subplans should stop at a boundary, with no fixed number, as decision 4 says.
- **2026-12-30T14:27:28-08:00** — PR opened: https://github.com/gitronald/planners/pull/95
- **2026-12-30T14:31:27-08:00** — Added `planners subplans <N> --start <letter>` and `--finish <letter>` (decision 1), with the refusal of a `blocked` subplan (decision 5) and the Handoff reminder (decision 3).
  - Departures: the commands' text is in the same commit as the commands, not in a commit ahead of them, so the skills never describe a command that does not exist. The order of the plan's steps 2 to 4 changes with it.
  - Added beyond the spec: `--start` refuses under an umbrella that is not `active`, and on a branch other than the one the umbrella or the subplan records. The main checkout's copy of the umbrella reads `active` too, so without the check a session there would commit the change to the mainline.
  - Added beyond the spec: `--start` on a subplan that `--set` made `active`, uncommitted, makes the commit. It is the way past a refusal when the user says to, and no session writes a `plan [activate]` subject by hand any more.
  - Added beyond the spec: `--finish` takes `--allow-local-paths`, since it shares the refusal `log` has.
  - A `retired` subplan in `needs` counts as not `done`, as the plan words it, and the refusal says to take it out of the `needs:` line.
  - The reminder reads the first list item or paragraph of the Handoff that has the word "next" and a subplan's reference. A wording it does not read gives no reminder.
- **2026-12-30T14:41:00-08:00** — Added `planners handoff <NNN>` (decision 2), which commits a rewritten Handoff as `plan [handoff]: {NNN} - <slug>` and shares the comparison `review --commit` uses. It also refuses when the Handoff did not change, and a plan file that is not committed yet.
- **2026-12-30T14:41:32-08:00** — Added `planners subplans <N> --open` (decision 7). It reads an item by its first words, as a list item or as a heading, leaves out one that says only "none", and exits 1 when a subplan cannot be read, since the list is then incomplete.
- **2026-12-30T14:42:00-08:00** — `planners implemented` on an umbrella now warns when a nested subplan is `draft`, `active`, or `blocked`, and marks the plan all the same. A subplan file that cannot be read gets a warning too.
- **2026-12-30T14:42:28-08:00** — Wrote the text for decisions 3, 4, and 5 into the rule and the `add`, `implement`, and `update` skills. The step that opens the Handoff's next line is shown as `**Next:** ` and the subplan's reference, the form the reminder reads.
- **2026-12-30T14:43:06-08:00** — Read the diff back against the plan. One fault found and corrected, with a test: `--finish --commit` on a subplan that `--set` had marked `done` dropped the note and said it was already written. It now writes the entry unless the subplan's Log has gained one since `HEAD`.
- **2026-12-30T14:43:50-08:00** — Ran the full checks at `8a22901`, with `dev` unmoved since the activation, so there was no base to merge.
  - `ruff format --check`, `ruff check`, `pyrefly check`, `planners validate .`, and `pytest` all exit 0: 1025 tests, coverage 95.6%.
  - Not verified: listed in the Handoff.
- **2026-12-30T14:43:52-08:00** — Implemented: 12 commits ahead of `dev`.

## Handoff

The seven decisions are built, in the order the Log gives, and wait for the review.
Decision 3's reminder, the refusals, and `--open` were also run by hand in a throwaway
repository.

**Next:** the owner's review, then the close through the PR.

### Questions for the owner

The run took the default beside each. All three can still be changed on the branch.

1. The subject `--finish --commit` writes. Default: `plan [log]: {NNN}<letter> - <step>`,
   the subject a subplan's Log commit already has. A `plan [done]` subject would be a new
   form, and changing to it later is one line and its mentions in the text.
2. Whether `--finish` refuses when the Handoff still names the finished subplan as next.
   Default: it prints a reminder, as decision 3 says. The reminder reads prose, so a
   refusal would sometimes stop on a sentence it misread.
3. Whether the stopping point has a number. Default: none. The `implement` skill says that
   a run of more than a few subplans should end a session at a boundary, as decision 4 says.

### Not verified

- The text has not been followed by a session running a real umbrella from start to end.
- Installed copies of the two rules, on any machine. They are generated by
  `planners install` and change after the next release, not at the merge. `install` was not
  run here, since it would have written unreleased text outside the repository.

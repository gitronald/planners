---
id: 23
slug: index-branch-link
status: done
branch: feature/023-index-branch-link
created: 2026-11-12T13:28:43-08:00
concluded: 2026-12-13T12:25:48-08:00
pr: https://github.com/gitronald/planners/pull/88
---

# Link each open plan's feature-branch copy from the index

## Plan

### Goal

While a plan is open, its live copy is on its feature branch: the Log entries,
the Handoff, and the status changes land there, and the mainline's copy goes
stale until the merge. The generated index (`.planners/README.md`) links only
the mainline copy. Give each open plan a second link, to the plan file on its
feature branch on GitHub, so the mainline index reaches the live copy in one
click.

### Background

- The `Activated.` Log entry records the worktree as a text path
  (`Worktree: .worktrees/<slug>`), with no link. That stays as it is.
- An earlier attempt, never committed, added a `WorktreePlan` line to that entry: a
  relative Markdown link into the worktree. No relative link resolves both
  from the main checkout and from inside the worktree, since the worktree's
  copy of the file sits two levels deeper. `.worktrees/` is gitignored, so the
  link was dead on GitHub from the start and dead locally once `finish`
  removed the worktree, and it stayed in the plan's Log for good. This plan
  replaces that attempt. Its diff is kept beside this plan as
  `worktree-plan-link.patch` (against `92d5fe3`, 0.13.2a0; it no longer
  applies to `dev`), for its tests of relative-link depth and its rule-doc
  wording.
- A link to the index instead of the Log entry fixes the permanence: the
  index is regenerated on every lifecycle change, so the link goes away when the
  plan closes. A GitHub URL instead of a relative path fixes the resolution:
  it is the same from every checkout, the worktree, GitHub, and another
  host's clone.

### Decisions

1. **The link is a GitHub blob URL on the plan's branch.**
   `https://github.com/<owner>/<repo>/blob/<branch>/.planners/plans/<dir>/plan.md`,
   where `<branch>` is the frontmatter `branch` and `<dir>` the plan's
   directory. It opens the pushed state in a browser, not the local file: an
   unpushed edit is not shown. A local worktree link was considered and set
   aside; it works only from the main checkout.
2. **It sits in the Plan cell, after the title link**, which stays the
   mainline link and keeps working everywhere:
   `[Title](plans/031-x/plan.md) · [branch](https://github.com/owner/repo/blob/feature/x/.planners/plans/031-x/plan.md)`.
   The same in the `all` column set.
3. **Only open plans with a branch get one**: status `active`, `implemented`,
   or `blocked`, with a non-empty `branch`. A `draft` with a `branch` recorded
   as intent (`add --branch`) gets none, since the branch does not exist yet.
   `done`, `retired`, and `inactive` get none: the branch is merged or gone.
4. **The inputs are frontmatter and `origin`, nothing on disk.** No worktree
   lookup and no Log parsing, so the index is the same on every host and in
   CI, which `validate`'s index comparison needs.
5. **`owner/repo` comes from `origin`'s URL**, with the SSH (`git@github.com:`),
   `ssh://`, and `https://` forms normalized to one slug and a trailing
   `.git` dropped. `planners/remote.py` already parses the host
   (`url_host`) and resolves SSH config aliases; the slug parse goes beside
   it. Only a remote whose kind is `github` (`planners remote`) gets links. A
   repo with no `origin`, or one on another host, gets none, and its index is
   unchanged from today.

### Risks

- **Index drift between environments.** If one checkout can read `origin` and
  another cannot (an export with no remote, a CI job that rewrites the
  remote), the two generate different indexes and `validate` fails in one of
  them. `actions/checkout` sets `origin` to `https://github.com/<owner>/<repo>`,
  which normalizes to the same slug as a local SSH remote. Check the case
  where the remote kind is set by the committed override in place of the URL,
  and decide whether a committed slug should go with it.
- **A fork's clone** has `origin` on the fork, so its links point there. That is
  where its branches are, so it is right for the fork; note it in the docs.
- **The short 404.** `activate` commits the index before `start` pushes the
  branch, so the link is a 404 until the push. Acceptable; no fix planned.
- **Branch names with characters URLs reserve.** Branch names are usually
  `feature/<slug>`, which needs no escaping, but percent-encode anything outside
  the URL-safe set while keeping the `/` separators.

### Out of scope

- A link in the `Activated.` Log entry, in any form.
- A local link to the worktree copy.
- Hosts other than GitHub.

### Implementation order

1. `remote.py`: a function that returns `owner/repo` for a GitHub `origin`, or
   `None`, with tests over the URL forms (SSH, `ssh://`, `https://`, with and
   without `.git`, a credential in the URL, an SSH config alias).
2. `index.py`: `_plan_cell` takes the slug and adds the branch link under
   decision 3; `render_plans_table` passes it through. The CLI's index builder
   reads the slug once per run. Tests: each status, an empty branch, no
   GitHub remote, both column sets, and a branch name that needs escaping.
3. `validate`: confirm the index comparison builds the slug the same way, and
   test a repo with no `origin` against a committed index that has no links.
4. Docs: the rule's storage-layout section (the index's Plan cell), the
   `index` skill, and the changelog.
5. Regenerate this repo's own index and check it in.

## Log

- **2026-12-13T12:22:22-08:00** — Activated.
  - Branch: `feature/023-index-branch-link`
  - Base: `dev` at `c3be4ce`
  - Worktree: `.worktrees/023-index-branch-link`
  - PR: pending
- **2026-12-13T12:25:53-08:00** — PR opened: https://github.com/gitronald/planners/pull/88
- **2026-12-13T12:26:03-08:00** — Work done, at 3c7a692 (dev not moved since activation, so no merge of the base).
  - `remote.py`: `url_slug` reads `owner/repo` from a remote URL, and `github_slug` returns it for an `origin` on github.com. `index.py`: the Plan cell takes the slug and adds the `[branch]` link under decision 3. The CLI reads the slug once per index write and once per staleness check, so `validate` builds it the same way
  - The slug is lower-cased. GitHub reads owner and repository names without regard to case, and two clones whose URLs differ only in case would otherwise generate different indexes
  - The risk left open, a kind set by the committed override: no committed slug. Links are written only when the host is github.com itself. A GitHub Enterprise host reads `github` only on a machine whose `gh` knows it, so its links would differ between clones, and it gets none. Under an override to `github`, `classify` leaves an SSH alias unresolved, so `github_slug` resolves it; an override to another kind turns the links off
  - Not fixed, by design: an index written with no `origin` reads stale once `origin` is on GitHub (and the reverse), so an export with no remote disagrees with its source. A test records it
  - This repo's hooks run `uv run planners`, the checkout's code, so until this release is installed a lifecycle command run here with the installed `planners` writes an index without links, and the `planners-validate` hook then refuses the commit. Run the lifecycle commands here as `uv run planners ...` until then. The same holds in any repo while its clones are on different releases, and the changelog says so
  - Checks: ruff, ruff format, pyrefly, and 903 pytest tests pass (coverage 95%). This repo's index is regenerated and checked in
- **2026-12-13T12:26:05-08:00** — Implemented: 4 commits ahead of `dev`.
- **2026-12-13T15:40:23-08:00** — Full code review of the PR before the close (two finders and a verifier, then a read of the source diff). No correctness finding.
  - Review follow-up: three efficiency and tidiness points were raised and all are conscious no-ops. `github_slug` runs the whole of `classify` (three git calls, and `ssh -G` for an SSH remote) on each index write and staleness check, about 10 to 20 ms; a stale index followed by a refresh reads the slug twice; and `_on_github` repeats part of the host test in `classify`, which differs on purpose (it leaves out GitHub Enterprise hosts). No code changed.
  - Checks: ruff, ruff format, pyrefly, and pytest were last run on this tip when the plan was marked implemented, and CI passed on it.

## Retrospective

- The link needed one fact the index never had, the repository's slug, and
  the work was in making every clone compute the same one: lower-casing it,
  taking it from any URL form, and leaving GitHub Enterprise out, since a
  host only `gh` knows would make the links come and go between clones.
- Reading the slug from `origin` on every render, with no committed setting,
  kept the feature free of configuration. Its cost is that an index written
  by an older release, or in a clone with no `origin`, reads as stale until
  it is regenerated. The changelog says so.
- A link is a 404 between activation and the first push. That was accepted
  over asking the remote whether the branch exists on each render.
- The review raised only the price of the extra git calls. A cache was not
  worth a second source of truth for a few tens of milliseconds.

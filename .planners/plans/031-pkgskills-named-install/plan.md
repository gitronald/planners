---
id: 31
slug: pkgskills-named-install
status: done
branch: feature/031-pkgskills-named-install
created: 2026-12-07T20:19:27-08:00
concluded: 2026-12-30T13:14:54-08:00
pr: https://github.com/gitronald/planners/pull/92
---

# Adopt the pkgskills build with named installs

## Plan

### Goal

The next `pkgskills` release (after 0.6.4) lets `<cli> install` and `--check`
take skill names, and changes what a global install removes. Take that release
as the floor, and bring this package's test, README, and host declaration in
line with it.

### What changes underneath

- A global install no longer removes a local Claude Code skill stub, which the
  global skill shadows. It still removes local rules, agents, and the Codex skill
  copy, which a harness loads from both places
- `planners install <skill>` installs the named skill and what it declares in
  `Skill.needs`. A named install writes no declared lines and does not call
  `after_install`, so it wires no pre-commit hooks
- No call this package makes into `pkgskills` changes shape. Its imports, its
  `after_install` hook, and `install_command(mode)` are unaffected

### What was observed against the unreleased build

Run from this repository with the build overlaid, in a throwaway repository and
home directory:

- `tests/test_host.py::test_a_global_install_removes_the_local_copies` fails: it
  asserts the local skill stub is gone after a global install, and the stub now
  stays. The rest of the suite passes (851 of 852)
- `planners install --local planners` writes the two skill stubs and nothing else:
  no rules, no `.gitattributes` line, no hooks. A bare `install --check` afterwards
  exits 1 on the rules, the line, and the hooks, and prints both repairs
- A full `install --local` then `install --global` behaves as before, except that
  `.claude/skills/planners/SKILL.md` is kept and noted as shadowed

### Decisions

1. **Whether the `planners` skill declares `needs`.** The skill reads as working
   only with the `planners` and `planners-core` rules. Declaring them makes a
   named install and a named check cover the rules. Recommended: declare both
2. **Whether to mention named installs in the README at all.** This package ships
   one skill, so a name selects everything except the lines and the hooks, which
   is a worse install than the bare one. Recommended: do not advertise it, and say
   in one sentence that the bare install is the supported form

### Implementation order

1. Raise the `pkgskills` floor in `pyproject.toml` once the release is out, and
   refresh the lock
2. Update the failing test to the new line: the local rule and the Codex copy go,
   the Claude Code stub stays
3. README's upgrade note: "A global install removes the repo's local copies"
   becomes the same line, in words
4. `needs` on the skill, if decision 1 takes it, with a test
5. Changelog

### Risks

- **The floor ties this release to that one.** Nothing here works against 0.6.4
  and the new build both, since the test asserts opposite outcomes. Land it only
  with the floor raised

## Log

- **2026-12-30T12:54:18-08:00** — Activated.
  - Branch: `feature/031-pkgskills-named-install`
  - Base: `dev` at `bc38fa2`
  - Worktree: `.worktrees/031-pkgskills-named-install`
  - PR: pending
- **2026-12-30T12:56:49-08:00** — Took pkgskills 0.9.1 as the floor, the latest release, and both recommended decisions.

  - Decision 1: the skill declares `needs` on `planners` and `planners-core`, with a test that a named install writes both rules and no repo wiring
  - Decision 2: the README says in one sentence to install without a skill name
  - Not foreseen by the plan: pkgskills 0.8.0 also mounts `planners uninstall`. It is kept under the guard that refuses outside a git repository, as `install` is, and is covered by tests, the README, and the changelog
  - Checks: 934 tests pass, coverage 95%, ruff, pyrefly, and `planners validate` clean
- **2026-12-30T12:57:05-08:00** — PR opened: https://github.com/gitronald/planners/pull/92
- **2026-12-30T12:57:09-08:00** — Implemented: 3 commits ahead of `dev`.
- **2026-12-30T13:14:55-08:00** — Corrected the README and changelog from the review of the PR.
  - Review follow-up: five findings, four fixed and one left as is
  - Fixed, with tests: a global install does not update the local Claude Code stub it keeps, does not remove local files an install with a skill name wrote, and `uninstall` exits 0 when there is nothing to remove
  - Fixed: the list of generated files in `tests/test_host.py` is one constant
  - Conscious no-op: the `Bash(planners:*)` grant also covers `planners uninstall --yes`, which removes only generated files that `planners install` writes again
  - Checks: 936 tests pass, coverage 95%, ruff, pyrefly, and `planners validate` clean

## Retrospective

- The floor went to 0.9.1, not the next release after 0.6.4 that the plan was written against. The behavior it recorded for an unreleased build had to be checked again
- Reading only for the changes the plan named missed `planners uninstall`, which the new floor also added. The test that accounts for every command is what forces a decision on one like it
- Both decisions went as recommended. Declaring `needs` was one line, and it is what makes a named install bring the rules
- The review's real findings were all in the prose, where the README and changelog stated the common case as the only one. Running the install sequences in a throwaway repository settled each one quickly
- Next time, when a dependency's install behavior changes, write the README's account from a run of each sequence: local then global, named then global, and nothing installed

---
name: release
description: Prepare a release - next version, manifest, changelog, full gate and commit review. Stops before anything is pushed. Never creates tags or releases.
argument-hint: "[notes about this release]"
disable-model-invocation: true
---

# Prepare a release

Notes: $ARGUMENTS

A release is a merged pull request that bumps the version. After the merge, the `Release draft` workflow creates
a **draft** GitHub release from the changelog section, and the owner publishes it, which creates the tag. Never
create a tag or a release by hand, and never publish a draft. See `CONTRIBUTING.md`, "Releases".

## 1. State

1. `git fetch origin`. The branch must contain `origin/main`; if it does not, stop and say so.
2. `gh release list`: the last published release, and any older drafts not yet published. Report those. Their
   changes are in `main` but users do not have them as a release.
3. Changes since the version now in the manifest: find the commit that set it
   (`git log -1 -S'"version": "<version>"' -- custom_components/climate_adapt/manifest.json`) and read the diff
   from there, not only the commit titles. Nothing user-facing: ask whether a release is wanted.

## 2. Version

`YYYY.M.D.N` with today's local date. `N` starts at 1 and goes up for each release of that date; check tags, drafts and
`CHANGELOG.md`. No zero padding: `2026.3.7.1`, not `2026.03.07.1`.

## 3. Write

- `custom_components/climate_adapt/manifest.json`: `version`.
- `CHANGELOG.md`: a new section on top, headed exactly `## <version> - <YYYY-MM-DD>`. The workflow matches this
  heading and fails without it. Use `Breaking changes`, `Added`, `Changed`, `Fixed`, `Removed`, as needed.
  Each entry says what changes for the user, with defaults and ranges. Breaking changes say what to do.

## 4. Upgrade safety

For someone coming from the last published release, confirm in the diff and tests:

- no `unique_id` changed without registry cleanup, no option dropped without an entry migration
- stored data from the old version loads, and new settings have a safe default
- a room does not start sending commands it did not send before, unless the changelog says so

## 5. Gate

- `make check`
- `.venv/bin/pytest tests/ -q --cov=custom_components/climate_adapt --cov-fail-under=85`
- `code-reviewer` agent on the changes since the last release, including its docs check
- stage the release files, then the `commit-review` agent

Any failure: stop and report. Do not release around it.

## 6. Hand over

Show the version, the changelog section, the gate results and open drafts. **Stop.** Ask before committing, and
again before pushing or opening the pull request. The owner merges it and publishes the draft.

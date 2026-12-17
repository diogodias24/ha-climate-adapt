---
description: Versioning, changelog and CI
paths:
  - "custom_components/climate_adapt/manifest.json"
  - "CHANGELOG.md"
  - "hacs.json"
  - ".github/workflows/*.yml"
  - ".github/scripts/*"
  - "requirements_*.txt"
---

# Release and CI

- Release only when asked, with the `/release` skill.
- After the merge the `Release draft` workflow drafts the GitHub release; publishing it creates the tag. Never
  create tags or releases by hand.
- The version is `YYYY.M.D.N` (no zero padding; `N` counts releases that day).
- `manifest.json` `version` and the top entry of `CHANGELOG.md` change together. The code reads its
  version from the manifest, so do not repeat it elsewhere.
- Changelog entries describe what changes for the user, not the implementation.
- `hacs.json` `homeassistant` is the minimum supported version. Raise it when the code starts using a
  newer API, and say so in the changelog.
- CI must pass: ruff, mypy, bandit, tests on Python 3.13 (the oldest supported Home
  Assistant) and 3.14 (the newest) with at least 85 % coverage, hassfest
  and HACS validation.
- The lint job pins `pytest-homeassistant-custom-component`. To bump it, use the `/ha-bump` skill.

---
name: ha-bump
description: Test the integration against a newer Home Assistant release, fix what broke, and move the pinned version everywhere it is written.
argument-hint: "[pytest-homeassistant-custom-component version, default newest]"
disable-model-invocation: true
---

# Bump the tested Home Assistant version

Target: $ARGUMENTS

CI tests three combinations. Know which one you are changing:

| CI job | Home Assistant |
|---|---|
| lint (3.14) | pinned through `pytest-homeassistant-custom-component` |
| test (3.14) | newest release, not pinned: it can break without a commit here |
| test (3.13) | newest release that still supports 3.13; this is what covers the minimum in `hacs.json` |

## 1. Baseline

Clean `git status`, on a branch. With the current `.venv`: `make check` and the full suite. A red baseline is
a separate problem; report it first.

## 2. Try the target in a separate environment

```bash
uv venv --python 3.14 plans/ha-venv
uv pip install --python plans/ha-venv/bin/python -r requirements_test.txt \
  "pytest-homeassistant-custom-component==<target>" pytest-cov ruff mypy bandit
uv pip list --python plans/ha-venv/bin/python | grep -iE "^homeassistant|custom-component"
plans/ha-venv/bin/ruff check custom_components/ tests/
plans/ha-venv/bin/mypy custom_components/
plans/ha-venv/bin/python -m pytest tests/ -q
```

No target given: leave out the version and see what resolves. If it equals the current pin, say there is
nothing to bump and stop.

## 3. Read what changed

Look up the Home Assistant developer docs and release notes between the two versions for the APIs this
integration imports. Collect deprecation warnings from the test output too, with their removal version.
Update `.claude/rules/home-assistant.md` if a recommended pattern changed.

## 4. Sort each failure

- **API change**: adapt the code, keeping it working on the minimum version in `hacs.json`.
- **Stricter test harness** (leaked timer, unclosed task): usually a real leak. Fix the cause.
- **Real bug** uncovered by the new version: its own fix and test.

Never skip a test or add an ignore to get green. If the minimum version has to rise, stop and ask: it drops
users. It also changes `hacs.json`, `docs/requirements.md` and the changelog.

## 5. Check the oldest supported version

Repeat step 2 with `--python 3.13`, `plans/ha-venv-min` and no plugin version. Confirm that the Home Assistant
it resolves to is in the same release month as the `hacs.json` minimum; if not, pin the plugin version that is.

## 6. Retire workarounds

Try mypy without the `[mypy-climate_adapt.config_flow]` override in `mypy.ini`. Remove it only if mypy is green.

## 7. Move the pin

`grep -rn "<old plugin version>\|<old HA version>" --include='*.yml' --include='*.md' --include='*.ini' . --exclude-dir=.venv --exclude-dir=plans`

Expected: `.github/workflows/test.yml` (the comment and the install line), `CONTRIBUTING.md`, `CLAUDE.md`. Also
update the tested versions in `docs/requirements.md`. Install the new pin into `.venv`, run `make check` and the
full suite once more, then remove `plans/ha-venv` and `plans/ha-venv-min`.

Report: old and new versions, what broke and why, remaining deprecations with their deadline, and the result on
both versions. Do not commit unless asked.

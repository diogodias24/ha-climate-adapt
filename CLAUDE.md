# CLAUDE.md

ClimateAdapt: a Home Assistant custom integration (domain `climate_adapt`) that runs adaptive-comfort
climate control per room. Distributed through HACS from this **public** repository. Apache-2.0.

`docs/how-it-works.md` is the canonical description of behaviour. Read the matching section before
changing a decision, a gate or a default.

## Commands

Everything runs from `.venv` (Python 3.14). System Python has no Home Assistant.

```bash
# Create the environment with the versions CI lints against
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt \
  "pytest-homeassistant-custom-component==0.13.375" pytest-cov ruff mypy bandit

make check                                  # ruff, mypy, bandit: same as CI
.venv/bin/pytest tests/ -q                  # full suite, about 1 minute
.venv/bin/pytest tests/test_decision.py -q  # one file
make coverage                               # CI fails under 85 %
```

**Do not run `make fix`, `make format` or `pre-commit run --all-files`.** Black and isort are not
enforced by CI and would rewrite about 60 files. Match the style around your change.

The Claude Code hooks need `jq`. Without it, every Bash command and Home Assistant tool is blocked. A commit
is blocked if any change or new file adds a credential, staged or not, unless git ignores the file.

## Layout

| Path | What it is |
|---|---|
| `custom_components/climate_adapt/` | The integration. All of it is installed on users' systems |
| `tests/` | pytest suite, runs against a real Home Assistant core |
| `docs/how-it-works.md` | Behaviour: what is decided and why |
| `docs/configuration.md`, `docs/entities.md`, `docs/requirements.md`, `README.md` | Options, entities, setup |
| `docs/adr/` | Decision records |
| `plans/` | Local working notes, gitignored. Never put plans inside `custom_components/` |

## Always

- **Public repo, no personal data.** No real names, addresses, entity ids, coordinates, tokens or
  recorded household data in code, tests, docs, commits or issues, not even resampled. Use synthetic
  ids such as `climate.living_room`. This also covers anything read from a live instance.
- **Live Home Assistant is read-only.** Home Assistant tools may be used to read states, history, logs
  and diagnostics. Ask before any service call, reload, restart, install or config change.
  `.claude/hooks/ha-read-only.sh` prompts for everything that is not a known read.
- **Safety first.** The code starts and stops real heating and cooling units. Bad or missing input must
  block a command or count as absent, never trigger one.
- A bug fix needs a test that fails without the fix. New behaviour needs a test.
- One behaviour per change. Commit or push only when asked.
- Check current Home Assistant developer docs before using an HA API this repo does not use yet. The patterns to
  follow are in `.claude/rules/home-assistant.md`.

## Workflow for larger work

`/architect` -> `/engineer-tasks` -> `/start-session` -> `/engineer-implement` -> `/next-session`.
Each feature is one file, `plans/<feature>.md`. Small fixes skip all of this.

Other jobs: `/debug-room` (why did a room do that), `/ha-bump` (newer Home Assistant), `/release`.

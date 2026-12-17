---
description: How tests are written in this repository
paths:
  - "tests/**/*.py"
---

# Testing

Use the narrowest test that shows the behaviour:

| What changed | Test |
|---|---|
| A pure module (`decision.py`, `comfort.py`, ...) | Call the function directly, no `hass`. See `test_decision.py` |
| Gates, sending, holds, storage | Drive the coordinator through `comfort_helpers.py`. See `test_comfort_wiring.py` |
| Config or options flow | `flow_helpers.prefill_submission`. See `test_options_correctness.py` |
| Restart behaviour | `restore_helpers.py`. See `test_hold_survives_restart.py`, `test_tunables_restore.py` |
| Entry migration | See `test_entry_migration.py` |

- Reuse the fixtures in `conftest.py` and the `*_helpers.py` modules before adding new ones. The shared
  entries include the weather and Sun on window entities from `external_entities.py`.
- `asyncio_mode = "auto"`: async tests need no decorator.
- Fix the clock: pass `now`, or freeze time. No test may depend on today's date, the month or the local
  timezone. The running mean falls back to a table by month, so pin the comfort temperature with Hybrid
  mode or an explicit value.
- Assert the action, the setpoint and whether a service call was sent. For a blocked command, assert
  that nothing was sent and that the reason is recorded.
- Test both sides of a threshold, and the missing, `unavailable` and stale cases of any input.
- Build inputs in the test with synthetic values. Never paste recorded data from a real home.
- Do not change an existing assertion to get green unless the behaviour change was asked for. Say so
  when you do.

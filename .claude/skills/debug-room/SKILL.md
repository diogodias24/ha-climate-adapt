---
name: debug-room
description: Explain why ClimateAdapt did or did not heat, cool, run the fan, dry or turn off a room, from live diagnostics or a pasted diagnostics file. Use for "why did the room...", "why is the AC off/on", "it ignored my change", or any report of unexpected behaviour in a running install.
argument-hint: "<room> [what happened, and when]"
---

# Debug a room

Request: $ARGUMENTS

Goal: the rule that produced the behaviour, with evidence, and a verdict: working as designed, a
configuration or sensor problem, or a bug.

Live access is read-only. Do not press Send Now, change an option, reload the entry or turn on debug logging
without asking: a reload also erases the evidence below. Live data stays in the conversation or in `plans/`
(gitignored), never in code, tests, commits or issues.

## 1. Pin down the question

Which room, what was expected, what happened, and the local time. Ask only for what is missing.

## 2. Collect

With Home Assistant tools (else ask the user for the file from **Download diagnostics**):

1. Config entries for domain `climate_adapt`: find the room's `entry_id`.
2. Diagnostics for that `entry_id`. Large answers come as an outline: drill in with `path`.
3. Only if needed: numeric history of the room and outside sensors, the state timeline of the climate entity,
   and system log entries for `climate_adapt` (warnings and errors only).

`entry.code_version` is the version that is running. If it differs from the checkout, read the code at that
tag (`git show v<version>:<path>`). Without that tag, say which version you read instead.

The ledger holds the last 20 rows, in memory only. If the event is older, or Home Assistant restarted since
(`clocks.setup_time`), say the evidence is gone and work from history. Mark inferences as inferences.

## 3. Read it in this order

| Question | Where in the diagnostics |
|---|---|
| What was sent or skipped, and why | `commands.history`: `kind`, `source`, `reason`, `sent`, `count` / `since` |
| Is the room under control at all | `modes.enabled`, `comfort.shadow` |
| Did someone else act | `external.last_external_change`, `clocks.manual_override_*` |
| Is a pause or interval in the way | `modes.fresh_air`, `clocks.last_adaptation`, `clocks.startup_*` |
| Is the input trusted | `inputs.room`, `inputs.outside`, `inputs.recovery` |
| What did the ladder want | `comfort.snapshot`, `comfort.ladder_state` |
| Was a direction change refused | `clocks.last_direction_refusal`, `clocks.last_flip_refusal` |
| Why this setpoint | `modes.setpoint_boost`, `modes.comfort_offset`, `modes.morning_cooling` |
| Where did a setting come from | `config` (resolved value and source) |

`now` blocks are evaluated at download time. The fields next to them are what the last decision saw.
`kind` values start in `_record_skip` calls in `coordinator.py`; grep the exact one.

Some holds write no ledger row (manual cooldown, adaptation interval), so a missing row is not proof that
the loop did not run.

## 4. Trace it

Follow the readings through `_may_decide` (gates), then `decide` in `decision.py` (ladder), then the dispatch
in `coordinator.py`. Use the thresholds in the code, then compare with `docs/how-it-works.md`. If code and docs
disagree, that is a finding of its own.

Check the conclusion: does it also explain the ticks before and after?

## 5. Report

- **Answer** in one or two plain sentences.
- **Evidence**: the ledger row or values, with local times.
- **Rule**: `file:line` and the section of `how-it-works.md`.
- **Verdict**: as designed (name the setting that changes it), configuration or sensor, or bug.

For a bug, write a failing test with synthetic values that keep the same relation to the thresholds, not the
recorded numbers, times or entity ids. Show that it fails, then ask before fixing.

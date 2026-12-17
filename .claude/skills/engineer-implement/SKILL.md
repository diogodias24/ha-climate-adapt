---
name: engineer-implement
description: Implement the tasks in plans/<feature>.md test-first (red, green, verify, refactor).
argument-hint: "<feature> [task id]"
disable-model-invocation: true
---

# /engineer-implement

Arguments: $ARGUMENTS

The plan is `plans/<feature>.md`, else the one in `plans/.active-session`. No approved plan with tasks: stop and
name the command to run. Code goes in `custom_components/climate_adapt/`, tests in `tests/`. Read
`.claude/rules/` first.

For each unchecked task in dependency order, or only the one named:

1. **Red.** Write the test for the acceptance criteria. Run it and confirm it fails on the assertion.
2. **Green.** Write the least code that passes. Run the test file, then the full suite.
3. **Refactor** what you touched, tests green.
4. **Check.** `make check`. If the task handles events, service calls, storage or notification actions, run
   the `python-security-review` skill and fix Critical and High findings.
5. **Verify.** Run the `verifier` agent with the task id. Every criterion must be Verified.
6. **Done.** Tick the task in the plan. Print `[T1] done: N tests added, suite N passed`.

Run tests directly; use the `test-runner` agent when a failure needs digging. Do tasks one at a time: most
touch `coordinator.py`.

Stop and report when the plan turns out wrong, an unrelated test breaks, or a task fails verification 3
times. Do not change the plan's behaviour without asking.

When all tasks are done, run the `code-reviewer` agent on the whole change and fix Critical and Important
findings. Next: `/next-session`.

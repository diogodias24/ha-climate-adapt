---
name: start-session
description: Open a work session on a planned feature. Loads the plan and last handoff, checks the baseline, agrees the goal.
argument-hint: "[feature]"
disable-model-invocation: true
---

# /start-session

Feature: $ARGUMENTS

1. `plans/.active-session` exists: say which plan is open and ask whether to continue it or run
   `/next-session` first.
2. Pick the plan: the argument, else the only approved `plans/*.md` with unchecked tasks, else ask. No
   plan: `Run /architect first.` Not approved, or no tasks: name the command to run and stop.
3. Read the plan including `## Handoff`, `CLAUDE.md` and every file in `.claude/rules/`.
4. `git status` and current branch. On `main`: propose a feature branch.
5. Run `.venv/bin/pytest tests/ -q`. Report a red baseline before doing anything else.
6. Write the plan's path to `plans/.active-session`. While it exists, the Stop hook runs the tests after
   Python changes.
7. Show: feature, tasks done/total, last stopping point, baseline result. Propose the next unchecked task as
   the goal and wait for the answer.

Next: `/engineer-implement <feature>`.

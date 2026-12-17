---
name: architect
description: Design a feature or larger change before any code. Writes plans/<feature>.md and stops for approval.
argument-hint: "[path to a brief | \"what to build\"]"
disable-model-invocation: true
---

# /architect

Request: $ARGUMENTS

No request: ask `What should we build? Give a path to a brief, or one sentence.`

1. Read `CLAUDE.md`, every file in `.claude/rules/`, the matching sections of `docs/how-it-works.md`, and
   the code the change touches, including callers.
2. If `plans/<feature>.md` exists, ask: revise it or pick another name.
3. Ask about anything that changes the behaviour and cannot be found in the code or docs.
4. Write `plans/<feature>.md`. No code yet.

```markdown
# <Feature>

Status: draft
Approved: no

## Goal
What changes for the user, and why.

## Behaviour
Exact rules: conditions, thresholds, defaults, place in the decision ladder.
What happens with missing or stale input, shadow mode, a manual hold, and after a restart.

## Changes
Files and functions touched. New options, entities, storage keys or translations.

## Not doing

## Risks and open questions

## Tasks
(filled by /engineer-tasks)

## Handoff
(filled by /next-session)
```

5. Check the plan: simplest version that meets the goal, pure logic outside `coordinator.py`, existing
   users' settings and storage keep working, no personal data.
6. Summarize it in a few lines and **stop**. On explicit approval, set `Approved: <date>` and
   `Status: approved`. On changes, edit and ask again.

Next: `/engineer-tasks <feature>`.

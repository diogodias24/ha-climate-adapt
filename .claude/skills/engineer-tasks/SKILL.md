---
name: engineer-tasks
description: Split an approved plan into small test-first tasks with acceptance criteria, written into plans/<feature>.md. No implementation.
argument-hint: "[feature]"
disable-model-invocation: true
---

# /engineer-tasks

Feature: $ARGUMENTS

1. Open `plans/<feature>.md`. No feature given: list `plans/*.md` and ask. None: `Run /architect first.`
   Not approved: stop and ask for approval.
2. Read `.claude/rules/`.
3. Split the plan so each task is one behaviour with its test and leaves the suite green. Usual order: pure
   logic, then coordinator wiring, then options and entities, then docs.
4. Replace the `## Tasks` section:

```markdown
## Tasks

### [ ] T1: <imperative title>
- Given ... / When ... / Then ...
- Files: ...
- Depends on: none
```

Cover the unhappy paths from the plan (missing input, shadow mode, hold, restart) as criteria. Do not
implement anything.

Next: `/start-session <feature>`.

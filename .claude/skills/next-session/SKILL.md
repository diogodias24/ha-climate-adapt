---
name: next-session
description: Close the open work session. Runs the quality gate, updates the plan and writes the handoff.
argument-hint: "[note about where you stopped]"
disable-model-invocation: true
---

# /next-session

Note: $ARGUMENTS

1. Read the plan path from `plans/.active-session`. Missing: `No open session. Run /start-session.` and stop.
2. Run the gate and report each as PASS or FAIL with one line of evidence:
   - `make check`
   - `.venv/bin/pytest tests/ -q --cov=custom_components/climate_adapt` (85 % minimum)
   - docs, translations and `README.md` match the behaviour that changed
   - no personal data in the diff
3. Tick only the tasks that are verified.
4. Replace `## Handoff` in the plan:

```markdown
## Handoff
Date: <YYYY-MM-DD>, branch <name>, <committed | uncommitted changes>
Stopped at: ...
Gate: ...
Next step: <one concrete action>
Decisions and surprises: ...
```

5. All tasks done and the gate green: set `Status: done`, and offer a `CHANGELOG.md` entry. Do not bump the
   version unless asked.
6. Delete `plans/.active-session`. Do not commit unless asked; suggest the `commit-review` agent first.

A failed gate does not block the handoff. It becomes the next step.

---
name: research-export
description: Write a structured problem document (goal, blocker, stack, attempts, code, questions) for an external expert or colleague.
argument-hint: "\"topic\""
disable-model-invocation: true
---

# /research-export

Topic: $ARGUMENTS

Write a structured markdown document that explains a hard problem to an external expert or a colleague who has no access to this session.

No topic given → ask: `What problem should the export describe?`

## Steps

1. **Gather context.**
   - Versions: the integration (`manifest.json`), Home Assistant and Python.
   - The open plan (path in `plans/.active-session`) and its handoff, if present.
   - The error output or problem description the user gives. Ask for the exact error text if it is missing.
2. **Write `plans/research/research-<topic-slug>-<YYYYMMDD>.md`:**

```markdown
# Research Export: <Topic>

## 1. Problem statement
- **Goal**: what we are trying to do
- **Blocker**: what stops us (exact error text)
- **Versions**: integration, Home Assistant, Python

## 2. Attempted solutions
- Approach A: <what was tried> -> <result>
- Approach B: <what was tried> -> <result>

## 3. Relevant code
<the smallest snippet or file references that reproduce the problem>

## 4. Specific questions
- <question 1>
- <question 2>
```

3. **Redact** secrets, tokens, internal hostnames, real entity ids, recorded household data and personal data before saving. Say what you removed.

Print the path of the file. Example: `/research-export "Database connection timeout"` writes `plans/research/research-db-connection-timeout-20261122.md`.

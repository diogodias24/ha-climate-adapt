---
name: python-security-review
description: Security review of new or changed Python code in this Home Assistant integration. Use when asked to security-review, audit or check Python code for vulnerabilities, secrets, unsafe templates or unvalidated input.
---

# Python security review

Read-only: report findings, never edit files.

## 1. Scope

Files named by the user. Otherwise the changed and untracked `.py` files:
`git diff HEAD --name-only -- '*.py'` plus `git ls-files --others --exclude-standard '*.py'`.
No files: say so and stop.

## 2. Tools

```bash
.venv/bin/ruff check --select S --no-fix <files>
.venv/bin/bandit -q <files under custom_components/>
```

Not installed: say so and continue. Output is a lead, not a verdict: read each line and confirm it.

## 3. What the tools cannot see

- Values from states, events, storage or notification actions used without type and range checks,
  including `nan` and `inf`.
- Event handlers that act on any event: a phone action must match the open offer, not just the event type.
- A service call whose domain, service or target comes from unvalidated data.
- Templates rendered from user or entity-controlled text.
- Secrets or personal data in logs, diagnostics, attributes, defaults or test fixtures. Diagnostics
  deliberately publish entity ids; anything more sensitive must be redacted.
- Blocking I/O on the event loop, or work that grows without limit with event rate.
- `eval`, `pickle`, `yaml.load`, `subprocess(..., shell=True)`, file paths built from input.

## 4. Dependencies

`manifest.json` `requirements` is empty. Flag any addition.

## 5. Report

Group as **Critical**, **High**, **Medium**, **Info**. Per finding: `file:line`, the defect, how it is
reached, the fix, CWE id. Never print a full secret: first 4 characters, rest masked.
End with counts and what was not run.

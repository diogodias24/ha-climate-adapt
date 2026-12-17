---
name: research
description: Rigorous research in 3 cycles (hypothesis, 5+ searches, refutation, refinement) that ends in a findings artifact. Changes no code.
argument-hint: "\"question to research\""
disable-model-invocation: true
---

# /research

Question: $ARGUMENTS

A scientific approach to a technical question. It prevents jumping to conclusions by forcing a cycle of hypothesis, evidence and self-correction.

**Do not modify any code file while this skill runs. Output findings only.**

No question given → ask: `What should I research?`

## The process (3 cycles)

Run all 3 cycles. Do not summarize or skip steps.

### Cycle 1: Broad exploration

Goal: map the landscape and form a first theory.

1. **Hypothesis**: "I believe the best approach is X because Y."
2. **Evidence**: at least 5 distinct web searches. Look for official docs, issue trackers and discussions, and opinions that disagree. Read local files if relevant (never edit them).
3. **Antithesis**: attack your own hypothesis. Why might it fail? Edge cases? A simpler way?
4. **Refinement**: update the model from the evidence.

### Cycle 2: Deep dive

Goal: the specific mechanism of the refined hypothesis.

1. **Refined hypothesis**: the more specific solution.
2. **Evidence**: at least 5 more searches on implementation details, error cases, limits. Check compatibility with the minimum Home Assistant version in `hacs.json` and the one CI pins in `.github/workflows/test.yml`.
3. **Antithesis**: gotchas, security problems, scale limits.
4. **Refinement**: polish the solution.

### Cycle 3: Edge cases and integration

Goal: stress-test against this project.

1. **Final hypothesis**: the near-complete solution.
2. **Evidence**: integration issues, "X vs Y" comparisons, common pitfalls. Check `CLAUDE.md`, `.claude/rules/` and `docs/how-it-works.md` so the answer fits the integration.
3. **Antithesis**: is it over-engineered? Maintainable?
4. **Conclusion**.

## Final output: research artifact

A markdown block with:

1. **Executive summary**: the recommended approach.
2. **Key findings**: what you learned, which assumptions were wrong.
3. **Trade-offs**: pros and cons against the alternatives.
4. **Proposed plan**: high-level steps (do not implement).
5. **Sources**: the URLs you actually read.

Next: run `/architect "<the proposed change>"`, or `/research-export "<topic>"` to hand the problem to someone else.

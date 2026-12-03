# engineering-jargon

Short engineering terms work as compressed instructions for coding agents. A model has read the long form of
"red/green TDD" thousands of times, so those words bring back the whole procedure: write the test, watch it fail,
make it pass.

This plugin has one skill, `engineering-jargon`, for writing or improving prompts, task specs and AGENTS.md files:

- `SKILL.md`: the method. Find the stage of the work, pick 2–5 phrases aimed at the agent's likely mistakes,
  prefer procedures with a built-in check over adjectives, attach each phrase to a concrete target, and end with
  a verification phrase.
- `references/`: about 290 phrases across six files, each with what it means and an example prompt. The skill
  reads only the files a task calls for:
  - `jargon.md`: core terms by lifecycle stage, plus coverage and enumeration for systems with many states
  - `requirements-and-planning.md`: PRD review, requirements, gap and impact analysis, prioritizing, risk
  - `evals-and-statistics.md`: evals, detectors, significance, data traps, performance numbers
  - `distributed-systems.md`: concurrency, service calls, messaging, consistency
  - `security.md`: threat modeling, authorization, input handling, secrets
  - `code-tests-performance-delivery.md`: code structure, compatibility, test construction, performance, delivery

## Install

```
/plugin install engineering-jargon@nev-dru
```

## Using it with other prompt skills

To use it from another prompt-writing skill, add a step such as: "Before finalizing, apply the engineering-jargon
skill: add a Discipline section with 3–5 phrases matched to this task's likely failure modes."

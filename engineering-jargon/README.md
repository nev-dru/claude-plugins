# engineering-jargon

Short engineering terms work as compressed instructions for coding agents. A model has read the long form of
"red/green TDD" thousands of times, so those words bring back the whole procedure: write the test, watch it fail,
make it pass.

This plugin has one skill, `engineering-jargon`, for writing or improving prompts, task specs and AGENTS.md files:

- `SKILL.md`: the method. Find the stage of the work, pick 2–5 phrases aimed at the agent's likely mistakes,
  prefer procedures with a built-in check over adjectives, attach each phrase to a concrete target, and end with
  a verification phrase.
- `references/jargon.md`: about 90 phrases grouped by lifecycle stage (understanding, design, implementation,
  debugging, verification, review, operations, steering the agent, concept vocabulary, and coverage and
  enumeration for systems with many states or workflows), each with what it means, when to use it and an example.

## Install

```
/plugin install engineering-jargon@nev-dru
```

## Using it with other prompt skills

To use it from another prompt-writing skill, add a step such as: "Before finalizing, apply the engineering-jargon
skill: add a Discipline section with 3–5 phrases matched to this task's likely failure modes."

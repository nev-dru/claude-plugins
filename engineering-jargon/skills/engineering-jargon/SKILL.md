---
name: engineering-jargon
description: Use when writing, improving or reviewing a prompt, task spec, AGENTS.md or CLAUDE.md for a coding agent or LLM, to add short engineering terms that steer it toward better code, requirements analysis, planning, evals and reviews.
---

# Engineering jargon for prompts

Short, well-known engineering terms act as compressed instructions. A model has read the long form of "red/green TDD" thousands of times, so four words bring back a whole procedure: write the test, watch it fail, make it pass. Use this skill to choose those terms and put them into a prompt.

The glossary is split across reference files. Read only the ones the task calls for:

| Read this file | When the prompt is about |
|---|---|
| `references/jargon.md` | Any coding task. Core terms by lifecycle stage: understanding, design, implementation, debugging, verification, review, operations, steering the agent, plus coverage and enumeration for systems with many states or workflows. |
| `references/requirements-and-planning.md` | Reading, critiquing or writing a PRD or spec; requirements analysis; gap, fit-gap or impact analysis; prioritizing; estimating; risk; success metrics. |
| `references/evals-and-statistics.md` | Measuring, comparing or claiming an improvement: evals, detectors such as lint rules and alerts, benchmarks, experiments, reading data. |
| `references/distributed-systems.md` | Services that call each other, messaging, retries, shared state, consistency, concurrency. |
| `references/security.md` | Anything reachable by an untrusted caller: auth, input handling, secrets, threat modeling. |
| `references/code-tests-performance-delivery.md` | Code structure and refactoring, compatibility, how tests are built, performance work, slicing and shipping work, documentation. |

Each entry gives what the phrase means and an example prompt.

## Method

1. **Find the stage.** Decide which part of the work the prompt covers: understanding, design, implementation, debugging, verification, review, operations, or steering the agent. Read only that section of `references/jargon.md`, plus "Steering the agent," which applies to almost every task, and any topic file from the table above that matches. When the work involves many states, use cases or workflows that must all be accounted for, happy and unhappy paths alike, also read "Coverage and enumeration" and have the model fill in a grid (traceability matrix, state transition table, failure injection matrix) rather than describe coverage in prose.

2. **Pick 2–5 phrases, not 15.** Research on prompt vocabulary finds a specificity sweet spot: past it, extra jargon stops helping and becomes noise. Choose the phrases that target the failure most likely for this task. For example:
   - The agent may declare victory early → "Done means tests pass", "Prove empirically"
   - It may rewrite too much → "Smallest diff that works", "Match existing conventions"
   - It may guess at a cause → "Falsify your hypothesis before fixing", "Read the error literally"
   - Live clients depend on the code → "Expand/contract", "Hyrum's law"
   - It may accept a vague PRD as written → "Ambiguity review", "Open questions log", "Fit-gap analysis"
   - It may call one run an improvement → "Baseline", "Run-to-run variance", "Paired comparison"

3. **Prefer procedures to adjectives.** The strongest phrases name an action with a check built in (red/green TDD, bisect, prove empirically, load test to the knee). Phrases that only name a quality ("clean", "robust", "production-ready") do little, so replace them with a procedure.

4. **Attach each phrase to something concrete.** Put the term next to the actual object: "Make this NATS consumer idempotent and retry-safe; assume every message arrives twice." A bare term with no target is easy for the model to ignore.

5. **Define local or ambiguous terms.** Well-known jargon needs no explanation. Company-internal names, or terms with several meanings ("canary" or "golden" can mean different things on different teams), get a one-line definition the first time they appear.

6. **End with a verification phrase.** Every prompt that produces code should close with at least one item from the Verification section or "Done means tests pass", so the agent proves the work instead of asserting it.

## Where the phrases go

- **One-off task prompt:** inline, next to the part of the task each one governs.
- **AGENTS.md / CLAUDE.md:** a short "House rules" list of standing phrases that apply to every run (for example "First run the tests", "Smallest diff that works", "Done means tests pass", "Separate facts from inferences").
- **Large or ambitious prompts:** add a "Discipline" section listing the 3–5 chosen phrases, each with a short clause tying it to this task.

## Before and after

Before:
> Fix the bug where vehicle status sometimes shows stale data. Make sure the code is clean and robust.

After:
> Vehicle status sometimes shows stale data. First run the tests. Read the error and logs literally, and falsify your hypothesis before fixing. Find the root cause, not the symptom: a retry or sleep is not a fix. Fix it with red/green TDD, smallest diff that works. Check for vacuous truth in any new assertion. Done means tests pass with `-race`. Separate facts from inferences in your summary.

## Rewriting an existing prompt

When asked to improve a prompt with this skill:
1. List the likely failure modes for the task.
2. Swap vague adjectives for procedural phrases from the glossary.
3. Add the steering and verification phrases that fit.
4. Return the rewritten prompt, then a short list of the phrases added, each with one line on why.

# Requirements, PRD analysis and planning jargon

For prompts that read, critique or write a PRD or spec, analyze requirements, find gaps, or plan and prioritize work. Already in `jargon.md`: non-goals, state your assumptions, pre-mortem, one-way or two-way door, traceability matrix, decision table, MECE, main success scenario + extensions, event storming.

Each entry: **Phrase** — what it means. *Example:* a sample prompt.

## Contents
1. Writing requirements precisely
2. Reviewing a PRD or spec
3. Gap and impact analysis
4. Discovering what's missing
5. Prioritizing
6. Planning, estimating and risk
7. Defining success

---

## 1. Writing requirements precisely

**Functional vs. non-functional requirements (NFRs)** — what it does vs. how well: latency, availability, security, privacy, cost, accessibility.
*Example:* "Split this PRD into functional requirements and NFRs. Which NFRs are missing entirely?"

**Acceptance criteria (Given/When/Then)** — a testable statement of when a requirement is met.
*Example:* "Rewrite each requirement with Given/When/Then acceptance criteria."

**EARS syntax** — a fixed sentence shape for requirements: "When <trigger>, the <system> shall <response>."
*Example:* "Rewrite the requirements in EARS syntax. Flag any that won't fit; they're probably vague."

**RFC 2119 keywords** — MUST, SHOULD and MAY with defined meanings.
*Example:* "Use RFC 2119 keywords so we can tell mandatory from optional."

**Atomic requirement** — one requirement, one testable statement, one ID.
*Example:* "Split compound requirements (any containing 'and') into atomic ones and number them."

**Testable requirement** — you can describe the test that proves it.
*Example:* "For each requirement, write the test that would prove it. Flag the ones where you can't."

**INVEST** — a good user story is independent, negotiable, valuable, estimable, small, testable.
*Example:* "Check each story against INVEST and rewrite the ones that fail."

**Ubiquitous language / glossary** — one agreed meaning per term, used the same way in docs and code.
*Example:* "Extract a glossary from the PRD. Flag terms used with two meanings ('session', 'owner')."

**Specification by example** — concrete worked examples in place of abstract rules.
*Example:* "For each rule give three concrete examples, including one at the boundary."

**Definition of ready / definition of done** — what must be true before work starts, and before it counts as finished.
*Example:* "Is this ticket ready? Check it against a definition of ready and list what's missing."

## 2. Reviewing a PRD or spec

**Ambiguity review** — find wording that two readers would take differently.
*Example:* "Do an ambiguity review. For each ambiguous sentence give the two readings and a question that settles it."

**Weasel words** — "fast", "easy", "robust", "as appropriate", "etc.", "support": terms with no measurable meaning.
*Example:* "List every weasel word in the PRD and propose a measurable replacement."

**Completeness, consistency, correctness** — nothing missing, nothing contradictory, nothing wrong.
*Example:* "Review for completeness, consistency and correctness, as three separate lists."

**Contradiction check** — pairs of requirements that can't both hold.
*Example:* "Find requirement pairs that conflict, such as offline support vs. real-time permission checks."

**Unstated assumptions** — what the author took for granted.
*Example:* "List the unstated assumptions this PRD depends on: about users, devices, connectivity, data."

**Open questions log** — every unresolved question, with an owner and what it blocks.
*Example:* "Produce an open questions log: the question, why it matters, what it blocks, who can answer."

**Implicit requirements** — things nobody wrote down but everyone expects: audit, logging, localization, migration of existing users.
*Example:* "What implicit requirements does this PRD omit? Consider existing users, old app versions, support tooling."

**Requirements smells** — unbounded quantifiers ("all", "any", "never"), passive voice with no actor, design decisions written as requirements.
*Example:* "Flag requirements smells: who is the actor in each sentence? Which ones are solutions, not needs?"

**Solution vs. need** — the requirement should state the problem, not dictate the design.
*Example:* "Which of these are needs and which are solutions in disguise? Restate the underlying need."

## 3. Gap and impact analysis

**Gap analysis (as-is vs. to-be)** — describe the current state and the target state, then list the differences.
*Example:* "Gap analysis: as-is behavior from the code, to-be from the PRD, then every gap with its size."

**Fit-gap analysis** — for each requirement: already met, met with configuration, needs a change, or not feasible.
*Example:* "Fit-gap the PRD against the existing services, one row per requirement, in those four categories."

**Bidirectional traceability** — every requirement maps to code and tests, and every piece of code maps back to a requirement.
*Example:* "Trace both ways: requirements with no implementation, and code paths with no requirement."

**Orphan requirements / gold plating** — requirements nothing implements; features no requirement asked for.
*Example:* "List the orphan requirements, and the gold plating in this MR that the spec never requested."

**Impact analysis** — what else changes when this changes: services, schemas, clients, docs, teams.
*Example:* "Impact analysis for making VIN optional: every service, schema, client and dashboard touched."

**Dependency mapping** — what must exist first, and who owns it.
*Example:* "Map dependencies between these requirements and on other teams. What's on the critical path?"

**Coverage audit** — the share of the spec that is implemented and tested, with evidence.
*Example:* "Coverage audit: each requirement marked implemented, partial or missing, with a file reference as evidence."

**Delta spec** — only what changes from today, set against the current behavior.
*Example:* "Rewrite this as a delta spec: current behavior, new behavior, reason, for each change."

## 4. Discovering what's missing

**Actors and stakeholders** — everyone and everything that touches the system, including support, ops and other services.
*Example:* "List every actor: owner, secondary driver, service technician, support agent, the vehicle itself."

**User story mapping** — lay out the user's journey left to right, with detail and priority top to bottom.
*Example:* "Build a story map for first-time vehicle setup, and mark the smallest usable row."

**Jobs to be done** — what the user is trying to accomplish, independent of the feature.
*Example:* "State the job to be done behind each feature request. Do two features serve the same job?"

**Edge case inventory** — a list of the unusual situations, gathered on purpose.
*Example:* "Build an edge case inventory: ownership transfer mid-session, two phones, no connectivity, expired subscription."

**Lifecycle analysis** — follow each entity from creation to deletion.
*Example:* "Walk the lifecycle of a shared key: created, accepted, used, changed, revoked, expired, owner sells the car."

**Day-2 operations** — what running it needs after launch: support, migration, monitoring, data fixes.
*Example:* "What does day 2 look like? How does support diagnose a failed pairing?"

**Unknown unknowns** — what we don't know we're missing; surface it by asking from several viewpoints.
*Example:* "Review this as security, as SRE, as support and as a new customer. What does each find missing?"

## 5. Prioritizing

**MoSCoW** — must, should, could, won't (this time).
*Example:* "Sort the requirements MoSCoW. Musts should fit in half the time available."

**RICE** — reach × impact × confidence ÷ effort.
*Example:* "Score these ten items with RICE and show the inputs, not just the totals."

**Cost of delay** — what each week of waiting costs.
*Example:* "Which item has the highest cost of delay? Is anything tied to a fixed date?"

**Kano model** — basics users expect, features that satisfy in proportion, and delighters.
*Example:* "Classify with Kano. Which missing basics would make this feel broken?"

**MVP / thinnest useful slice** — the smallest version that delivers the value and tests the idea.
*Example:* "Define the thinnest useful slice and list what's deliberately left out."

**Scope creep** — additions that arrive without a decision to add them.
*Example:* "Compare this plan to the original PRD. What scope crept in, and who decided?"

## 6. Planning, estimating and risk

**Work breakdown structure** — the work split into parts small enough to estimate and assign.
*Example:* "Produce a work breakdown structure down to tasks of two days or less."

**Critical path** — the chain of dependent tasks that sets the earliest finish date.
*Example:* "Find the critical path. What can run in parallel, and which slip moves the date?"

**Milestones with exit criteria** — checkpoints defined by something you can verify, not a date.
*Example:* "Define four milestones, each with exit criteria you could demo."

**Riskiest assumption first** — test whatever would sink the plan before building the rest.
*Example:* "Rank the assumptions by risk. What's the cheapest test of the top one?"

**Risk register** — each risk with likelihood, impact, mitigation and owner.
*Example:* "Build a risk register: likelihood × impact, a mitigation, and an early warning sign for each."

**RAID log** — risks, assumptions, issues, dependencies in one place.
*Example:* "Start a RAID log from this PRD and the last two meeting notes."

**Three-point estimate** — best case, likely case, worst case, instead of a single number.
*Example:* "Give three-point estimates and say what drives each worst case."

**Reference class forecasting** — estimate from how long similar past work actually took.
*Example:* "How long did our last three service migrations take? Estimate from that, not from the task list."

**Cone of uncertainty** — estimates are wide early and narrow as you learn; say how wide.
*Example:* "State the uncertainty on this estimate and what would narrow it."

**RACI** — who is responsible, accountable, consulted and informed.
*Example:* "Draft a RACI for the rollout across mobile, cloud, firmware and support."

## 7. Defining success

**Success metric with a target** — a measurable outcome and the number that counts as success.
*Example:* "Give each goal a success metric, its current value, a target and a measurement method."

**Guardrail / counter-metric** — what must not get worse while the main metric improves.
*Example:* "Pairing success is the main metric. Add guardrails: support tickets, time to pair, battery drain."

**Leading vs. lagging indicators** — early signals vs. final outcomes.
*Example:* "Retention is lagging. What leading indicator can we see in the first week?"

**Instrumentation plan** — the events and fields needed to measure the metric, defined before building.
*Example:* "Write the instrumentation plan: which events, which properties, emitted by which service."

**Falsifiable goal** — you can say what result would mean it failed.
*Example:* "Restate each goal so it's falsifiable. What result would make us roll back?"

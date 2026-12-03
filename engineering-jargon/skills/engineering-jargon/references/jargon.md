# Engineering jargon glossary

Each entry: **Phrase** — what it expands to. *When:* when to use it. *Example:* a sample prompt.

## Contents
1. Understanding the problem
2. Design
3. Implementation
4. Debugging
5. Verification
6. Review
7. Operations
8. Steering the agent
9. Concept vocabulary (UX, game feel, formal methods)
10. Coverage and enumeration (many states, use cases or workflows)

---

## 1. Understanding the problem

**Chesterton's fence** — find out why something exists before removing it.
*When:* deleting or simplifying code whose purpose isn't obvious.
*Example:* "This retry loop looks redundant. Chesterton's fence: check git blame and tickets, explain why it exists, then recommend whether to remove it."

**Steelman the alternative** — make the strongest case for the option you didn't pick.
*When:* the chosen approach might just be anchoring on the first idea.
*Example:* "I'm leaning toward Kafka. Steelman NATS JetStream, then compare honestly."

**Pre-mortem** — imagine the change already failed and explain why.
*When:* before risky changes, migrations or new services.
*Example:* "Pre-mortem: this migration caused an outage two weeks after launch. Write the three most likely incident reports."

**What are the invariants?** — the rules that must always hold.
*When:* state machines, money, concurrency.
*Example:* "List the invariants of the pairing flow (one active owner per VIN) and show where each is enforced."

**State your assumptions** — write down guesses before acting on them.
*When:* the request is underspecified.
*Example:* "Design the rate limiter. State your assumptions about traffic and deployment before coding."

**XY problem** — the asked-for fix (Y) is a workaround for the real goal (X).
*When:* the request sounds like a workaround.
*Example:* "Check for an XY problem first: what am I actually trying to learn from these logs?"

**Non-goals** — what the work explicitly won't do.
*When:* scoping a design.
*Example:* "Include non-goals: no multi-region, no admin UI."

**One-way or two-way door?** — is the decision reversible?
*When:* deciding how much care a decision needs.
*Example:* "Mark each choice one-way or two-way door. Go slow only on the one-way ones."

**Second-order effects** — knock-on consequences beyond the direct change.
*When:* local changes that touch shared resources.
*Example:* "Doubling poll frequency: what are the second-order effects on DB load, cost and mobile battery?"

## 2. Design

**Make illegal states unrepresentable** — design types so invalid combinations can't be built.
*When:* bool flags, piles of optional fields.
*Example:* "This struct has IsConnected and DisconnectReason. Make illegal states unrepresentable."

**Parse, don't validate** — convert raw input to a trusted type once, at the boundary.
*When:* the same validation repeats deep in the code.
*Example:* "Parse the gRPC request into a domain type at the boundary; handlers never see unchecked data."

**Principle of least astonishment** — behave the way users expect.
*When:* APIs, CLI flags, defaults, names.
*Example:* "Review these endpoints and defaults for least astonishment."

**Idempotent and retry-safe** — running it twice has the same effect as once.
*When:* queues, webhooks, retrying clients.
*Example:* "Make this consumer idempotent and retry-safe; assume every message arrives twice."

**Blast radius** — how much breaks if this goes wrong.
*When:* assessing risk.
*Example:* "What's the blast radius if this shared middleware has a bug?"

**Strangler fig** — replace a legacy system piece by piece, behind a router.
*When:* rewrites.
*Example:* "Plan a strangler fig migration off the old notification service."

**Fail fast** — surface errors immediately instead of limping along.
*When:* swallowed errors, bad config.
*Example:* "Fail fast at startup if a required env var or DB connection is missing."

**Make the change easy, then make the easy change** — refactor first, then add the feature.
*When:* the current structure makes the feature awkward.
*Example:* "Do the refactor as its own commit with no behavior change, then add the feature."

**Functional core, imperative shell** — pure logic inside, I/O at the edges.
*When:* logic tangled with I/O, hard to test.
*Example:* "Restructure scheduling as a functional core so the rules test without the DB."

**Single source of truth** — one authoritative place for each piece of data.
*When:* duplicated config or data that drifts.
*Example:* "Flags live in three repos. Propose a single source of truth."

**Expand/contract** (parallel change) — add the new, migrate, then remove the old.
*When:* schema or API changes with live clients.
*Example:* "Rename this field with expand/contract: add, dual-write, migrate readers, remove."

**Backpressure** — slow producers when consumers can't keep up.
*When:* producers can outrun consumers.
*Example:* "Telemetry spikes 10x. Design backpressure instead of letting the queue grow without limit."

**Hyrum's law** — every observable behavior will be depended on by someone.
*When:* changing undocumented behavior.
*Example:* "Hyrum's law: which clients might rely on the current error ordering?"

**Least privilege** — grant only the permissions needed.
*When:* IAM, service accounts, tokens.
*Example:* "Write the policy with least privilege and justify each permission."

**YAGNI** — "you aren't gonna need it": don't build for imagined futures.
*When:* unrequested abstractions.
*Example:* "YAGNI: remove any interface with only one implementation."

## 3. Implementation

**Red/green TDD** — write the test, see it fail, make it pass.
*When:* well-defined behavior or a bug fix.
*Example:* "Add token expiry. Use red/green TDD."

**First run the tests** — establish a baseline and learn the test setup.
*When:* starting in any repo.
*Example:* "First run the tests, then add pagination."

**Smallest diff that works** — minimal change, no drive-by refactors.
*When:* the agent tends to rewrite too much.
*Example:* "Fix the nil pointer. Smallest diff that works."

**Boy scout rule, but don't widen scope** — tidy what you touch, nothing more.
*When:* small cleanup is welcome, scope creep isn't.
*Example:* "Boy scout rule for the functions you touch only."

**Match existing conventions** — copy the codebase's house style.
*When:* established codebases.
*Example:* "Read two sibling handlers first and match their error wrapping and logging."

## 4. Debugging

**Minimal reproducible example** — the smallest case that shows the bug.
*When:* a bug tangled up with a big system.
*Example:* "Build a single Go test that reproduces the consumer stall, with no other services."

**Bisect it** — binary search through history or inputs.
*When:* it used to work.
*Example:* "Latency regressed between v2.3 and v2.6. Bisect with git bisect and the benchmark."

**Five whys** — keep asking why until you reach a fixable cause.
*When:* postmortems, shallow fixes.
*Example:* "Do five whys and stop at something process or tooling can change."

**Falsify your hypothesis before fixing** — try to disprove your theory first.
*When:* the agent jumps to a plausible cause.
*Example:* "What evidence would rule out the race theory? Check it before patching."

**Root cause, not symptom** — fix why it happens, not how it shows.
*When:* the proposed fix is a retry, a sleep or a nil check.
*Example:* "A retry hides this. Why does the message arrive before the record exists?"

**Diff working vs. broken** — list every difference between the good and bad cases.
*When:* works in one environment and not another.
*Example:* "Staging works, prod fails. Diff config, versions, env and data shape."

**Read the error literally** — parse the actual message word by word.
*When:* the agent pattern-matches to a familiar bug.
*Example:* "Read the error literally. What exactly is nil, and where?"

**Print the actual values** — observe instead of reasoning.
*When:* reasoning isn't converging.
*Example:* "Stop theorizing; log the actual values at each step and run it."

**Heisenbug** — a bug that changes when observed, usually timing or shared state.
*When:* flaky or vanishing bugs.
*Example:* "Treat it as a Heisenbug: run with -race and -count=100."

## 5. Verification

**Prove empirically** — run it and show the output.
*When:* "this should work," or claims about performance.
*Example:* "Run the benchmark before and after and show the numbers."

**Characterization tests** — pin current behavior, bugs included, before changing it.
*When:* refactoring untested legacy code.
*Example:* "Write characterization tests for the billing calculator before refactoring."

**Property-based / adversarial tests** — test general properties against generated or hostile inputs.
*When:* parsers, serializers, external data.
*Example:* "Property tests for the VIN parser: round-trip, empty, Unicode, very long."

**Check for vacuous truth** — "all of nothing" is true; make sure tests and checks can't pass on empty input.
*When:* tests, auth checks, "all valid" logic.
*Example:* "Can this permission check pass with an empty roles list? Can this test pass with zero cases?"

**What would make this test pass while the code is wrong?** — check that the test discriminates.
*When:* reviewing tests, especially agent-written ones.
*Example:* "For each test, answer that question and strengthen the test if there's an answer."

**Mutation testing** — break the code on purpose and confirm a test fails.
*When:* checking test strength.
*Example:* "Flip five conditions and confirm a test fails for each."

**Test the unhappy path** — failures, timeouts, duplicates, partial writes.
*When:* tests only cover success.
*Example:* "Cover timeouts, a duplicate message and a downstream 503."

**Golden files** — compare against saved expected output.
*When:* large structured output.
*Example:* "Use golden files for JSON output, with an -update flag."

**Fuzz it** — feed random or mutated input to find crashes.
*When:* decoders, parsers, anything taking bytes from outside.
*Example:* "Write a Go native fuzz test for the payload decoder and run it for 60 seconds."

**Load test to the knee** — find where latency starts climbing.
*When:* capacity planning, autoscaling.
*Example:* "Find where p99 bends upward and report the requests per second there."

## 6. Review

**Review as a hostile senior engineer** — real criticism, not approval.
*Example:* "Review this MR as a hostile senior engineer who's been paged for this service."

**Separate facts from inferences** — mark what was observed vs. deduced.
*Example:* "Summarize the outage, separating facts seen in logs from inferences."

**Confidence level per claim** — flag what needs checking.
*Example:* "Explain the auth flow with a confidence level per claim."

**Linear walkthrough** — trace the code in execution order.
*Example:* "Give me a linear walkthrough from main() to handling one request."

**Write it as a PR description** — what, why, how tested, risks.
*Example:* "Summarize the change as a PR description."

## 7. Operations

**Rollback plan** — how to undo, and what can't be undone.
*Example:* "Write the rollback plan first and flag irreversible steps."

**Canary / dark launch** — expose to a small slice, or run in shadow mode.
*Example:* "Dark launch: compute both results, serve the old one, log mismatches."

**Thundering herd** — many clients acting at once after a trigger.
*Example:* "If 100k vehicles reconnect after an outage, add jitter and backoff."

**Poison message / dead-letter queue** — handle messages that always fail.
*Example:* "Add a DLQ with a retry limit for poison messages."

**Observable by default** — logs, metrics and traces from day one.
*Example:* "Structured logs with request IDs, RED metrics, spans on every outbound call."

**Runbook-ready** — on-call can act on it without you.
*Example:* "List the alerts, what each means, and the first three checks."

**Graceful degradation** — lose a feature, not the whole service, when a dependency fails.
*Example:* "If the pricing service is down, serve cached prices and show a banner."

## 8. Steering the agent

**Plan, then stop** — propose an approach and wait for approval.
*Example:* "Plan, then stop. Don't edit files until I approve."

**Done means tests pass** — a concrete exit criterion.
*Example:* "Done means tests pass and lint is clean; otherwise tell me what's blocking you."

**Checkpoint commits** — commit after each green step.
*Example:* "Checkpoint commit after each green step, with why in the message."

**Decision log** — record choices and the alternatives considered.
*Example:* "Keep DECISIONS.md: choice, alternatives, reason."

**Tradeoff table** — options compared on named axes.
*Example:* "Tradeoff table: streaming vs. polling vs. MQTT on latency, cost, complexity and failure modes."

## 9. Concept vocabulary

Useful when describing behavior and requirements precisely.

- **Perceived latency** — how slow it feels, not how slow it is. "Optimize perceived latency with skeletons and prefetch."
- **Optimistic UI** — show success before the server confirms, and roll back on failure. Requires idempotent endpoints.
- **Progressive disclosure** — simple first, complexity on demand. Good for APIs, CLIs and docs.
- **Information scent** — names, errors and logs that lead the reader toward the answer. "Rewrite these errors for strong information scent."
- **Coyote time** — a grace window that accepts slightly late input or actions (lease grace periods, undo send).
- **Hitstop / impact frame** — a deliberate pause or strong signal that marks an important state change.
- **Liveness vs. safety** — "something good eventually happens" vs. "nothing bad ever happens." "State the safety and liveness properties of this protocol."
- **Deadlock freedom** — no circular waits. "Prove deadlock freedom: lock ordering or timeouts."
- **Linearizability** — each operation appears to take effect at one instant. "Is this store linearizable, or only eventually consistent? Which do callers need?"
- **Vacuously true** — a claim about every member of an empty set is true; watch for it in tests and checks.

## 10. Coverage and enumeration

For when there are too many states, use cases or workflows to hold in your head. Most of these turn "think about everything" into a table the model must fill in completely, so gaps show up as empty cells.

### Enumerate everything as a grid

**Traceability matrix** — requirements × design × code × tests; every requirement maps to at least one test and every test to a requirement.
*When:* proving a spec is fully implemented and tested.
*Example:* "Build a traceability matrix from the PRD's requirements to the handlers and tests. Flag rows with no test."

**State transition table** — every state × every event, each cell giving the next state, or "invalid" plus how it's handled. Empty cells are bugs.
*When:* any state machine, explicit or hidden in flags.
*Example:* "Build a state transition table for the charging session. Every state × every event, no blank cells."

**N-switch coverage** — 0-switch tests every single transition; 1-switch tests every pair of back-to-back transitions.
*When:* deciding how deeply to test a state machine.
*Example:* "Generate tests for 0-switch coverage, plus 1-switch for anything involving a disconnect."

**Decision table** — every combination of conditions → the action taken; exposes missing combinations and contradictory rules.
*When:* business rules with several interacting conditions.
*Example:* "Decision table for whether a remote unlock is allowed: owner/shared, online/offline, firmware version, region."

**CRUD matrix** — entities × use cases, marking which use case creates, reads, updates or deletes each entity.
*When:* finding orphaned data, missing deletes, or unexpected writers.
*Example:* "CRUD matrix of collections × gRPC endpoints. What creates data that nothing ever deletes?"

**Access control matrix** — roles × resources × actions.
*When:* auth design and audits.
*Example:* "Access control matrix for owner, driver, guest and fleet admin across every vehicle command."

**Compatibility matrix** — client version × server version × firmware version (or any set of independently deployed parts).
*When:* removing or changing fields, protocols or behavior that older clients use.
*Example:* "Last 4 app versions × current API × 3 firmware lines. Which cells break if we remove field X?"

**Truth table** — every input combination of a boolean rule.
*When:* complex conditionals and feature-flag logic.
*Example:* "Write the truth table for this flag condition and compare it against the code."

### Shrink the grid without missing coverage

**Equivalence partitioning** — group inputs that behave the same and test one from each group.
*When:* large input spaces.
*Example:* "Partition the inputs to this pricing function into equivalence classes; one test per class."

**Boundary value analysis** — test at and on either side of each edge (0, 1, max, max+1).
*When:* numeric ranges, limits, sizes, dates.
*Example:* "Equivalence partitioning plus boundary value analysis for battery-percentage inputs."

**Pairwise / all-pairs (combinatorial) testing** — cover every pair of parameter values in a small fraction of the full set of combinations; catches most bugs caused by settings interacting.
*When:* many independent parameters.
*Example:* "Generate a pairwise test set across region × vehicle model × app version × account type."

**Classification tree method** — split each input into classes as a tree, then pick test combinations from the leaves.
*When:* structuring test design for inputs with many dimensions.
*Example:* "Build a classification tree for the trip-planner inputs, then choose a minimal set of combinations."

**Combinatorial / state explosion** — names the problem, so the model reduces the space on purpose instead of quietly skipping cases.
*When:* the full matrix is too big.
*Example:* "There's state explosion here. Say how you're reducing the space and what that leaves untested."

**Hierarchical states (statecharts)** — nest substates so you don't need 1,000 flat states.
*When:* a flat state machine has blown up.
*Example:* "Restructure as a statechart with nested Connected/Disconnected substates."

### Cover the non-happy paths

**Main success scenario + extensions** — Cockburn-style "fully dressed" use cases: each step lists what can go wrong and what happens next.
*When:* writing or reviewing use cases and workflows.
*Example:* "Write it as a fully dressed use case: main success scenario, then extensions for every step."

**FMEA (failure mode and effects analysis)** — per component: how it can fail, the effect, how it's detected, the severity.
*When:* risk analysis of a pipeline or system.
*Example:* "FMEA on the OTA update pipeline. Rank by severity × likelihood × how hard it is to detect."

**Fault tree analysis** — start from a bad outcome and work backward through every combination of causes.
*When:* a specific failure must never happen.
*Example:* "Fault tree for 'car unlocks without an owner request'."

**HARA / ASIL** — hazard analysis and risk assessment and its integrity levels, from ISO 26262 (automotive functional safety).
*When:* features that can affect vehicle safety.
*Example:* "Do a HARA-style pass on this remote-start feature: hazards, situations, severity, controllability."

**Failure injection matrix** — every dependency × every failure type (timeout, error, slow, duplicate, out of order, partial write).
*When:* any service with downstream calls.
*Example:* "Each downstream call × {timeout, 5xx, slow, duplicate, reordered}. Say what happens in each cell."

**Saga with compensating actions** — for each step of a multi-step workflow, how to undo it if a later step fails.
*When:* workflows that span services or transactions.
*Example:* "Model the subscription purchase as a saga. Give each step its compensating action."

**Negative testing** — invalid, malicious or out-of-order input, tested on purpose.
*When:* any input surface.
*Example:* "Add negative tests: malformed payloads, replayed requests, commands for a vehicle the user doesn't own."

### Check that the set is complete

**MECE (mutually exclusive, collectively exhaustive)** — categories don't overlap and nothing is left out.
*When:* grouping many cases, workflows or requirements.
*Example:* "Group these 400 workflows MECE: each in exactly one bucket, none left over."

**Exhaustiveness checking** — every enum value is handled; in Go, the `exhaustive` linter enforces this for switches.
*When:* adding enum values or states.
*Example:* "Make every switch on VehicleState exhaustive, with no default case that silently swallows new states."

**Reachability analysis** — find states you can never get into (dead) and states you can never leave (sinks).
*When:* validating a state machine.
*Example:* "List the unreachable states and the sinks in this state machine."

**Gap analysis** — compare what's specified against what's implemented and what's tested.
*When:* audits, migrations, and checking a spec against reality.
*Example:* "Gap analysis between the API spec, the handlers and the tests: three columns, flag mismatches."

**Model checking (TLA+)** — a tool explores every reachable state of a written spec to find invariant violations.
*When:* concurrency or distributed protocols make the matrix too big to check by hand.
*Example:* "Write a TLA+ spec of the lease protocol with the invariant 'at most one holder', and model-check it."

### Discover the workflows in the first place

**Event storming** — map domain events, the commands that trigger them, and the policies that react.
*When:* you don't yet know all the workflows.
*Example:* "Event storm the vehicle-sharing domain from these protos and topics. List every domain event and what reacts to it."

**Service blueprint / swimlane diagram** — one lane per actor (user, app, cloud, vehicle) to show handoffs and where things can fail.
*When:* workflows that cross systems.
*Example:* "Draw a swimlane of the digital-key flow: user, app, cloud, vehicle. Mark every handoff that can fail."

### A combination that works

Event storming to find the workflows → state transition table and failure injection matrix to cover them → traceability matrix to prove each has a test.

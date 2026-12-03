# Code structure, testing, performance and delivery jargon

Extends the lifecycle terms in `jargon.md` for prompts about how code is shaped, how tests are built, how speed is measured and how work is shipped.

Each entry: **Phrase** — what it means. *Example:* a sample prompt.

## Contents
1. Code structure
2. Compatibility
3. Test construction
4. Performance
5. Delivery and documentation

---

## 1. Code structure

**Coupling and cohesion** — how much modules depend on each other; how well the contents of one module belong together.
*Example:* "Where is coupling highest between these packages? Propose a split that raises cohesion."

**Deep modules** — a small interface hiding a lot of behavior (Ousterhout).
*Example:* "This package exports 40 functions. Redesign it as a deep module with a narrow interface."

**Leaky abstraction** — callers have to know the internals to use it correctly.
*Example:* "Where does this repository interface leak Mongo details to its callers?"

**Seam** — a place where behavior can be swapped without editing the code around it.
*Example:* "Find a seam where we can substitute the vehicle gateway in tests."

**Dependency inversion** — depend on a small interface you define, not a concrete implementation. In Go: accept interfaces, return structs.
*Example:* "Have the handler accept a two-method interface instead of the full client."

**Command-query separation** — a function either changes state or returns data, not both.
*Example:* "GetOrCreateSession does both. Apply command-query separation."

**Pure function** — same input, same output, no side effects.
*Example:* "Extract the eligibility rules into a pure function."

**Guard clauses** — handle the edge cases first and return early, leaving the main path unindented.
*Example:* "Flatten this with guard clauses."

**Cyclomatic complexity** — the number of independent paths through a function.
*Example:* "List functions with cyclomatic complexity above 15 and split the worst three."

**Rule of three** — duplicate twice; abstract on the third occurrence.
*Example:* "Don't extract a helper yet. Rule of three."

**Code smells by name** — shotgun surgery (one change touches many files), primitive obsession (strings and ints where a type belongs), feature envy (a function mostly using another type's data).
*Example:* "Adding a region meant editing 14 files. That's shotgun surgery; where should the knowledge live?"

**Dead code** — code nothing calls.
*Example:* "Find dead code with a tool, not by reading, and delete it in its own commit."

**Law of Demeter** — talk to your direct collaborators, not through them.
*Example:* "Replace a.B().C().D() chains with a method on the thing we actually hold."

## 2. Compatibility

**Backward and forward compatible** — new code reads old data; old code tolerates new data.
*Example:* "Is this proto change backward and forward compatible? Old app versions will see the new field."

**Tolerant reader (Postel's law)** — ignore unknown fields and accept reasonable variation in input.
*Example:* "Make the client a tolerant reader: unknown enum values map to a safe default, not an error."

**Deprecation path** — announce, measure remaining use, then remove.
*Example:* "Write the deprecation path for v1: a usage metric, a warning header, a removal date."

**Semantic versioning** — the version number says whether a change breaks callers.
*Example:* "Is this a major, minor or patch change under semver? Justify it."

**Backfill** — populate a new field or table for existing records.
*Example:* "Plan the backfill: batched, resumable, rate-limited, safe to run twice."

## 3. Test construction

**Test pyramid** — many fast unit tests, fewer integration tests, very few end-to-end.
*Example:* "Where does this suite invert the test pyramid? Move what you can down a level."

**Test doubles: fake, stub, mock** — a fake is a working lightweight implementation; a stub returns canned answers; a mock asserts on calls.
*Example:* "Use an in-memory fake for the repository, not a mock that asserts call order."

**Test behavior, not implementation** — tests should survive a refactor.
*Example:* "These tests break on every refactor. Rewrite them against behavior at the public interface."

**Arrange-act-assert** — set up, do one thing, check.
*Example:* "Restructure each test as arrange-act-assert with a single act."

**Table-driven tests** — one test body, many rows of input and expected output. The Go idiom.
*Example:* "Convert these eight near-identical tests into one table-driven test with named cases."

**Hermetic tests** — no network, no shared state, no dependence on the machine.
*Example:* "Make the suite hermetic: no real NATS, no reliance on the local timezone."

**Inject the clock** — pass time (and randomness) in, so tests are deterministic.
*Example:* "Replace time.Now() with an injected clock and test the expiry at exact boundaries."

**Order-independent tests** — each test passes alone and in any order.
*Example:* "Run with -shuffle=on and fix any test that depends on another."

**Contract tests** — verify that a provider still meets what each consumer relies on.
*Example:* "Add a contract test for the fields the mobile app reads from this response."

**Smoke test** — a quick check that the deployed thing starts and answers.
*Example:* "Add a post-deploy smoke test: health endpoint plus one real read."

## 4. Performance

**Profile before optimizing** — measure where the time goes; don't guess.
*Example:* "Take a CPU and allocation profile with pprof before changing anything."

**Hot path** — the code that runs on most requests.
*Example:* "Which of these changes are on the hot path? Optimize only those."

**N+1 query** — one query for a list, then one more per item.
*Example:* "Find N+1 queries in ListVehicles and batch them."

**Algorithmic complexity (big-O)** — how cost grows with input size.
*Example:* "What's the complexity in number of vehicles? What happens at 10x fleet size?"

**Allocations / escape analysis** — in Go, what ends up on the heap and pressures the garbage collector.
*Example:* "Report allocs/op and use -gcflags=-m to see what escapes in the decode loop."

**Lock contention** — goroutines queueing for the same mutex.
*Example:* "Check the mutex profile for contention on the session map."

**Batching** — do many small operations as one.
*Example:* "Batch the Mongo writes with a size limit and a time limit."

**Cache invalidation** — when and how a cached value stops being served.
*Example:* "For this cache state the TTL, what invalidates it, and how stale a read can be."

**Amdahl's law** — speeding up one part helps only as much as that part's share of the total.
*Example:* "Serialization is 5% of request time. By Amdahl's law, is this optimization worth it?"

**Premature optimization** — tuning before there's a measured problem.
*Example:* "Is there a measurement that justifies this complexity, or is it premature optimization?"

## 5. Delivery and documentation

**Tracer bullet / walking skeleton** — the thinnest end-to-end path through every layer, built first.
*Example:* "Build a walking skeleton: app call → gateway → service → vehicle stub, with one field."

**Vertical slice** — one complete user-visible behavior through all layers, not one layer at a time.
*Example:* "Split this epic into vertical slices that each ship alone."

**Spike** — a timeboxed throwaway experiment to answer one question.
*Example:* "Do a two-hour spike: can JetStream give us per-vehicle ordering? Throw the code away after."

**Atomic commits** — each commit does one thing and leaves the build green.
*Example:* "Split this into atomic commits: rename, refactor, behavior change."

**Stacked diffs** — a chain of small reviewable changes instead of one large one.
*Example:* "Break the MR into a stack of four, each reviewable in ten minutes."

**Ship dark behind a feature flag** — deploy the code switched off, then enable it gradually.
*Example:* "Ship it dark behind a flag, default off, with a kill switch."

**Trunk-based development** — short-lived branches merged to main often.
*Example:* "Plan this for trunk-based delivery: nothing lives on a branch more than a day."

**ADR (architecture decision record)** — a short note: context, decision, consequences.
*Example:* "Write an ADR for choosing NATS over Kafka here."

**Explain why, not what** — comments and docs give the reason; the code already shows the action.
*Example:* "Rewrite these comments to explain why. Delete any that restate the code."

**C4 model** — diagrams at four zoom levels: context, containers, components, code.
*Example:* "Draw the C4 context and container diagrams for the charging domain."

**Diátaxis** — four kinds of docs kept apart: tutorial, how-to, reference, explanation.
*Example:* "This README mixes all four Diátaxis types. Split it."

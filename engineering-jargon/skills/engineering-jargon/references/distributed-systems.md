# Concurrency and distributed systems jargon

For prompts about services that talk over a network, share state, or run things in parallel. Already in `jargon.md`: idempotent and retry-safe, backpressure, thundering herd, poison message, saga, liveness, deadlock freedom, linearizability.

Each entry: **Phrase** — what it means. *Example:* a sample prompt.

## Contents
1. Concurrency in one process
2. Calls between services
3. Messaging and delivery
4. Shared state and consistency

---

## 1. Concurrency in one process

**Data race vs. race condition** — a data race is unsynchronized access to memory; a race condition is any bug that depends on timing, even with locks.
*Example:* "Run with -race for data races, then reason separately about race conditions between these two handlers."

**Goroutine leak** — a goroutine blocked forever on a channel or call that never returns.
*Example:* "Check every goroutine started here for leaks: what makes each one exit?"

**Context cancellation** — stop work when the caller gives up.
*Example:* "Thread ctx through every call and check that cancellation actually stops the loop."

**Lock ordering** — always take locks in the same order to avoid deadlock.
*Example:* "Document the lock ordering for these three mutexes and verify every path follows it."

**Critical section** — the code that runs while holding a lock; keep it short, with no I/O.
*Example:* "Shrink the critical section: no network calls while holding the mutex."

## 2. Calls between services

**Fallacies of distributed computing** — the network is not reliable, fast, secure or unchanging.
*Example:* "Review this client against the fallacies of distributed computing. Which one does it assume?"

**Deadline propagation / timeout budget** — one overall deadline shared down the call chain, not a fresh timeout at each hop.
*Example:* "The request has a 2s budget. Propagate the deadline so downstream calls can't outlive it."

**Exponential backoff with jitter** — wait longer after each failure, with randomness so clients don't retry in step.
*Example:* "Replace the fixed 1s retry with exponential backoff and full jitter, capped at 30s."

**Retry storm / retry budget** — retries at every layer multiply load on a struggling service; cap them.
*Example:* "Three layers each retry 3 times. That's 27 calls. Set a retry budget and retry at one layer only."

**Circuit breaker** — stop calling a failing dependency for a while, then probe.
*Example:* "Add a circuit breaker around the pricing call, and say what the caller gets while it's open."

**Bulkhead** — separate resource pools, so one slow dependency can't use up everything.
*Example:* "Give each downstream its own connection pool as a bulkhead."

**Load shedding** — reject work early when overloaded, instead of serving everything slowly.
*Example:* "Under overload, shed load at the edge with a 429 rather than queueing."

**Head-of-line blocking** — one slow item holds up everything queued behind it.
*Example:* "A slow vehicle blocks the whole partition. Remove the head-of-line blocking."

## 3. Messaging and delivery

**At-least-once / at-most-once / effectively-once** — which delivery guarantee you have, and so whether you must handle duplicates or losses.
*Example:* "State the delivery guarantee of each topic. For at-least-once, show the dedupe."

**Idempotency key** — a client-supplied ID that lets the server recognize a repeated request.
*Example:* "Add an idempotency key to CreateSession and store results for 24 hours."

**Dual-write problem** — writing to a database and a queue separately; one can succeed while the other fails.
*Example:* "This handler writes to Mongo, then publishes. Name the dual-write failure and fix it."

**Transactional outbox** — write the event to the database in the same transaction, and publish it from there.
*Example:* "Use a transactional outbox so the state change and the event can't diverge."

**Ordering guarantee** — what order messages arrive in, usually per key only.
*Example:* "What ordering does this consumer assume? Is it guaranteed per vehicle or not at all?"

**Consumer lag** — how far behind the consumer is.
*Example:* "Alert on consumer lag and say what users see when it's 10 minutes behind."

**Hot key / hot partition** — one key gets a large share of traffic and overloads its shard.
*Example:* "Partitioning by fleet ID creates a hot partition for the largest fleet. Propose another key."

**Tombstone** — a marker that says "deleted", so the delete propagates instead of the record reappearing.
*Example:* "Deletes are being resurrected by late updates. Use tombstones."

## 4. Shared state and consistency

**Lost update** — two writers read, modify and write back; one change vanishes.
*Example:* "Two requests update vehicle settings at once. Show how a lost update happens here."

**Optimistic concurrency (compare-and-swap)** — write only if the version is still the one you read.
*Example:* "Add a version field and make the update a compare-and-swap. Retry on conflict."

**Fencing token** — a number that rises with each lock grant, so a stale lock holder's writes are rejected.
*Example:* "A paused worker can wake up still believing it holds the lease. Add a fencing token."

**Split brain** — two nodes both believe they're the leader.
*Example:* "What prevents split brain if the network partitions between the two schedulers?"

**Clock skew** — machines disagree about the time; don't order events by wall clock.
*Example:* "This uses timestamps for last-write-wins. What does 5 seconds of clock skew break?"

**Eventual consistency / read-your-writes** — replicas catch up later; decide whether a user must see their own change at once.
*Example:* "After a user renames their car, do they get read-your-writes or might the old name show?"

**CAP trade-off** — during a partition, choose between answering and being correct.
*Example:* "During a partition, should unlock requests fail or use cached permissions? State the CAP choice."

**Quorum** — a majority must agree before a read or write counts.
*Example:* "What write concern and read concern does this need? Is a quorum write required?"

**Stale read** — data served from a cache or replica that's behind.
*Example:* "Which reads here can be stale, by how much, and which can't?"

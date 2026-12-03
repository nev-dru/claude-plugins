# Security jargon

For prompts that design, implement or review anything reachable by an untrusted caller. "Least privilege" and "access control matrix" are in `jargon.md`.

Each entry: **Phrase** — what it means. *Example:* a sample prompt.

**Threat model (STRIDE)** — list who could attack what and how: spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege.
*Example:* "Threat model the digital-key flow with STRIDE. One row per threat, with its mitigation."

**Attack surface** — every entry point an attacker can reach.
*Example:* "List the attack surface of this service: endpoints, topics, admin tools, config. What can we remove?"

**Trust boundary** — where data crosses from a less trusted zone to a more trusted one; validate and authorize there.
*Example:* "Mark the trust boundaries in this flow and show what is checked at each one."

**Abuse cases** — use cases written from the attacker's side.
*Example:* "For each use case, write the matching abuse case and how it's blocked."

**Defense in depth** — several independent layers, so one failure isn't a breach.
*Example:* "If the gateway auth check were bypassed, what stops the request? Add defense in depth."

**Fail closed** — on error or missing data, deny.
*Example:* "If the permissions service times out, does this fail open or fail closed? Make it fail closed."

**Secure by default** — the safe configuration needs no extra steps.
*Example:* "Make the client secure by default: TLS verification on, no way to pass an empty token."

**Object-level authorization (IDOR)** — check the caller may act on this specific object, not just that they're logged in.
*Example:* "Audit every endpoint that takes a vehicle ID for IDOR: is ownership checked on each call?"

**Tenant isolation** — one customer can never read or affect another's data.
*Example:* "Prove tenant isolation: show the query filter that scopes every read to the caller's account."

**Confused deputy** — a privileged service tricked into acting for a caller who lacks the privilege.
*Example:* "This service calls downstream with its own credentials. Is it a confused deputy? Pass the caller's identity through."

**TOCTOU (time of check to time of use)** — the state changes between checking it and acting on it.
*Example:* "Find TOCTOU gaps: where do we check permission, then act later on stale state?"

**Replay attack / nonce** — a captured valid request sent again; block it with a single-use value or a short expiry.
*Example:* "Can a captured unlock command be replayed? Add a nonce and an expiry."

**Treat all input as untrusted** — includes headers, file names, message payloads, and text an LLM will read (prompt injection).
*Example:* "Treat MR comments as untrusted input to the review bot. How could a comment hijack it?"

**Injection** — input interpreted as code or query syntax.
*Example:* "Check every Mongo query built from request fields for operator injection."

**Secrets hygiene** — no secrets in code, logs, error messages, or URLs.
*Example:* "Grep for secrets hygiene problems: tokens in logs, errors that echo credentials, keys in query strings."

**Constant-time comparison** — compare secrets without leaking how many characters matched.
*Example:* "Use a constant-time comparison for the webhook signature."

**Rate limiting / abuse budget** — a cap per caller, so one client can't exhaust the service or brute-force a secret.
*Example:* "Add per-account rate limiting to pairing attempts. What's the lockout policy?"

**Audit trail** — a tamper-resistant record of who did what, and when.
*Example:* "Every remote command needs an audit trail entry: actor, vehicle, action, result."

**Supply chain / pinned dependencies** — know and fix the exact versions you build with.
*Example:* "Pin dependencies by hash and list any that changed maintainers recently."

**Blast radius of a leaked credential** — what one stolen key can reach.
*Example:* "If this service's token leaks, what can the holder do? Narrow its scope."

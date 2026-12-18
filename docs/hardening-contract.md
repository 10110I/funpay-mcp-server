# Completion contract — FunPay MCP audit hardening

Baseline: `6927621af35083b8f125efcdbf9384ac3691087c` (upstream and owner's public fork).
Scope: repair the audited MCP implementation, not the DobroAI resale worker or a live deployment.

## Acceptance

- Balance/sales MCP wrappers call supported account signatures; sales filters become ordinary query parameters, with bounded positive limits.
- Batch chat histories and order counters are actually registered; tool discovery matches documentation.
- Mutations are absent by default and explicitly allowlisted at process startup. The account facade also denies unapproved writes before initialization/network access. No model-supplied boolean alone authorizes a mutation.
- Permitted writes require a bounded caller operation ID. A private durable journal atomically reserves account + operation ID + payload identity before effect. Concurrent or restarted ambiguous calls cannot blindly replay a write; confirmed calls reuse their verified receipt.
- A message needs a positive server ID and exact-history read-back; a refund needs the exact order's refunded state; lot edits/deletes need matching fields from the exact lot. Missing/malformed acknowledgements or failed read-back cannot produce success. Unsupported unverified effects remain explicitly unavailable rather than fabricated.
- Order parsing requires independent order identity and structural evidence. Missing or unknown states never become `closed`/`paid` by default. Login pages and mismatched objects fail closed.
- Public catalog parsing uses actual per-game boundaries, stable nonzero IDs and deduplicated per-game subcategories; parse drift cannot silently look like an empty catalog to account consumers.
- One process reuses its session and serializes its request throttle; it closes resources at shutdown and rejects cross-origin/redirect credential forwarding. Exceptions do not copy response bodies, cookie values or private message payloads into tool errors.
- README/configuration accurately distinguish offline proof, public-catalog proof and absent authenticated/live-write proof. Secrets/runtime state remain ignored and out of Git.

## Proof

- Regression tests observed failing against the baseline, then green for supported behavior.
- Offline pytest has a deny-network guard and a real stdio MCP subprocess smoke under a cleared environment. Concurrency, restart, timeout, target mismatch and permission tests exercise the safety seam.
- Frozen dependency install, lint, build and installed-wheel stdio smoke.
- An unauthenticated public FunPay homepage is parsed without cookies; only sanitized structural catalog fixtures enter Git.
- One fresh-context review bound to an immutable artifact; blocking findings fixed and verified.
- Push a repair branch and PR to `10110I/funpay-mcp-server`, read back exact remote SHA and all CI child checks. Do not merge or connect a working account without separate authorization.

## Boundaries and recovery

Owned paths: source, tests/structural fixtures, package/dependency lock, CI, README/config examples and these docs in this dedicated clone/branch.
Prohibited: credentials, original audit workspace, unrelated repositories, working-account reads/writes, real messages/refunds/lot edits, supplier purchases, production configuration.
States: unapproved/invalid inputs are not attempted; a reserved/uncertain write is never automatically retried; only independent read-back allows a confirmed receipt. An operator must reconcile uncertain operations manually; no generic reset/retry escape hatch.
Risks retained: FunPay is an unofficial web integration and markup/protocol can change; no authenticated canary is authorized in this task; account resale/marketplace policy is outside this repair; library/network safety is not a blanket security certification.

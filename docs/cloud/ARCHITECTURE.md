# Frost & Foundry — Cloud Architecture (Plan B)

Status: **deployed and verified** (milestone 8B/8C, 2026-12-20) at https://dq5zk8dlcb0yl.cloudfront.net. Milestone 10B (2026-12-21) added per-function reserved concurrency after the quota increase; see §6 and `EXPERIMENTS.md` E16. Measurements are in `EXPERIMENTS.md` E13 and [CAPACITY.md](CAPACITY.md) §10. Region **ap-south-1 (Mumbai)**, AWS Free account plan. Data model, algorithms and invariants: [DESIGN.md](DESIGN.md). Requirement IDs: [REQUIREMENTS.md](REQUIREMENTS.md). Measurements: [CAPACITY.md](CAPACITY.md).

## 1. Shape

```
browser ──HTTPS──► CloudFront ──/*──────► S3 site bucket (private, origin access control)
                        │
                        └──/api/*──(X-Origin-Verify)──► API Gateway HTTP API (route throttles)
                                                          │
          ┌───────────────────────────────────────────────┼────────────────────────────────┐
          ▼                                               ▼                                ▼
   Gameplay λ (1024 MB)                       Interactive AI λ (1769 MB)        Spectator AI λ (1769 MB)
   create/get/act/resign/records/             versus engine turn,               spectated engine turn,
   positions/lab/health; never searches       interactive lease pool (2)        spectator pool (1), paced 5 s
          │                                               │                                │
          └───────────────► DynamoDB (sessions, history, leases, counters) ◄───────────────┘
                                  │ terminal commit marks archive pending
                                  ▼
                   S3 archive bucket (private, versioned, retained)  ◄── Sweep λ (every 10 min):
                                                                          archive recovery, 7-day expiry
```

Milestone 10B kept this topology and changed only each function's Lambda concurrency allocation:

```
                      before 10B (E13, quota 10)            after 10B (E16, quota 1,000)
Gameplay λ           ┐                                      reserved 20
Interactive AI λ     ├─ one shared pool of 10 executions    reserved 8   (admission still 2 searches)
Spectator AI λ       │  (no reservations possible)          reserved 3   (admission still 1 search, paced 5 s)
Sweep λ              ┘                                      reserved 2
other account work      shared with the above               967 unreserved
```

A reservation is both a guaranteed share and a maximum. It isn't provisioned concurrency: nothing is pre-warmed, and it costs nothing.

All functions are one package (`cloud/`) over the unchanged authoritative `core/` and `engine/`. There is no orchestration function: API Gateway routes each workload directly to its own function, and each AI request is exactly one execution, which performs one search.

## 2. Components

| Component | Responsibility | Key settings |
| --- | --- | --- |
| CloudFront (edge stack) | Public HTTPS, same-origin routing (`/*` site, `/api/*` API), compression, security headers. Adds the secret `X-Origin-Verify` header to API requests. | API behaviour: custom cache policy (TTL 0/0/1 s, `Authorization` in key so it is forwarded), origin policy forwards `Content-Type` and `CloudFront-Viewer-Address` only. Site: managed CachingOptimized. |
| S3 site bucket | Built frontend. | Private, public access blocked, origin access control, TLS-only. |
| HTTP API | Routing and best-effort throttling per route. | Default 20 rps / burst 40; create 2/10; `ai-move` 3/6; `spectate-move` 1/2. Access logs without headers or bodies. |
| Gameplay function | Sessions, human actions (local and versus), resign, records, positions, lab (precomputed per release), evidence (allowlisted), presets, health. | 1024 MB, 10 s timeout. |
| Interactive AI function | Engine turns in versus games. | 1769 MB (one vCPU), 15 s timeout, pool `interactive` = 2 leases. |
| Spectator AI function | Engine turns in spectated games; checks stored mode. | 1769 MB, 15 s, pool `spectator` = 1 lease, 5 s server pause. |
| Sweep function | Scheduled reconciliation: archives finished games whose inline archive failed; expires sessions inactive for 7 days. | Every 10 min, 512 MB, 120 s, at most 25 games per kind per run. |
| DynamoDB table | Current state item per game, one history item per ply, lease slots, abuse counters; sparse index of games needing background work. | On-demand, PITR, deletion protection, retained on stack deletion. |
| S3 archive bucket | Immutable JSON record of every finished game (`games/v1/<id>.json`), written once with `If-None-Match`. | Private, versioned, SSE-S3, TLS-only, retained on stack deletion. No lifecycle expiry. |
| CloudWatch Logs | Function and access logs (structured JSON lines). | 14-day retention. |
| AWS Budgets (optional) | Spend alerts at 50 % / 80 % actual and 100 % forecast of the monthly amount. | Created only if an alert email is supplied. Alerts only; not a cap. |

## 3. Request flows

- **Create:** Gameplay → per-viewer creation counter → server-chosen seed → `PutItem` (new id must not exist) → snapshot plus the session key, returned once.
- **Read, record, positions:** consistent read of the state item and a paginated query of history items, then the same serializer as the local server.
- **Human action** (local or versus): load → controller validation, with weather drawn only at a real round boundary → one transaction:
  - the state item conditioned on the expected revision;
  - one new history item, which must not already exist.
- **Engine turn:**
  1. Load the game and check the stored mode, turn, revision and pacing.
  2. Claim a lease slot in the route's pool; if none is free, return 503 with `Retry-After`.
  3. Claim the game, conditioned on the revision, no live claim, and pacing.
  4. Search, holding no transaction.
  5. Validate the returned action against the rules.
  6. Commit in one transaction, conditioned on the revision, the game claim and the lease, which it also releases.

  A late or fenced result is rejected. On any other failure, only this request's own claims are released.
- **Terminal commit** (a win, draw or resignation): the same transaction marks the archive *pending*. The function then writes the S3 record and marks it *archived*. If that fails, the sweep retries within about 10 minutes, without waiting for a player request.

## 4. Failure modes

| Failure | Behaviour |
| --- | --- |
| Lambda crash or timeout mid-search | Nothing committed. The lease and game claim expire after budget + 20 s, longer than the 15 s timeout, and are then reclaimable. |
| Lost response, client retries | The request id is stored with the commit. A retry at the old revision with the same id returns the current snapshot instead of applying twice. |
| Two requests on one revision | One conditional commit wins; the other gets 409 `stale`, with no partial write. |
| Resignation during an engine search | Resignation commits; the engine's commit fails its revision condition and is discarded. |
| All engine slots busy | 503 `busy` with `Retry-After`. The client retries at most 12 times, then asks the player. The revision is unchanged. |
| Spectator too fast | 429 `paced` with `Retry-After`; the client waits. |
| S3 archive write fails | The game stays `pending` and indexed; the sweep retries. Source data is kept until the archive is verified. |
| Archive retried after success | A conditional put gets 412; the existing object is compared byte for byte, then marked archived. |
| Stored ruleset changed or unknown | The game refuses to load (410) instead of resuming under different rules. |
| A function reaches its reserved concurrency | API Gateway returns a bare 503 (no `Retry-After`); the request never ran. The client treats it as `busy` and retries after 2 s, bounded. Seen once in E16's spectator burst. Before 10B, the whole account shared a quota of 10, so one workload could starve the others; reservations now prevent that at the Lambda layer. API Gateway and DynamoDB remain shared. |
| CloudFront unavailable or blocked | The backend is a separate stack. API Gateway still requires the origin header, so the security check is not bypassed to get a URL. |

## 5. Security

- **Session keys:** 256-bit random keys, sent as `Authorization: Bearer` over HTTPS. The server stores only a SHA-256 digest, compared in constant time. Every read, export and mutation needs the key. There are no accounts.
- **Logs:** never contain keys, seeds or RNG state. API access logs exclude headers. Game ids are not secrets.
- **Weather secrecy:** seeds are always chosen by the server, because a client seed would reveal future weather. The full Mersenne Twister state is private to the table. The seed appears only in finished records.
- **Origin header:** direct calls to the API Gateway URL are rejected (403) without the secret header. The header's value is the backend stack's id: visible to account principals, never in the client or the repository.
- **Least privilege:** each function's role allows only the table and archive operations it uses. Gameplay and AI functions have no delete permissions. Only the sweep can delete, and only from the table.
- **Encryption and transport:** buckets are private, block public access and allow TLS only. DynamoDB uses SSE.
- **Input bounds:** bodies are limited to 8 KB, and actions, revisions and request ids are validated.

## 6. Capacity and limits

- **Lambda concurrency:**
  - **Approved quota:** 1,000 concurrent executions in ap-south-1, verified with Service Quotas and `GetAccountSettings` on 2026-12-21. E13 ran at the earlier quota of 10.
  - **Configured reservations** (milestone 10B, the `ReservedConcurrency=Enabled` stack parameter): gameplay 20, interactive AI 8, spectator AI 3, sweep 2. That is 33 in total, leaving 967 unreserved (AWS requires at least 100). There is no provisioned concurrency.
  - **Admission is unchanged:** searches are capped at 2 interactive and 1 spectator by the lease pools, so the reservations bring no extra search throughput. AI reservations above the slot counts absorb fast `busy` rejections and cold starts.
  - **Measured** (E16): under the E13 workload, peaks were gameplay 7, interactive 4 and spectator 3, with 0 throttles. A 12-request burst reached interactive 8 (0 throttles) and spectator 3 (1 throttle).
  - **Parameters:** slot counts and reservation sizes are stack parameters. `ReservedConcurrency=Disabled` omits the property, which is required on a 10-execution quota. `cloud/deploy.sh` keeps the stack's current setting.
- **Search CPU:** 1,769 MB is one vCPU (AWS documentation). Searches are single-threaded, so more memory would not help. Search quality in the cloud must be measured (CAPACITY.md, E13).
- **Timeouts:** API Gateway's integration timeout is 30 s (not adjustable); functions time out at 10–15 s.
- **Throughput ceiling:** at most about 3 engine searches at once. Concurrent players beyond that wait or retry; the client shows "busy" and retries.

## 7. Cost estimate (ap-south-1 list prices, before credits)

Unit prices: `benchmarks/results/cloud_prices-m8b-20261220T101905Z.json`. The per-request figures below are estimates from those prices and E12 sizes, not bills.

| Item | Estimate |
| --- | --- |
| One Commander engine turn (≈1.3 s × 1.73 GB arm, about 25 DynamoDB write units and 10 read units, API and CloudFront request) | ≈ $0.00005 |
| One Marshal engine turn | ≈ $0.0001 |
| One human action (1 GB × ≈0.1 s, about 15 write units) | ≈ $0.00002 |
| A 70-ply versus game (35 engine turns, Commander) | ≈ $0.0025 |
| **Worst case, admission saturated 24 h a day** (3 searches always running, plus maximum throttled request volume) | ≈ $8–12 per day |
| Idle | ≈ $0 compute. Small DynamoDB, S3 and log storage, plus point-in-time recovery on a table of a few MB. CloudFront, the HTTP API and Lambda have no idle charge. |
| A sweep every 10 minutes | 4,320 short invocations per month, a fraction of a cent |
| Reserved concurrency (10B) | $0: reservations have no charge. They lower this stack's Lambda-level ceiling from the 1,000-execution quota to 33 executions. If all 33 ran continuously, that would be about $1.9/hour, but admission and route throttles keep it far below. The worst case above is unchanged, because the slots are unchanged. |

**Proposed judging-period allocation: $10.**
- **At expected traffic:** a few hundred judge games cost well under $1.
- **At full saturation:** $10 covers about 24 hours, or roughly 100,000 engine turns.
- **Alerts:** spend is watched through AWS Budgets at 50 %, 80 % and a 100 % forecast, plus the Billing console.
- **Not a hard cap:** the limiting controls are admission slots and API throttles. To stop engine spend at once, set the slot parameters to 0 or disable the AI routes (DESIGN.md §8).

## 8. Requirement traceability (architecturally significant)

| Requirement | Mechanism |
| --- | --- |
| FR-01, NFR-27 public HTTPS | CloudFront distribution |
| FR-07, FR-08, NFR-26 durable sessions | DynamoDB state and history, codec, consistent reads; no process state |
| FR-10, NFR-12, NFR-22 isolation | Per-game items, no shared mutable process state |
| FR-13, NFR-23, NFR-24 no duplicate or partial commits; safe retries | Revision-conditioned transactions, request ids |
| FR-19, NFR-41 ruleset per game | Ruleset id plus fingerprint stored and verified |
| FR-22, NFR-31 server budgets | Difficulty stored per seat; budgets from server configuration |
| FR-24, FR-25, FR-27 concurrent AI | Game claim, lease slots, fenced commit |
| FR-26, NFR-19 overload | 503 or 429 with Retry-After; bounded client retries |
| FR-37, NFR-61 permanent archive | S3 write-once records, versioning, retain policy, sweep recovery |
| FR-49, FR-50 health and logs | `/api/health`, structured logs |
| FR-55 retention | Sweep expires sessions inactive for 7 days; finished games and archives are never expired |
| NFR-18 ordinary API under AI load | Separate functions: gameplay never shares an interpreter with search |
| NFR-29 session protection | Session keys (digest stored) |
| NFR-32 abuse | Route throttles, per-viewer creation limit, admission, pacing |
| NFR-33 least privilege | Per-function inline policies |
| NFR-35 weather secrecy | Server-only seeds, private RNG state |
| NFR-37, NFR-40 independence | `core/` and `engine/` unchanged; local server and tests unchanged |
| NFR-50 to NFR-54 cost | Pay-per-use services, no idle compute, budgets, retained data, separable stacks |


## 9. Online duels (milestone 9A)

A fourth mode for two people on separate devices, built on the same components. Two routes were added on the Gameplay function:
- `POST /join` redeems a single-use, 24-hour invitation atomically;
- `GET /status` is a cheap poll that reads only the state item.

Each seat has its own key (stored as a digest), and the acting colour comes only from the key. Browsers poll every 2.5–20 s, backing off on errors, with no WebSockets. Engines, admission pools and the archive are unchanged. Details, cost estimate and rollback: DESIGN §9. Measured: E14.


## 10. Maps and technology tree (milestone 9B)

These are rule and interface changes only, on the same components. Maps are stored inside the existing session document. The guest's invitation preview reuses the join route, and old games keep their ruleset through the codec's ruleset registry (DESIGN §10).

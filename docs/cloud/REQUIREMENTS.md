# Frost & Foundry — Cloud Requirements

Status: **architecture selected and deployed (milestone 8B/8C, 2026-12-20)**. The milestone 8A analysis below is kept as written; the approved decisions and the deployed status of key requirements are in the section immediately below. Architecture: [ARCHITECTURE.md](ARCHITECTURE.md); design: [DESIGN.md](DESIGN.md); measurements: [CAPACITY.md](CAPACITY.md), `EXPERIMENTS.md` E12 and E13.

Implementation status refers to revision `a343eee` plus the uncommitted milestone 8A benchmark scripts, run locally on one machine. Nothing is deployed.

## 0. Approved decisions (milestone 8B/8C, 2026-12-20)

**Region and account:**
- **Region:** ap-south-1 (Mumbai) only. Other regions are inaccessible; do not switch.
- **Plan:** AWS Free account plan with $100 credits. Do not upgrade.
- **Lambda concurrency:** quota 10 when these decisions were made. Raised to 1,000 and verified on 2026-12-21; milestone 10B added per-function reservations (gameplay 20, interactive AI 8, spectator AI 3, sweep 2). Search slots are unchanged.

**Architecture (Plan B):**
- CloudFront HTTPS in front of a private S3 site bucket.
- HTTP API routed directly to three workload functions: gameplay, interactive AI, spectator AI.
- DynamoDB holds authoritative state and history; a private S3 bucket holds the archive.
- CloudWatch for logs; least-privilege IAM.

**Durability and retention:**
- Sessions survive restarts and redeployments.
- Completed (including resigned) games are archived permanently.
- Abandoned sessions expire after 7 days of inactivity; abandoned games are not archived.
- Existing games keep their original ruleset.

**Access:** anonymous play without accounts, with a separate secret session key per game.

**Capacity:**
- Separate pools: interactive AI comes before spectators, and human-only operations never wait for search.
- All four difficulties and `winter-economy-1` are kept.
- Overload is rejected gracefully instead of weakening search.
- Initial limits: 2 interactive searches, 1 spectator search, and a 5 s minimum server pause between spectated moves.
- No reserved or provisioned concurrency at quota 10. At quota 1,000 (10B): reserved concurrency per function, still no provisioned concurrency.

**Spend:** a proposed $10 judging-period allocation was approved, with AWS Budget email alerts at 50 % and 80 % actual and 100 % forecast. These are alerts, not a hard cap.

### Status of the milestone 8A gaps after deployment (verified in E13 unless noted)

| Requirement | 8A status | Now |
| --- | --- | --- |
| FR-01, NFR-27 public HTTPS | Gap | **Met:** CloudFront URL |
| FR-08, NFR-26 durable across restarts and redeployments | Gap | **Met:** DynamoDB; a game survived three redeploys |
| FR-13, NFR-23, NFR-24 duplicate, stale and safe retry | Partial | **Met:** request ids and conditional commits, verified live |
| FR-24, FR-25, FR-27 concurrent AI | Partial | **Met:** leases with fencing; dead and live leases verified live |
| FR-26, NFR-19 overload | Partial | **Met:** 503 or 429 with `Retry-After`; bounded client retries |
| FR-37, NFR-61 permanent archive | Gap | **Met:** S3 write-once and versioned; sweep recovery verified live |
| FR-49 health | Gap | **Met:** `/api/health` |
| FR-55 7-day expiry | Partial | **Implemented:** unit-tested only; no session has reached 7 days yet |
| NFR-14 quality under load | Gap | **Open:** no paired measurement; each search has its own vCPU by design |
| NFR-17 4 simultaneous searches | Target | **Not met:** 3, by decision. The quota is now 1,000 and the AI reservations (8 + 3) would fit 4 interactive slots, but raising the slots is a separate owner decision (not done in 10B) |
| NFR-18 API unaffected by AI load | Gap | **Met:** human p95 151 ms during saturation |
| NFR-29, NFR-49 session protection; no keys in logs | Partial | **Met:** separate secret key stored as a digest; logs carry no keys |
| NFR-32 abuse limits | Gap | **Met:** creation limit (fired live at 30 per hour), route throttles, admission, pacing |
| NFR-50, NFR-53 budget and spend visibility | Open | **Met:** $10 allocation with AWS Budget alerts |

## 1. Product context

**Cloud problem:** deliver a publicly accessible, responsive strategy game whose opponent, Boreas, performs CPU-bound adversarial search. Game sessions are independent, and operating cost must stay bounded.

**Business objectives:**
- enjoyable, distinctive winter gameplay
- zero-install public access
- an interactive demonstration of Boreas
- accessible experimental evidence (Engine Laboratory)
- meaningful AWS integration
- reliable submission before the deadline
- predictable costs
- extensibility beyond the competition

**Audiences:**
- judges: short sessions and research exploration
- chess enthusiasts
- strategy gamers
- casual players
- AI researchers and developers
- the maintainer

### Owner decisions (confirmed, not to be downgraded)

1. Confirmed game actions and sessions **must survive server restarts and redeployments**.
2. Completed game records **must be retained permanently**.
   - Completed archives never expire automatically.
   - Cost growth is documented in CAPACITY.md §6, and deletion is an explicit administrative act (policy in §6.3 below).
3. Gameplay is **anonymous**, with no accounts. Anonymous does not mean unrestricted mutation: the design must allow opaque session authorization later.
4. **Concurrent AI spectator sessions must be supported**, with strict computational limits.
5. **Scalability is preferred over deployment simplicity**, without speculative complexity. Keep a path to horizontal growth and to independent AI capacity.

### Scope

- **In scope:**
  - human versus Boreas
  - local two-player
  - AI-versus-AI spectating
  - four difficulties
  - FFN and JSON exports
  - the Engine Laboratory
- **Out of scope:**
  - accounts
  - online multiplayer
  - matchmaking and rankings
  - distributed search within a single decision
  - multi-region disaster recovery
  - large-scale tournaments

### Constraints

| Constraint | Consequence |
| --- | --- |
| Submission deadline: midnight IST, 2026-12-20 (`README.md`, "Hackathon context", verified 2026-12-19) | P0 work only before the deadline; P1/P2 recorded, not built. |
| Competition rules as verified in `README.md`: public repository, demo video under 3 minutes that shows AWS, writeup listing AI tools; "judges score only what is submitted; there is no live demo". | The deployment must be demonstrable on video. Whether judges use the live URL is not stated, so FR-01/NFR-21 are owner decisions, not competition rules. No other official requirements are claimed. |
| Solo developer | Prefer few moving parts per requirement; automate deployment and rollback. |
| Existing Python (FastAPI) + React implementation | Keep `core/` and `engine/` unchanged; adapt the API layer. |
| CPU-bound search in CPython | One search uses about one core for its whole budget (E12); threads do not add search capacity (GIL). |
| Anonymous access | Bearer capability per game; abuse limits are needed without identity. |
| Historical evidence must be preserved | `benchmarks/results/` files and the lab allowlist are immutable inputs. |
| Limited testing time | Laptop measurements only; no cloud calibration yet. |
| Unknown budget, account quotas, region | Open inputs (§7). |

## 2. Status vocabulary

| Status | Meaning |
| --- | --- |
| **Met (local)** | Implemented and verified locally, by tests or measurement. Not yet verified in a deployment. |
| **Partial** | Some of the acceptance criterion holds; the gap is stated. |
| **Gap** | Not implemented. |
| **Deploy** | Only meaningful once deployed; nothing exists yet. |
| **Untested** | Probably holds but not verified. |

**Kind** (NFRs): an **Invariant** must always hold, at any scale, and is never traded against cost. A **Target** is a provisional number to be confirmed by capacity testing and owner approval.

## 3. Functional requirements

| ID | Requirement | Pri | Status | Acceptance criterion | Gap / notes |
| --- | --- | --- | --- | --- | --- |
| FR-01 | Public web URL | P0 | Deploy | The game loads from a public URL in a signed-out browser. | Local only (`uvicorn`, port 8000). |
| FR-02 | No installation or account required | P0 | Met (local) | A new visitor can start a game in the browser with no sign-in or install. | — |
| FR-03 | Create human-versus-AI games | P0 | Met (local) | `POST /api/games` with mode `versus` returns a playable game. | — |
| FR-04 | Select colour and difficulty | P0 | Met (local) | Both colours and all four difficulties can be chosen in the new-game dialog. | — |
| FR-05 | Local two-player games | P0 | Met (local) | Mode `local` lets both sides move from one device. | — |
| FR-06 | AI-versus-AI spectator games | P0 | Met (local) | Mode `spectate` with play, pause, step and delay controls. | Needs strict compute limits (decision 4, FR-25, NFR-32). |
| FR-07 | Resume after browser refresh | P0 | Met (local) | Reloading restores the same game and revision. | The game id is kept in `localStorage`; works while the server process lives. |
| FR-08 | Resume after server restart or redeployment | P0 | **Gap** | After a restart or redeploy, every unfinished game resumes at its last confirmed revision. | Games live in process memory (`GameRegistry`). A restart loses all games, and a resume gets 404. |
| FR-09 | Resign or abandon and start another game | P0 | Met (local) | Resign ends the game; "New game" starts another at any time. | — |
| FR-10 | Multiple independent simultaneous sessions | P0 | Met (local) | N games progress independently with no cross-talk. | Bounded by `MAX_GAMES = 200` with oldest-first eviction (see NFR-32). |
| FR-11 | Authoritative state per session | P0 | Met (local) | The server state is the only source of truth; the client never computes rules. | Single process only; multi-instance needs a shared authority (FR-24, NFR-20). |
| FR-12 | Validate external actions against rules | P0 | Met (local) | Every action is checked by `legal_actions`/`apply_action` before any change. | — |
| FR-13 | Reject illegal, duplicate, stale and out-of-turn actions without side effects | P0 | Met (local) | 422 or 409 responses leave state, revision, history and RNG unchanged (API tests). | Duplicates are rejected as stale revisions; there are no idempotency keys (NFR-24). |
| FR-14 | Military, economic, industrial and research actions | P0 | Met (local) | Move, build, manufacture and research are all playable. | — |
| FR-15 | Sample weather according to configured probabilities | P0 | Met (local) | Per-game seeded RNG draws only at round boundaries, from `weather_outcomes`. | RNG state must persist with the session (FR-08). Restoring it from seed plus draw count is verified in E12. |
| FR-16 | Resource accounting, production and king exposure | P0 | Met (local) | The core implements these; reconciliation in E11 showed 0 failures. | — |
| FR-17 | Determine and communicate terminal outcomes | P0 | Met (local) | Checkmate, stalemate, frozen king, round limit and resignation each show a result. | — |
| FR-18 | Chronological confirmed event history | P0 | Met (local) | Each committed ply is appended with its events. | History is in memory only (FR-08, FR-37). |
| FR-19 | Associate each game with its ruleset and balancing configuration | P0 | Met (local) | Each game holds its `GameConfig`; records carry the ruleset and a fingerprint. | Persisted sessions must store the ruleset id and fingerprint (CAPACITY §5). |
| FR-20 | Generate legal Boreas actions | P0 | Met (local) | Search returns a legal action, with a legal fallback (tests). | — |
| FR-21 | Recruit, Commander, General, Marshal | P0 | Met (local) | All four are offered, with 0.5, 1, 2 and 3 s budgets. | — |
| FR-22 | Enforce server-defined search budgets | P0 | Met (local) | Budgets are server-side; clients send only a preset id. Isolated overrun is at most 2.5 ms (E12). | — |
| FR-23 | Expose actual search statistics | P0 | Met (local) | Depth, nodes, time and fallback appear in the readout and records. | — |
| FR-24 | Prevent overlapping searches from committing to the same revision | P0 | Met (local), single process | A per-game lock plus revision guard; a second request gets 409 `busy`/`stale`. | The lock is per process. Multiple instances need a conditional commit on the revision (NFR-20, NFR-23). |
| FR-25 | Manage simultaneous independent AI requests | P0 | Partial | Concurrent requests are admitted up to a limit, queued boundedly, and each keeps search quality (NFR-14). | Admission works (4 slots, 10 s queue). All searches share one core (GIL), so quality falls: at 4 searches, depth is down 1.6 and nodes are 27% of isolated (E12). |
| FR-26 | Communicate temporary capacity unavailability | P0 | Met (local) | A busy server returns 409 `busy`; the client shows a message and retries. | — |
| FR-27 | Preserve consistency on AI failure or timeout; safe retry | P0 | Partial | A failed or timed-out AI turn commits nothing; the retry is safe. | Commit happens only after search, and the lock is released in `finally`. Failure injection is untested. Lost responses are recovered by refresh, not idempotency (NFR-24). |
| FR-28 | Support persistence, hybrid and stochastic planning models | P1 | Met (local), engine only | All three models are selectable in the engine. | The difficulties use `persist` (E9); the other models are benchmark-only by design. |
| FR-29 | Independent automated tournaments | P2 | Partial (local CLI) | Tournaments run as a separate workload with their own capacity. | Exists as `benchmarks/` CLIs, not a service. |
| FR-30 | Inspect chronological history | P0 | Met (local) | The game record panel lists every ply with its events. | — |
| FR-31 | Copy and download FFN records | P0 | Met (local) | Copy and download as text. | — |
| FR-32 | Download JSON records | P0 | Met (local) | Download JSON (record version 3). | — |
| FR-33 | Records include realized weather, actions, resources, ruleset and outcome | P0 | Met (local) | All present in the version 3 JSON. | — |
| FR-34 | Access Engine Laboratory | P0 | Met (local) | The lab tab loads. | It costs 0.58 s of CPU per request because it is recomputed from files each time (NFR-09). |
| FR-35 | Inspect historical results and limitations | P0 | Met (local) | The lab shows results with eras, limitations and source files. | — |
| FR-36 | Download permitted raw experimental evidence | P0 | Met (local) | Allowlisted files only (test). | 49 files, 13.2 MB in total, largest 0.93 MB. |
| FR-37 | Permanently archive completed game records beyond session lifetime | P0 | **Gap** | Every completed game's record is durably stored and retrievable indefinitely. | No archive exists. Eviction at 200 games deletes completed games too. |
| FR-38 | Replay recorded games | P2 | Gap | A record can be replayed in the UI. | The JSON record holds enough for replay. Replay from the action log is verified (E12). |
| FR-39 | Interactive winter-industrial board | P0 | Met (local) | — | — |
| FR-40 | Legal actions and resource costs | P0 | Met (local) | Legal targets, move coal costs and unaffordable targets are shown from server data. | — |
| FR-41 | Weather changes and forecasts | P0 | Met (local) | — | — |
| FR-42 | Inventories, production and exposure | P0 | Met (local) | — | — |
| FR-43 | Contextual instructions | P0 | Met (local) | Guide, rules panel and tooltips. | — |
| FR-44 | Visual/audio feedback for confirmed events | P0 | Met (local) | Effects fire only after the server confirms. | — |
| FR-45 | Spectator playback controls | P0 | Met (local) | Play, pause, step and a 0–3 s delay. | The delay is client-side, so it is not a server-enforced limit (FR-06, NFR-32). |
| FR-46 | Recover from temporary network/server errors | P0 | Partial | Transient errors show a message; the client refreshes and retries `busy`. | After a server restart the game is lost (FR-08). |
| FR-47 | Deploy new versions | P0 | Deploy | One documented command or pipeline deploys a version. | No Dockerfile, pipeline or cloud target exists. |
| FR-48 | Roll back to working version | P0 | Deploy | A previous version can be restored (NFR-25). | Git history only. |
| FR-49 | Expose health status | P0 | **Gap** | A health endpoint reports liveness and readiness. | No dedicated endpoint; `GET /api/presets` is cheap (1.6 ms) but not a health check. |
| FR-50 | Collect application logs | P0 | Partial | Logs are collected centrally and retained. | Uvicorn access logs go to stdout only. Paths contain game ids (NFR-49). |
| FR-51 | Collect API and search performance metrics | P1 | Gap | Request latency and search depth, nodes and time are aggregated. | Per-decision statistics exist in records, but nothing is aggregated. |
| FR-52 | Inspect infrastructure utilization | P1 | Deploy | — | — |
| FR-53 | Update balancing parameters | P0 | Met (local) | Balancing changes are made in `GameConfig` and shipped by a normal deploy. | Needs FR-47. Existing games keep their own ruleset (FR-19). |
| FR-54 | Notify maintainer of failures or saturation | P1 | Deploy | — | — |
| FR-55 | Expire abandoned active sessions under a documented retention policy, without deleting completed archives | P1 | Partial, conflicts | Abandoned sessions expire after N days of inactivity; completed archives never expire. | The current eviction is oldest-first at 200 games, with no inactivity rule, and it deletes completed games. Proposed policy in §6.3. |

## 4. Non-functional requirements

| ID | Requirement / preliminary target | Kind | Status | Acceptance criterion | Evidence / gap |
| --- | --- | --- | --- | --- | --- |
| NFR-01 | Initial load within 3 s on reasonable broadband | Target | Untested | Test conditions to fix: cold cache, 25 Mbit/s down, 50 ms RTT, mid-range laptop; time to an interactive board. | Payload is 102 KB gzipped (332 KB raw); no external fonts or third-party assets. Not measured over a network. |
| NFR-02 | Ordinary API server latency p95 <200 ms | Target | Partial | p95 of non-search endpoints at the server under expected load. | Idle loopback p95: snapshot 5.6 ms, presets 2.4 ms. Under 4 concurrent searches the snapshot p95 rose to 347 ms (median 222 ms), which fails (E12). |
| NFR-03 | Human action server latency p95 <200 ms | Target | Partial | p95 of `POST /actions` under expected load. | Idle p95 14.8 ms. Not measured under load; same GIL contention expected as NFR-02. |
| NFR-04 | Recruit response normally within 1 s | Target | Met (local), isolated | p95 end-to-end AI response under expected load. | Isolated wall time is 0.50 s. Under load, queue wait adds up to one search duration (NFR-19). |
| NFR-05 | Commander response normally within 1.5 s | Target | Partial | As NFR-04. | Isolated 1.00 s. With 4 concurrent: median 1.09 s, max 1.37 s. Queued behind 4 slots: 2.08 s, which fails. |
| NFR-06 | General response normally within 2.5 s | Target | Met (local), isolated | As NFR-04. | Isolated 2.00 s. Queueing would exceed the target. |
| NFR-07 | Marshal response normally within 3.5 s | Target | Met (local), isolated | As NFR-04. | Isolated 3.00 s. Queueing would exceed the target. |
| NFR-08 | Record retrieval p95 <500 ms | Target | Met (local) | p95 of record endpoints at 200 plies. | Loopback p95 2.5 ms at 23 plies; in-process build 2.3 ms at 200 plies. |
| NFR-09 | Lab retrieval p95 <1 s | Target | Met (local), idle | p95 under expected load. | Idle p95 607 ms, but 0.58 s of CPU per request (recomputed from files). Under search load it would likely exceed 1 s. The inputs are immutable, so the result is cacheable. |
| NFR-10 | Bounded search execution | Invariant | Met (local) | No search exceeds its budget by more than a fixed margin. | Isolated overrun at most 2.5 ms (E12). |
| NFR-11 | Legal fallback for successful AI decisions | Invariant | Met (local) | Every returned action is legal, even with no completed iteration. | Tests. No fallbacks occurred in E12. |
| NFR-12 | Isolated mutable state across games/searches | Invariant | Met (local) | Searches never mutate shared or session state. | States are immutable (tests). |
| NFR-13 | Increasing computational budgets by difficulty | Invariant | Met (local) | Budget and depth increase from Recruit to Marshal. | Isolated depth 3.1, 3.9, 4.4, 4.9 (E12). |
| NFR-14 | Avoid severe search-quality degradation under expected load | Target | **Gap** | Proposed: under expected load, median nodes per search at least 80% of isolated for the same position and budget, and median depth no lower than isolated. Measured on the deployed hardware. | Threads at 4 concurrent: 27% nodes, depth −1.6, which fails. A process pool at 4: 92% nodes, depth unchanged. At 8 on 8 physical cores: 66%, depth −0.4 (E12). |
| NFR-15 | Record depth, nodes, elapsed time, fallback frequency | Target | Partial | Every decision is recorded, and fallback frequency is aggregated. | Per decision in records; no aggregation (NFR-45). |
| NFR-16 | At least 20 concurrent active games as initial target | Target | Partial | 20 active games meet NFR-02 to NFR-07 and NFR-14. | Memory is trivial. Modelled search demand for judging (20 games) is 4.3 cores mean and 10 searches at p99; the current process provides one core (CAPACITY §4). |
| NFR-17 | At least 4 simultaneous searches as initial target, subject to measurement | Target | Partial | 4 searches run at once, each meeting NFR-14. | Admitted, but they share one core, which fails NFR-14. |
| NFR-18 | Heavy AI workload must not make ordinary API unresponsive | Target | **Gap** | NFR-02 holds while searches run at capacity. | Fails: snapshot median 7 ms idle, 222 ms under 4 searches (E12). |
| NFR-19 | Bounded queues or graceful overload rejection | Invariant | Partial | Every queue has a bound, and overload produces 409/503 rather than unbounded waiting. | Search queue: 10 s timeout, then 409 `busy`. Other requests are bounded implicitly by the server threadpool; game creation is unbounded (NFR-32). |
| NFR-20 | Scale horizontally without redesigning game engine; allow independent AI capacity | Target | **Gap** | Adding instances adds capacity; AI capacity scales separately from the API. | In-memory registry and per-process locks pin each game to one process. `core/` and `engine/` need no change. |
| NFR-21 | Availability throughout judging; no unsupported availability SLA | Target | Deploy | Up during the judging window (dates to confirm); no SLA claimed. | — |
| NFR-22 | Fault isolation across games | Invariant | Partial | A failure in one game's request cannot corrupt or stop others. | Per-request exceptions are isolated, but a process crash loses all games (FR-08). |
| NFR-23 | No duplicate or partial committed actions | Invariant | Met (local), single process | Each revision is committed at most once, with state, history and revision together. | In memory under the per-game lock. Durable storage needs an atomic conditional commit. |
| NFR-24 | Safe retries after failures, including lost responses | Invariant | Partial | A client can retry any request without double effects and learn the outcome. | A retry carries a stale revision, gets 409 and refreshes. There is no idempotency key, so the client learns the outcome only by re-reading the game. |
| NFR-25 | Rollback target within 10 minutes | Target | Deploy | A prior version is restored within 10 minutes, with persisted sessions compatible. | Needs versioned artifacts and a backward-compatible session format. |
| NFR-26 | Confirmed actions durable across restarts/redeployments; mandatory | Invariant | **Gap** | A committed action survives process loss. | In-memory only (owner decision 1). |
| NFR-27 | Public HTTPS | Invariant | Deploy | — | — |
| NFR-28 | No secrets in source or client assets | Invariant | Met (local) | No credentials in the repository or bundle. | None exist yet. Deployment credentials must stay out of the repository. |
| NFR-29 | Prevent unauthorized mutation of unrelated anonymous sessions | Invariant | Partial | Only the session holder can mutate a game. | The game id (UUID4, 122 random bits) is a bearer capability. It is shown in URLs and logs, and no separate secret token exists. |
| NFR-30 | Server-side input validation | Invariant | Met (local) | Schema validation plus rule validation. | Pydantic models and the core. |
| NFR-31 | No arbitrary client-controlled search budgets | Invariant | Met (local) | Clients choose only a preset id. | — |
| NFR-32 | Bound game creation and AI request abuse | Invariant | **Gap** | Per-client and global limits on game creation and AI requests; abuse cannot evict others' games. | No rate limits. Creating 200 games evicts every other game, completed ones included. Spectator pacing is client-controlled. |
| NFR-33 | Least-privilege infrastructure permissions | Invariant | Deploy | — | — |
| NFR-34 | Allowlisted experimental downloads | Invariant | Met (local) | Only `api/lab.EVIDENCE` files are served (test). | — |
| NFR-35 | No private RNG state or future weather disclosure | Invariant | Met (local) | Snapshots never contain RNG state; the seed is hidden until the game ends. | Durable storage must keep the RNG state private. |
| NFR-36 | One authoritative simulation for gameplay/search/experiments | Invariant | Met (local) | — | — |
| NFR-37 | Core and engine independent of AWS APIs | Invariant | Met (local) | `core/` and `engine/` import no cloud SDK. | — |
| NFR-38 | Reproducible documented builds/deployments | Target | Partial | Pinned dependencies and a documented build. | `requirements.txt` uses lower bounds only (`fastapi>=0.115`). The frontend has a lockfile. No container definition. |
| NFR-39 | Centralized balancing and engine configuration | Invariant | Met (local) | `GameConfig`, `engine/presets.py`, `api/controller.DIFFICULTIES`. | — |
| NFR-40 | Local execution and automated testing remain possible | Invariant | Met (local) | 291 tests pass locally. | Cloud adapters must have local substitutes. |
| NFR-41 | Ruleset and engine version in records | Invariant | Met (local) | — | — |
| NFR-42 | Persistence and computation can evolve independently of rules | Target | Partial | Storage and search execution sit behind interfaces separate from `core/`. | `api/controller.py` combines session storage (`GameRegistry`), turn logic and search execution. `GameRegistry` is the natural seam. |
| NFR-43 | Balancing updates without infrastructure redesign | Target | Met (local) | Config change plus redeploy. | — |
| NFR-44 | Request latency, status and failure telemetry | Target | Gap | — | — |
| NFR-45 | Search depth, nodes, latency, fallback telemetry | Target | Gap | — | Available per decision; not emitted as telemetry. |
| NFR-46 | CPU and memory monitoring | Target | Deploy | — | — |
| NFR-47 | Active sessions, concurrent searches, queue/rejection monitoring | Target | Gap | — | — |
| NFR-48 | Structured diagnosable failure logs | Target | Gap | — | — |
| NFR-49 | No secrets/session tokens or unnecessary sensitive data in logs | Invariant | Partial | Logs never contain session capabilities. | Access logs include `/api/games/{id}` paths. While the id is the capability, logs must redact it. |
| NFR-50 | Stay within owner-approved budget (not yet specified) | Target | Open | — | Budget unknown (§7). |
| NFR-51 | Predictable bounded compute expenditure | Invariant | Partial | A hard ceiling on concurrent searches and on instances. | Searches are capped at 4 per process; nothing caps processes yet. |
| NFR-52 | Minimize idle costs consistent with availability | Target | Deploy | — | — |
| NFR-53 | Observable infrastructure expenditure | Target | Deploy | — | — |
| NFR-54 | Easy cleanup of unused infrastructure, preserving required archives | Target | Deploy | — | Archives must live apart from disposable compute. |
| NFR-55 | Modern desktop/mobile browser support | Target | Partial | Current Chrome, Firefox and Safari on desktop and mobile. | Tested in Chromium only (Playwright). |
| NFR-56 | Responsive gameplay layout | Target | Met (local) | 390×844 to 1920×1080. | Browser tests. |
| NFR-57 | Essential mechanics understandable in approximately 2 min | Target | Untested | Human validation. | Pending. |
| NFR-58 | Clear pending/success/failure feedback | Target | Met (local) | — | — |
| NFR-59 | Reduced-motion and audio preferences respected | Invariant | Met (local) | — | — |
| NFR-60 | Weather effects do not obstruct gameplay | Target | Met (local) | — | Visual check. |
| NFR-61 | Completed archives durable with indefinite retention; versioned records remain readable | Invariant | **Gap** | Archives survive any deployment change; old record versions stay readable. | No archive. Records carry `format` and `version` (now 3), but the code only writes records; no reader exists for any version. |

**Hard invariants**, never traded for cost or speed:
- NFR-10 to NFR-13
- NFR-19, NFR-22, NFR-23, NFR-24, NFR-26
- NFR-27 to NFR-31
- NFR-33 to NFR-37
- NFR-39 to NFR-41
- NFR-49, NFR-51, NFR-59, NFR-61

All other NFRs are provisional targets.

## 5. Architecturally significant requirements

| ASR | Driven by | Why it shapes the architecture |
| --- | --- | --- |
| Public HTTPS | FR-01, FR-02, NFR-01, NFR-27 | Needs a public endpoint, TLS and static asset delivery (102 KB gzipped app). |
| Consistent authoritative state | FR-11 to FR-13, FR-24, NFR-23, NFR-24, NFR-36 | With more than one process, the per-process lock no longer protects a game. A commit must be conditional on the expected revision at the shared authority. |
| Durable sessions | FR-07, FR-08, FR-18, NFR-22, NFR-26 | State, RNG position and history must be stored outside the process, at every commit. |
| CPU-bound, bounded AI computation | FR-20 to FR-23, FR-25 to FR-27, NFR-04 to NFR-07, NFR-10, NFR-31, NFR-51 | Each search occupies a full core for its budget, and Python threads cannot add cores. Search capacity equals the number of cores in worker processes, and admission must be bounded. |
| Concurrent independent games | FR-10, NFR-16, NFR-17, NFR-20, NFR-22 | Sessions are small (about 10 KB plus 3.3 KB per ply resident), so state is not the scaling limit; search CPU is. |
| Computational quality under load | NFR-14, NFR-17, NFR-18 | Contention must reduce availability (queueing or rejection) rather than silently reduce depth. API work must not share a GIL with search. |
| Spectator limits | FR-06, FR-45, decision 4, NFR-32 | A spectated game at the default pace keeps 0.56 of a core busy indefinitely. Limits must be server-side: concurrent spectate games, minimum pacing, or difficulty caps. |
| Durable immutable records and evidence | FR-33, FR-36, FR-37, NFR-34, NFR-61 | An append-only archive with indefinite retention, separate from mutable session state. |
| Observability | FR-49 to FR-52, FR-54, NFR-44 to NFR-49 | Health, structured logs without capabilities, search and queue metrics. |
| Predictable costs | NFR-50 to NFR-54 | Hard ceilings on search concurrency and instances; idle cost proportional to availability needs. |
| Rapid versioned deployment and rollback | FR-47, FR-48, NFR-25, NFR-38 | Immutable versioned artifacts. Persisted sessions must stay readable by the previous version during rollback. |

### Tensions

- **Cost vs scale:**
  - Search CPU grows linearly with AI decisions per second (CAPACITY §4). The modelled growth scenario needs about 170 busy cores; judging needs about 4.
  - Provisioning for growth by default contradicts NFR-50 to NFR-52. Admission limits and spectator limits are the cost controls.
- **Latency vs search quality:**
  - At fixed cores, more concurrent searches either queue (latency breaks NFR-04 to NFR-07) or share cores (quality breaks NFR-14).
  - The current server silently chooses quality loss. The owner must choose which to sacrifice at saturation.
- **Durability vs write amplification:**
  - Persisting every ply durably costs 2 writes per action.
  - Storing history inside the session object makes each write grow with game length: rewriting the whole history per ply writes O(plies²) bytes, about 16 MB per 200-ply game against 0.16 MB appended (CAPACITY §5).
- **Snapshot payload vs simplicity:**
  - Every action response carries the full history, about 0.77 KB per ply uncompressed (164 KB at 200 plies).
  - Compression or history deltas reduce egress about 10× or more, at a small protocol cost.
- **Anonymous access vs abuse:** without accounts, limits must key on capability tokens and network identity, and neither is strong.

## 6. Retention and deletion (proposed, for approval)

1. **Completed archives:** a record is written once when the game ends and kept indefinitely (owner decision 2). Records are immutable; a correction is a new version, never an overwrite.
2. **Administrative deletion:** only an explicit, logged maintainer action deletes an archive, for example a legal request or the owner's decision.
   - The action names the game ids, records who acted and why, and cannot be triggered by game traffic or by eviction.
3. **Abandoned active sessions** (FR-55): expire after an inactivity period, proposed 7 days.
   - Expiry deletes the active session, not any archive.
   - Whether an abandoned game is archived is an open question (§7).

## 7. Open questions

- **Budget:** monthly budget and hard spending ceiling (NFR-50).
- **Judging window:** its dates and expected traffic. The rules say judges score the submission and there is no live demo.
- **Account constraints:** AWS account, quotas (vCPU limits), and the region closest to the expected users (judges in India).
- **Saturation policy:** queue (slower) or reject (busy) when search capacity is full. Silently shallower search is the current behaviour.
- **Spectator limits:** maximum concurrent spectate games, minimum server-side pacing, and allowed difficulties.
- **Abandoned games:** should they be archived as "abandoned", or simply expire?
- **Session authorization:** whether to add an opaque per-session secret token now, separate from the public game id, to satisfy NFR-29 and NFR-49.
- **NFR-14 threshold:** acceptance of the proposed quality threshold (at least 80% of isolated nodes, median depth unchanged).
- **NFR-01 test conditions:** confirmation of the proposed conditions.


## 8. Milestone 9A: online duels (status 2026-12-20)

| Requirement | Status |
|---|---|
| Private invitation, ≥128-bit secrets stored as digests, single use, 24 h expiry | Met (256-bit; tests and E14) |
| Atomic join: exactly one of concurrent redemptions succeeds | Met (tests; E14 8-way race) |
| Retry-safe join with a client-proposed key | Met (tests; E14) |
| Acting colour from the key only; only the side to move acts; each seat resigns for itself | Met (tests; E14) |
| No keys or digests in responses, records or archives | Met (tests; E14) |
| Joins can't be overwritten by a stale commit | Met (`seats_v` condition; test) |
| Polling doesn't count as activity; 7-day expiry unchanged | Met (test) |
| Bounded polling with jitter, backoff, hidden-tab slowdown, stops at game end | Met (implemented; observed in browser, timings in E14) |
| Retry-safe game creation | Not met: a lost create response leaves an unjoined game, which expires in 7 days |
| Real-time push (WebSockets) | Out of scope by decision |


## 9. Milestone 9B: maps and technology tree (status 2026-12-20)

| Requirement | Status |
|---|---|
| Five premade maps, The Foundry unchanged and default | Met (tests: exact equality with the original map, symmetry, ranks 3–6) |
| Custom map editor; server-side validation of every coordinate, resource, duplicate and size | Met (tests for malformed input; browser check of the editor) |
| Map fixed for the whole game and kept with the session, record, replay and archive; Boreas sees the real map | Met (codec round trip; record tag; evaluation differs by map) |
| Online invitation preview of the map before joining | Met (join route `preview: true`; test) |
| Prerequisite technology tree, one research action per purchase, server authoritative | Met (tests for prerequisites, affordability, no double purchase, king safety) |
| Existing games keep their rules and prices; no fingerprint changed in place | Met (pinned fingerprints; stored winter-economy-1 game decodes) |
| No new AWS services or routes | Met |

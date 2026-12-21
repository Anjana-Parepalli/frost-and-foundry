# Frost & Foundry — Workload and Capacity Estimation

Status: **draft for architecture selection** (milestone 8A, 2026-12-20). It is architecture-neutral: no service, database or pricing is assumed. Requirement IDs refer to [REQUIREMENTS.md](REQUIREMENTS.md). Experiment record: `EXPERIMENTS.md`, E12.

Every number is labelled:
- **Measured:** from a saved result file.
- **Derived:** arithmetic on measured values.
- **Assumed:** a planning assumption, with its justification.

Laptop measurements do not predict cloud performance directly (§9).

## 1. Measurement environment

| Item | Value |
| --- | --- |
| Revision | `a343eee`, dirty (the uncommitted milestone 8A benchmark scripts; game and engine code unchanged) |
| Hardware | Intel Core i9-9880H, 2.3 GHz, 8 physical / 16 logical cores, 16 GB, laptop on mains power |
| OS / Python | macOS 26.7.5 (x86_64), CPython 3.12.16 |
| Server | uvicorn 0.58.0 (single process, default threadpool), FastAPI 0.168.3, loopback HTTP from the same machine |
| Rules / engine | ruleset `winter-economy-1` (`DEFAULT_CONFIG`), engine `boreas-m7`, difficulty engine `persist` weather model |
| Search positions | 7 decision states from two seeded greedy(winter)-vs-random games, seeds 3 and 11, plies 0/7/24/45 (seed 11 ended before ply 45). Both colours, Clear and Snowfall, rounds 1–23. |
| Size game | Local game driven by seeded random agents, seed 7 (the first seed from 0 reaching 200 plies; it ended at the 100-round limit) |
| Benchmark wall time | About 3.5 minutes in total, inside the 8-minute cap |

**Commands and files** (all in `benchmarks/results/`, none overwritten):

| Command | File | Notes |
| --- | --- | --- |
| `python -m benchmarks.cloud_capacity --phases sizes,assets --label m8a-sizes` | `cloud_capacity-m8a-sizes-20261220T070459Z.json` | The sizes phase failed (a JSON encoding bug, then fixed); the **assets phase is valid** and is used below. |
| `python -m benchmarks.cloud_capacity --phases sizes --label m8a-sizes` | `cloud_capacity-m8a-sizes-20261220T070536Z.json` | State, record and memory sizes. |
| `python -m benchmarks.cloud_capacity --phases search,concurrency,load --label m8a-compute --budget-s 420` | `cloud_capacity-m8a-compute-20261220T070820Z.json` | Isolated search, contention, live API. |
| Inline helper (command recorded in the file) | `cloud_capacity-m8a-startup-20261220T070925Z.json` | Worker import time against the benchmark's own position setup. |
| Inline helper (code recorded in the file) | `cloud_capacity-m8a-worker-rss-20261220T071421Z.json` | Resident memory of a bare search process. |
| `python -m benchmarks.capacity_model --save` | `capacity_model-m8a-20261220T071059Z.json` | The model in §4–§7, with its inputs and assumptions. |

## 2. Workload characterization (current implementation)

- **Endpoints:**
  - `GET /api/presets`
  - `POST /api/games`
  - `GET /api/games/{id}`
  - `POST /api/games/{id}/actions`
  - `POST /api/games/{id}/ai-move`
  - `POST /api/games/{id}/resign`
  - `GET /api/games/{id}/record` and `record.txt`
  - `GET /api/lab` and `GET /api/lab/evidence/{file}`
  - static frontend files
- **Sessions:**
  - `GameRegistry` is an in-process dict, capped at 200 games with oldest-first eviction.
  - A game holds its immutable `GameState`, its initial state, a `random.Random` weather RNG, the full history list, the last AI statistics, the revision and a per-game lock.
- **Concurrency control:**
  - A per-game non-blocking lock answers a second request with 409 `busy`.
  - A revision guard answers 409 `stale`.
  - Seat checks answer 409 `not_your_turn`.
  - A global `BoundedSemaphore(4)` admits searches; a request waits at most 10 s, then gets 409 `busy`.
  - Endpoints are synchronous, so they run in the server threadpool, and searches run on request threads.
- **Client pattern** (no polling):
  - **Versus:** one `POST /actions` (the human, after thinking time), then one `POST /ai-move`. Both return the full snapshot.
  - **Local:** one `POST /actions` per ply.
  - **Spectate:** one `POST /ai-move` per ply, sent after the client-side pause (default 0.9 s) once the previous response arrives.
  - **Reload:** `GET /api/games/{id}`.
- **Users against games:** each browser holds one game. A local game is two people on one device; a spectated game is one viewer. Concurrent browsers therefore roughly equal active games. Simultaneous searches are a different quantity, given by Little's law (§4).

## 3. Measurements

### 3.1 State, history and record sizes (measured; UTF-8 bytes of compact JSON)

| Plies (rounds) | 0 (0) | 20 (10) | 60 (30) | 120 (60) | 200 (100) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Public snapshot (every action response) | 10,278 | 20,451 | 48,246 | 98,404 | 164,253 |
| … gzip level 6 | 1,892 | 3,087 | 4,957 | 7,743 | 11,246 |
| JSON record | 3,476 | 15,063 | 43,176 | 94,455 | 164,592 |
| … gzip | 1,185 | 2,469 | 4,373 | 7,266 | 11,081 |
| FFN text record | 818 | 958 | 1,561 | 2,985 | 5,062 |
| History alone | 2 | 11,253 | 38,641 | 88,862 | 157,625 |
| Scratch durable state: position, inventories, exposure, factories, orders, technology, weather | 4,340 | 4,701 | 4,888 | 4,691 | 4,494 |
| Scratch: full `GameConfig` | 1,320 | 1,320 | 1,320 | 1,320 | 1,320 |
| Scratch: weather RNG state (`getstate()`, 625 words) | 6,742 | 6,717 | 6,717 | 6,718 | 6,718 |
| Scratch: session metadata (id, seed, seats, revision, created, last AI) | 168 | 169 | 169 | 170 | 170 |
| Scratch total (state, config, RNG, metadata, history) | 12,607 | 24,195 | 51,770 | 101,796 | 170,362 |
| Action log (actions plus drawn weather only) | 2 | 1,380 | 4,219 | 8,517 | 14,305 |
| Replay from action log (s) | 0.0006 | 0.039 | 0.154 | 0.367 | 0.714 |

**Derived per-ply growth (0 → 200 plies):**
- history: 788 B per ply
- snapshot: 770 B per ply (47 B gzipped)
- record: 806 B per ply (49 B gzipped)
- action log: 72 B per ply
- engine plies add 174 B each for search statistics (measured on one real Recruit ply)

The "scratch" representation is **not a codec**: it is `to_jsonable` output used only to size what a durable session must hold. Verified properties:
- **Replay:** replaying the action log, with the recorded weather, reproduces the exact final state at every checkpoint.
- **RNG restore:** the weather RNG can be restored exactly from `seed` plus the number of draws, because `random.choices` consumes one `random()` per draw. This is verified at every checkpoint, so the 6.7 KB RNG state need not be stored.
- **Config:** the full config can be referenced by ruleset id plus fingerprint instead of 1.3 KB per session.
- **Pickling:** `GameState` cannot be pickled (`TypeError: cannot pickle 'mappingproxy' object`, from `GameConfig`). Moving state between processes or into storage needs an explicit codec or replay. Encoding a mid-game state with `to_jsonable` plus `json.dumps` took 0.47 ms (5.5 KB).

**Durable session size used in the model** (derived): 5,058 B, the largest observed state plus metadata. This assumes config by reference and RNG by draw count, and excludes history.

### 3.2 Server-side timings in-process (measured)

| Plies | 0 | 20 | 60 | 120 | 200 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Build and serialize snapshot (ms, median of 5) | 3.2 | 4.2 | 5.7 | 7.3 | 4.6 |
| Build and serialize record (ms) | 0.3 | 0.4 | 0.8 | 1.6 | 2.3 |

The snapshot time is dominated by legal-action generation, not history size. The 200-ply value is lower because the end-of-game snapshot has no legal actions.

Commit (`submit_human_action`: legality check, transition, notation and events): median 8.6 ms, p95 13.3 ms, max 15.4 ms over 200 plies.

### 3.3 API latency over loopback HTTP, idle server (measured)

| Endpoint | n | Median | p95 | Max | Server CPU per request | Response bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `GET /api/presets` | 50 | 1.6 ms | 2.4 ms | 3.3 ms | 1.0 ms | 726 |
| `POST /api/games` (local) | 50 | 6.0 ms | 6.5 ms | 10.2 ms | 5.0 ms | 10,278 |
| `GET /api/games/{id}` | 50 | 5.1 ms | 5.6 ms | 6.7 ms | 4.4 ms | 10,278 |
| `POST /api/games/{id}/actions` | 60 | 11.3 ms | 14.8 ms | 16.8 ms | 9.8 ms | 23,100 (last) |
| `GET /api/games/{id}/record` (23 plies) | 30 | 2.0 ms | 2.5 ms | 3.5 ms | 1.3 ms | 17,505 |
| `GET /api/games/{id}/record.txt` | 30 | 2.0 ms | 3.1 ms | 3.3 ms | 1.3 ms | 1,009 |
| `GET /api/lab` | 10 | 583 ms | 607 ms | 616 ms | **580 ms** | 39,348 |

- **Measurement method:** server CPU comes from `ps` CPU-time deltas over each batch, at 10 ms resolution, so the small values are approximate.
- **Lab cost:** the lab payload is recomputed from 49 files on every request, costing 0.58 s of CPU each time.
- **No compression:** responses are not compressed; the server has no gzip middleware.
- **Not network latency:** these are loopback numbers with no internet round trip.

### 3.4 Static assets and evidence (measured)

| Item | Raw | gzip |
| --- | ---: | ---: |
| `index-*.js` | 299,881 B | 93,300 B |
| `index-*.css` | 30,948 B | 7,945 B |
| `index.html` and `favicon.svg` | 785 B | 538 B |
| **Frontend total** | **331,614 B** | **101,783 B** |
| Lab JSON payload | 39,348 B | 5,739 B |
| Lab evidence files (allowlisted) | 49 files, 13.2 MB in total, largest 0.93 MB | – |
| `benchmarks/results/` | 58 files, 13.5 MB | – |

Brotli was not measured: the module isn't installed.

### 3.5 Memory (measured)

- **Server process RSS:** 44.4 MB idle after startup, and 55.3 MB after the latency tests and 150 created games. After the load and burst tests it was 55.6 MB. RSS does not resolve per-game cost: the allocator reuses freed memory, and 100 extra fresh games added under 0.1 MB of RSS.
- **Per-game Python heap** (tracemalloc): 10.1 KB for a fresh game. A played game held 68 KB at 20 plies, 182 KB at 60, 381 KB at 120 and 652 KB at 200, about 3.3 KB per ply (history dicts and states).
- **Bare search worker process** (`ru_maxrss`, 3 runs): 12.5–12.9 MB after importing `core` and `engine`, and 12.7–13.1 MB after a Commander search.
- **Search peak:** tracemalloc measured 45–154 KB above baseline during a Commander search. Tracing slows search, so this was measured at depth 2–3. Search memory is bounded by depth (there is no transposition table), not by nodes.

### 3.6 Isolated search, one at a time (measured; 7 positions per difficulty)

| Difficulty | Budget | Wall median (max) | Thread CPU median | CPU / wall | Depth mean [range] | Nodes median | Nodes/s median [range] | Max overrun | Fallbacks |
| --- | ---: | --- | ---: | ---: | --- | ---: | --- | ---: | ---: |
| Recruit | 0.5 s | 0.500 (0.502) | 0.498 s | 0.994 | 3.14 [3–4] | 302 | 604 [475–690] | 1.5 ms | 0 |
| Commander | 1.0 s | 1.000 (1.001) | 0.996 s | 0.996 | 3.86 [3–4] | 559 | 559 [439–687] | 0.8 ms | 0 |
| General | 2.0 s | 2.001 (2.001) | 1.991 s | 0.992 | 4.43 [4–5] | 1,153 | 576 [489–721] | 1.2 ms | 0 |
| Marshal | 3.0 s | 3.000 (3.002) | 2.987 s | 0.994 | 4.86 [4–5] | 1,791 | 597 [486–712] | 2.5 ms | 0 |

Every search runs until its time budget expires. **CPU per AI decision equals its wall budget**, at 99% utilization of one core. CPU time is per thread (`time.thread_time`), not process-wide.

### 3.7 Concurrency and contention (measured)

Same 7 positions; N searches started together on different positions. The "vs isolated" columns compare each search with the same position and budget run alone (§3.6).

| Model | Budget | N | Searches | Per-search thread CPU | Nodes vs isolated (median, min) | Depth change (mean, worst) | Aggregate nodes/s | CPU cores used | Fallbacks |
| --- | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: |
| threads | 1 s | 1 | 2 | 0.996 s | 0.97, 0.96 | 0.00, 0 | 646 | 1.00 | 0 |
| threads | 1 s | 2 | 4 | 0.503 s | 0.51, 0.49 | −0.75, −1 | 588 | 1.00 | 0 |
| threads | 1 s | 4 | 8 | 0.261 s | **0.27, 0.25** | **−1.62, −2** | 624 | 1.00 | 0 |
| threads | 1 s | 8 | 16 | 0.137 s | 0.13, 0.08 | −1.81, −2 | 602 | 1.02 | 0 |
| threads | 3 s | 4 | 4 | 0.762 s | 0.22, 0.22 | −1.50, −2 | 552 | 0.99 | 0 |
| processes | 1 s | 1 | 2 | 0.976 s | 0.96, 0.94 | 0.00, 0 | 637 | 0.98 | 0 |
| processes | 1 s | 2 | 4 | 0.994 s | 0.98, 0.96 | 0.00, 0 | 1,116 | 1.95 | 0 |
| processes | 1 s | 4 | 8 | 0.994 s | **0.92, 0.90** | **0.00, 0** | 2,150 | 3.88 | 0 |
| processes | 1 s | 8 | 16 | 0.989 s | 0.66, 0.62 | −0.44, −1 | 2,911 | 7.32 | 0 |
| processes | 3 s | 4 | 4 | 2.981 s | 0.91, 0.90 | −0.25, −1 | 2,195 | 3.86 | 0 |

- **Threads, the current server's model:** aggregate throughput is fixed at about one core, because of the CPython GIL. N concurrent searches each get 1/N of a core for the same wall time, and lose 1–2 levels of depth.
- **Bounded process pool** (scratch, `spawn` start method):
  - Throughput scales close to linearly up to 4 workers.
  - At 8 workers on 8 physical cores, each search keeps only 66% of its nodes, from shared hyperthreads, the OS and thermal limits.
  - Inter-process overhead, from submit to result less the worker's own time: median 0.5–1.5 ms at the 1 s budget, 47 ms for 4 workers at 3 s, and a maximum of 159 ms (N=8).
- **Worker startup:** the pool's 6.7–9.3 s startup was almost entirely the benchmark's own position setup (6.3 s). The engine imports take 0.08 s, and interpreter start plus imports total about 0.23 s (6.56 s process total minus 6.33 s of position setup), so a real worker would cold-start in well under a second (derived from the startup file).

**Live API under load** (loopback):
- **Setup:** 4 spectate games (Commander), each requesting its next AI move as soon as the last returned, for 8.7 s. A probe read `GET /api/games/{id}` for a local game every 100 ms throughout.
- **Server CPU:** 1.00 core.
- **Probe latency:**

  | Probe | n | Median | p95 | Max |
  | --- | ---: | ---: | ---: | ---: |
  | Idle (3 s before) | 28 | 6.8 ms | 7.6 ms | 7.8 ms |
  | Under load | 24 | **221.5 ms** | **347.1 ms** | 380.1 ms |

- **AI decisions:** 30, with 0 errors and 0 fallbacks.
  - Response time: median 1.091 s, max 1.371 s.
  - Engine time: median 1.002 s.
  - Overhead (response minus engine time): median 86 ms, max 338 ms.
  - Depth fell to 2.5 on average (from 3.86 isolated), with nodes at a median of 180.
- **Admission burst:** 8 simultaneous AI requests against 4 slots.
  - All 8 succeeded.
  - Four returned in 1.06–1.40 s; four waited for a slot and returned at 2.08 s.
  - All reached depth 2. Queue wait was about one search duration.

## 4. Capacity model

### 4.1 Equations

Per scenario with N active games and mode mix (v, l, s):

- **Search wall and CPU per decision:**
  - S̄ = Σ_d m_d · B_d, where m_d is the share of AI decisions at difficulty d (assumed), and B_d is the measured wall time of that difficulty.
  - C̄ = Σ_d m_d · CPU_d. Measured: S̄ = 1.300 s, C̄ = 1.295 core-s.
- **Versus cycle:**
  - c_v = T_h + S̄ + o, where T_h is the human thinking time and o the per-request network and client overhead.
  - Human actions/s = AI decisions/s = N·v / c_v.
- **Local:** human actions/s = N·l / T_h.
- **Spectate cycle:**
  - c_s = P + S̄ + o, where P is the client pause.
  - AI decisions/s = N·s / c_s.
- **CPU demand** (cores = core-seconds per second):
  - D = λ_AI·C̄ + λ_AI·c_commit + λ_human·c_action + λ_start·(c_create + c_presets + c_snapshot) + λ_lab·c_lab + λ_export·c_record.
  - Each c_x is a measured server CPU per request (§3.3).
  - c_commit for AI moves is assumed equal to c_action.
- **Cores at target utilization:** ⌈D / U⌉, with U = 0.6 (assumed headroom for bursts and ordinary requests).
- **Searches in flight** (Little's law): L = λ_AI · S̄.
  - Peak: the 99th percentile of Poisson(L), treating sessions as independent arrivals.
  - Burst: p99 × burst factor, for correlated arrivals such as judges starting together.
- **Stability:** with c cores dedicated to search, queues are stable only if ρ = λ_AI·C̄ / c < 1. Every search gets a core immediately with high probability only if c ≥ the p99 in-flight count.
- **Daily volume:**
  - Average concurrency = N × duty factor (assumed).
  - Starts per day = avg concurrency × 86,400 / mean game duration.
  - Completed per day = starts × completion rate.
- **Storage:**
  - Each committed ply makes one conditional state write (about 5.1 KB) and one history append (about 0.79 KB): writes/s = 2·(λ_human + λ_AI).
  - Each completed game makes one archive write.
- **Egress:** action responses/s × snapshot bytes at half the game length, plus initial loads, lab and exports.

### 4.2 Assumptions (hypothetical planning inputs)

| Assumption | Value | Justification |
| --- | --- | --- |
| Difficulty mix per AI decision | Recruit 20%, Commander 50%, General 20%, Marshal 10% | Commander is the default; extremes are less chosen. No usage data. |
| Human thinking time T_h | 15 s (sensitivity 5–60 s) | A blitz-like move rate plus economic decisions; no human playtests exist. |
| Spectator pause P | 0.9 s | The client default. Viewers watch continuously while active (worst case). |
| Overhead o | 0.1 s | Placeholder for network round trip and client handling; unknown until deployed. |
| Completed game length | 70 plies | Agent games under the current rules averaged 61 (Boreas v greedy, E11 held-out) and 82 (greedy self-play, 60-round cap). Human length unknown. |
| Completion rate | 50% | Many casual sessions are abandoned; no data. |
| Abandoned game length | 20 plies | Assumption. |
| Exports | 20% of completed games, once | Assumption. |
| Session start requests | 3 (presets, create, one reload) | From the client code. |
| Lab visits | 50% of sessions (judging), 5–10% otherwise | Judges are told about the lab. |
| Duty factor | 0.1 (judging, spectator peak), 0.25 otherwise | Peak concurrency is not sustained all day. |
| Burst factor | 2.0 (judging), 1.5 otherwise | Judges and showcases arrive together. |
| Abandoned-session retention | 7 days | Proposed FR-55 policy, for approval. |
| Log volume | 300 B per request, 500 B per search | Estimate for one structured line each. |

**Scenarios** (counts are assumptions, not forecasts):

| Scenario | Active games | Versus / local / spectate |
| --- | ---: | --- |
| Judging / demo | 20 | 60 / 10 / 30% |
| Small launch | 100 | 70 / 10 / 20% |
| Growth | 1,000 | 70 / 10 / 20% |
| Spectator-heavy peak | 200 | 35 / 5 / 60% |

### 4.3 Results (derived; `capacity_model-m8a-20261220T071059Z.json`)

| Quantity | Judging (20) | Small launch (100) | Growth (1,000) | Spectator peak (200) |
| --- | ---: | ---: | ---: | ---: |
| AI decisions/s, total | 3.34 | 12.96 | 129.6 | 56.4 |
| … from versus / from spectate | 0.73 / 2.61 | 4.27 / 8.69 | 42.7 / 86.9 | 4.27 / 52.2 |
| … Recruit / Commander / General / Marshal | 0.67 / 1.67 / 0.67 / 0.33 | 2.6 / 6.5 / 2.6 / 1.3 | 26 / 65 / 26 / 13 | 11.3 / 28.2 / 11.3 / 5.6 |
| Human actions/s | 0.87 | 4.93 | 49.4 | 4.93 |
| Ordinary (non-search) requests/s | 1.01 | 5.53 | 55.2 | 6.76 |
| CPU demand, cores (search share) | 4.4 (99%) | 17.0 (99%) | 169.6 (99%) | 73.7 (99%) |
| Cores at 60% utilization | 8 | 29 | 283 | 123 |
| Searches in flight: mean / p99 / burst | 4.3 / 10 / 20 | 16.9 / 27 / 41 | 169 / 199 / 299 | 73 / 94 / 141 |
| Worker memory at p99 (13 MB per search process) | 0.13 GB | 0.35 GB | 2.6 GB | 1.2 GB |
| Resident sessions (at half game length) | 2.5 MB | 12 MB | 124 MB | 25 MB |
| Storage writes/s (peak) | 8.4 | 35.8 | 358 | 123 |
| Storage write volume (peak) | 25 KB/s | 105 KB/s | 1.05 MB/s | 359 KB/s |
| Active session state (at half length) | 0.65 MB | 3.3 MB | 33 MB | 6.5 MB |
| Abandoned sessions retained (7 days) | 25 MB | 292 MB | 2.9 GB | 360 MB |
| Completed games/day | 174 | 2,004 | 20,037 | 2,468 |
| Archive growth/day (raw JSON) | 10.4 MB | 120 MB | 1.2 GB | 148 MB |
| Archive after 1 month (raw) | 0.31 GB | 3.6 GB | 36 GB | 4.4 GB |
| Archive after 12 months, raw / gzip | 3.8 / 0.30 GB | 44 / 3.4 GB | 438 / 34 GB | 54 / 4.2 GB |
| Action-response egress, uncompressed / gzip | 157 / 15 KB/s | 666 / 63 KB/s | 6.7 / 0.63 MB/s | 2.3 / 0.22 MB/s |
| Initial-load egress (gzip) | 4.1 KB/s | 19 KB/s | 189 KB/s | 58 KB/s |
| Structured log volume/day | 26 MB | 260 MB | 2.6 GB | 408 MB |

**Example: judging.**
- 12 versus games: c_v = 15 + 1.3 + 0.1 = 16.4 s, so 12 / 16.4 = 0.73 AI decisions/s.
- 6 spectate games: c_s = 0.9 + 1.3 + 0.1 = 2.3 s, so 6 / 2.3 = 2.61 decisions/s.
- Search demand: 3.34 × 1.295 = 4.32 cores. Little's law gives L = 3.34 × 1.30 = 4.3 searches in flight; Poisson p99 = 10.

### 4.4 Sensitivity (small launch, 100 games, local fixed at 10%)

CPU cores demanded (mean) / p99 searches in flight:

| Thinking time \ spectate share | 10% | 20% | 40% | 60% |
| --- | ---: | ---: | ---: | ---: |
| 5 s | 22.1 / 33 | 25.8 / 38 | 33.0 / 47 | 40.2 / 55 |
| 15 s | 12.1 / 21 | 17.0 / 27 | 26.7 / 39 | 36.5 / 51 |
| 30 s | 9.0 / 17 | 14.3 / 24 | 24.8 / 37 | 35.3 / 50 |
| 60 s | 7.4 / 14 | 12.8 / 22 | 23.8 / 36 | 34.7 / 49 |

**Spectating dominates.**
- **Per-game cost:** one spectated game at the default pace demands 1.295 / 2.3 = **0.56 cores**, about 7 times a versus game at 15 s thinking (1.295 / 16.4 = 0.079).
- **Above 40% spectators:** thinking time barely matters.
- **Levers** (derived):
  - **Pacing:** a 5 s minimum server-side pause lowers a spectated game to 0.20 cores.
  - **Difficulty:** Recruit-only spectating gives 0.33 cores.
  - **Both together:** 0.09 cores.

### 4.5 Dominant bottlenecks

1. **Search CPU** is about 99% of CPU demand in every scenario. Requests, records and sessions are negligible by comparison.
2. **Single-process GIL:**
   - The current server provides one core of search for the whole process, however many searches it admits.
   - Judging alone needs 4.3 cores on average. Under that load, depth drops by 1–2 actions, and ordinary requests slow from 7 ms to over 200 ms (NFR-14, NFR-18).
3. **Spectator pacing is client-controlled**, so a few spectated games can consume most capacity (FR-06, NFR-32).
4. **The Engine Laboratory** costs 0.58 core-s per request: a few concurrent lab visitors take as much CPU as a search.
5. **Full-history snapshots:**
   - Action responses grow 770 B per ply and are uncompressed: 2.6 MB of egress per 70-ply game (derived), against 0.25 MB with gzip.
   - Bytes, not CPU, are the cost here.
6. **Eviction and abuse:** with a fixed in-memory cap, anyone can evict all games by creating 200 (NFR-32).

## 5. Storage access pattern and write amplification

- **Per committed ply:**
  - Read the session and check its revision (cached or loaded).
  - Write the new state conditionally on the expected revision (about 5.1 KB).
  - Append one history entry (about 0.79 KB, plus 0.17 KB for engine plies).
  - That is 2 writes per action, and about 5.9 KB per ply.
- **Per completed game:** one archive write of the record, 60 KB raw or 4.6 KB gzipped at 70 plies, and 165 KB or 11 KB at 200 plies. Then delete or expire the active session.
- **Reads:**
  - Every response today carries the full history, so a design that stores history separately must read it on each snapshot, or the protocol must send deltas.
  - With an in-process cache, reads are rare; with stateless request handlers, there is one state read plus one history range read per request.
- **Write amplification:**
  - **Whole-object rewrite:** if each ply rewrites state plus the whole history as one object, a 200-ply game writes Σ(5,058 + 788·k) ≈ **16.8 MB**, against 1.17 MB with append-only history (derived).
  - **Large items:** a single 200-ply game object reaches 165–170 KB. Stores with item-size limits need history split per ply or per block.
- **Alternatives:**
  - **Event sourcing:** store only the action log (72 B per ply) and rebuild state by replay. That takes 0.71 s at 200 plies (3.6 ms per ply), too slow for per-request loading without snapshots.
  - **Periodic snapshots:** replay from a recent snapshot is a middle ground.
- **Private state:** the stored session includes the seed or RNG position, so the store must never be readable by clients (NFR-35).

## 6. Network and telemetry

- **Per completed 70-ply game, all action responses** (derived): 2.63 MB uncompressed, 0.25 MB gzipped (10.6×).
  - Gzip reduces egress about 10× at these sizes, and sending history deltas instead of the full history would reduce it further.
  - Both are protocol changes, not decided here.
- **Initial load:** 102 KB gzipped per new visitor (no CDN or cache assumptions).
- **Lab:** 5.7 KB gzipped payload. Evidence downloads go up to 0.93 MB per file, on request only.
- **Telemetry:** one structured line per request and per search is about 26 MB per day for judging and 260 MB per day for small launch (§4.3). Event rate equals request rate plus AI decision rate.

## 7. Latency decomposition (AI move, Commander)

| Component | Today (single process, loopback) | Status |
| --- | --- | --- |
| Network round trip | – | **Unknown** until deployed (user region and service). |
| Admission queue wait | 0 when a slot is free; about 1 search duration (1.0–1.07 s) when all 4 slots are busy | Measured (burst test). |
| Session load | ≈0 (in memory) | **Unknown** for a durable store. |
| Search | 1.000 s (budget); overrun ≤ 2.5 ms isolated | Measured. |
| GIL and thread contention | Median 86 ms, max 338 ms extra with 4 concurrent searches | Measured. |
| Commit (validation, transition, notation, events) | Median 8.6 ms, p95 13.3 ms | Measured in-process. |
| Durable write | – | **Unknown** (2 conditional writes per ply). |
| Snapshot build and serialization | 3–7 ms | Measured in-process. |
| Response transfer | 10–164 KB uncompressed | Size measured; time depends on bandwidth. |

Human actions follow the same path without search: 11 ms median server time on idle loopback.

## 8. Quality target and overload behaviour (proposed)

- **NFR-14 target:**
  - Under expected load, the median nodes per search are at least 80% of the isolated value for the same position and budget, and median completed depth is no lower than isolated.
  - Measure on the deployed hardware against an isolated run on the same hardware.
- **What meets it today:** a process pool at 4 searches per 8-core machine meets it (92%, depth unchanged). Threads fail it at 2 searches (51%). Oversubscribing physical cores fails at 8 of 8 (66%).
- **Implication:** search capacity is one search per dedicated physical core, or per vCPU once calibrated (§9).
- **Overload:**
  - When all search slots are busy, queue boundedly: at most about one budget of wait, which keeps NFR-04 to NFR-07 within reach for most difficulties.
  - Beyond that, reject with `busy` so the client retries. Never shorten budgets silently.
  - Spectate requests can take lower priority than human-versus-AI requests, because viewers tolerate delay.
  - The owner must confirm these choices (REQUIREMENTS §7).

## 9. Limitations and open inputs

- **Hardware:**
  - One laptop measured these figures.
  - Cloud vCPUs are often hyperthreads, so a cloud core's nodes/s is unknown.
  - Wall-clock budgets keep latency fixed, but depth on cloud hardware will differ. Calibrate isolated nodes/s per difficulty on the target instance before sizing.
- **Agent workload:** sizes come from random-agent games; human games differ in action mix. History grows with events, not just plies.
- **Small concurrency samples:** 1–2 rounds per level. The live load test ran 8.7 s, with 30 decisions and 24 probes.
- **Not measured:**
  - network latency
  - NFR-01 page-load time
  - durable-store latency
  - process-pool search through the live API (scratch only)
  - Marshal at 8 concurrent
  - brotli
  - Firefox and Safari
- **Model inputs are assumptions:** thinking time, mix, completion, duty factor and bursts are not usage data. The Poisson peak assumes independent sessions.
- **Open inputs:**
  - budget ceiling
  - expected judging traffic and dates
  - AWS account vCPU quotas and region
  - cloud CPU calibration
  - spectator limits
  - saturation policy (queue against reject)
  - abandoned-game archiving
  - the session token decision

## 10. Deployed measurements (E13, 2026-12-20)

Measured against the live deployment in ap-south-1 from one client in India, through CloudFront (`EXPERIMENTS.md` E13). These replace the "unknown" rows of §7 for this architecture.

| Component (§7) | Cloud measurement |
| --- | --- |
| Network round trip plus session load plus durable write (human action) | 81 ms median, 140 ms p95, end to end |
| Engine turn overhead beyond the budget (load, claims, commit, network) | 0.11–0.14 s median, at most 0.23 s p95 (Recruit 0.43 s p95, likely a cold start) |
| Admission rejection | 503 or 429 with `Retry-After` in about 65 ms median |
| Search per budget on one Lambda arm64 vCPU (1,769 MB) | Depth 3.0, 3.75, 4.5 and 4.5 for Recruit to Marshal; median nodes 423 to 2,429 (different positions from §3.6) |

- **Capacity at the deployed configuration:** at most 3 concurrent searches (2 interactive, 1 spectator).
  - At Commander (≈1.15 s per turn), that is about 1.7 interactive engine turns per second.
  - With a human think time of 10 s or more per move, that is roughly 15–20 simultaneous versus games before players start seeing "busy" retries. This is derived from the measured turn time; it was not load-tested at that scale.
- **NFR-16 and NFR-17:**
  - NFR-17 (4 simultaneous searches) is not met at the current quota and slots, by design: 3 slots fit the 10-execution quota with headroom for gameplay. Raising the slots is a parameter change once the quota increase is granted.
  - NFR-16 (20 concurrent active games) depends on think time, as above.
- **Account concurrency:** peak use was 7 of 10 during the saturation test. Rejected requests briefly occupy executions, so the quota, not the admission pools, is the hard ceiling for bursts. (Historical, E13.)
- **After the quota increase (milestone 10B, E16):**
  - The quota is 1,000. Each function now has a reservation: gameplay 20, interactive AI 8, spectator AI 3, sweep 2, leaving 967 unreserved.
  - The same saturation workload peaked at 7 / 4 / 3 executions with 0 throttles. Successes, latency and search depth matched the baseline within single-run noise.
  - A 12-request burst reached the interactive ceiling (8) and crossed the spectator ceiling once (1 throttle, a bare 503 the client retries).
  - Search capacity is still 3 concurrent searches. The quota and reservations change isolation, not throughput.


## 11. Online duels (milestone 9A)

Online duels use no engine capacity. Their load is polling: about 0.47 requests/s per game with both tabs visible, about $0.10/hour at 20 concurrent games (estimate, DESIGN §9). Measured end to end from India (E14): status median 76 ms; action median 99 ms; move visible on the other device after 2.5–3.0 s, set by the polling interval.


## 12. Milestone 9B

Unchanged. Maps don't change the size of the stored session document (deposits were already stored as tiles). The technology tree adds at most 6 technologies to a player's set and 6 research actions to the branching factor. Search budgets and admission limits are unchanged, and no capacity was measured for 9B.

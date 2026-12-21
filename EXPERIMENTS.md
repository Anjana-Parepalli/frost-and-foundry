# Frost & Foundry — Experiment Record

Durable record of measurements and experiments. Raw machine-readable outputs are in `benchmarks/results/` (one timestamped file per run; earlier files are never overwritten). Each JSON file contains the git revision, whether the working tree was dirty, Python version and platform. Implementation decisions live in `DEVELOPMENT.md`.

Environment for all runs below unless noted: macOS 26.7.5 (Darwin 25.6), x86_64, Python 3.12.16, single process, laptop under normal load. Wall-clock numbers are indicative, not controlled benchmarks.

---

## E0. Milestone 2 measurements (historical, reported)

**Status:** transcribed from `DEVELOPMENT.md` (milestone 2 handoff). The raw per-ply observations were not saved and the exact seeds of the timing loop were not recorded beyond what is stated here. These numbers predate the factory cap and the milestone 3 optimizations. They are not comparable with later runs except as rough context.

- Workload: seeded random play, 10 games (seeds 0–9), round limit 50, policy = 30 % bias towards economic actions, otherwise uniform; unlimited factories.
- `legal_actions(initial)`: 1.15 ms, 78 actions.
- `legal_actions` across play: mean 1.98 ms, p95 3.16 ms.
- `apply_action` + `advance_turn`: mean 4.23 ms, p95 6.33 ms.
- Branching: mean 65.5, max 184; up to 29 factories built in random play. All 10 games ended at the round limit.

---

## E1. Factory cap under a uniform random policy

**File:** `benchmarks/results/factory_cap-20261219T110044Z.json` (revision `25da4e9` + uncommitted milestone 3 work, dirty tree).

**Question:** How does the per-player factory cap (1, 2, 3, unlimited) change the action space and game flow when the policy is held fixed?

**Hypothesis:** Capping factories reduces mean branching and the share of construction and manufacturing actions. It does not reduce branching in early positions, before any factory exists (the initial position still has 58 construction actions).

**Method:** `python -m benchmarks.factory_cap --seeds 20 --round-limit 60`. The policy is uniform random over `legal_actions`. The same 20 seeds (0–19) are used for every cap: agent RNG `Random(seed)`, weather RNG `Random(1_000_000 + seed)`. That makes 80 games in total.

**Results** (20 games per cap, all 120 plies):

| Cap | Mean branching | Max branching | Move / Build / Manufacture share | Max factories of one player (mean) | Terminal results |
| --- | ---: | ---: | --- | ---: | --- |
| 1 | 36.3 | 194 | 0.914 / 0.022 / 0.064 | 1.0 | 20 round limit |
| 2 | 41.3 | 213 | 0.848 / 0.047 / 0.106 | 2.0 | 20 round limit |
| 3 | 45.9 | 178 | 0.776 / 0.076 / 0.147 | 3.0 | 20 round limit |
| unlimited | 76.8 | 179 | 0.469 / 0.266 / 0.265 | 15.2 | 20 round limit |

**Interpretation:** under this policy, the default cap of 2 roughly halves mean branching compared with unlimited factories (41.3 vs 76.8), and moves become the large majority of chosen actions. The maximum branching barely changes, because peak positions are dominated by construction choices available before the cap binds, plus open positions with many piece moves. Every game reached the round limit, so the random policy says nothing about decisiveness.

**Limitations:** random play is not representative of strategic play. These results describe the rules' action space only. They say nothing about balance, enjoyment, or causal effects on strong play. The sample is 20 seeds per cap, and there are no confidence intervals.

---

## E2. Transition throughput before and after the milestone 3 optimizations

**Files:** `benchmarks/results/transitions-before-20261219T110133Z.json`, `benchmarks/results/transitions-after-20261219T110214Z.json` (both on a dirty tree at revision `25da4e9`).

**Question:** Do the three milestone 3 changes reduce the cost of transitions and of agent decisions? The changes are the conservative attacker pre-filter in `is_attacked`, the early-stopping existence check in `terminal_result`, and the trusted apply path.

**Method:** `python -m benchmarks.transitions --label {before,after} --save`.
- Workload 1: 5 seeded uniform-random games (seeds 0–4, round limit 40, 400 plies) through the validated public API.
- Workload 2: `GreedyAgent(seed=0)` decisions on the first 30 decision states of game 0.
- The two runs were taken minutes apart on the same machine. In the "before" run the greedy agent used validated `apply_action`; in the "after" run it uses the trusted path.

**Results:**

| Metric | Before | After |
| --- | ---: | ---: |
| Random-game ply (validated API), mean | 5.17 ms | 2.31 ms |
| Random-game ply, p95 | 7.11 ms | 3.54 ms |
| Greedy decision, mean (30 decisions) | 137.2 ms | 21.0 ms |
| Greedy decision, max | 360.2 ms | 49.5 ms |

A second "after" run (not saved, printed during development) gave 2.44 ms per ply and 20.8 ms per greedy decision, which is consistent with the saved run.

**Interpretation:** most of the cost was the per-candidate king-safety check scanning every enemy piece, together with repeated full legal-action generation. The equivalence of every optimized path is checked in `tests/test_trusted_transitions.py`.

**Limitations:** this is a single run per label, with no repeated timing or variance estimate, on a laptop that may have had other load.

---

## E3. Search depth reached per time budget

**File:** `benchmarks/results/search_budget-20261219T110631Z.json` (dirty tree at revision `25da4e9`).

**Question:** What iterative-deepening depth does Boreas complete within interactive budgets, using the default `SearchConfig`?

**Method:** `python -m benchmarks.search_budget`. The positions are the decision states at plies 0, 10, 20, 40 and 60 of a seeded greedy-vs-random game (weather `Random(0)`). The budgets are 0.25, 0.5, 1 and 2 s. The default config is selective, with root width 12, inner width 6, 2 construction sites, 2 deployment variants and stochastic weather.

**Results** (completed depth / decision nodes visited):

| Ply (legal actions, weather) | 0.25 s | 0.5 s | 1 s | 2 s |
| --- | --- | --- | --- | --- |
| 0 (78, Clear) | 2 / 459 | 3 / 936 | 4 / 1913 | 4 / 3924 |
| 10 (125, Snowfall) | 2 / 411 | 3 / 800 | 3 / 1516 | 4 / 3215 |
| 20 (28, Snowfall) | 2 / 470 | 3 / 943 | 3 / 1614 | 4 / 3325 |
| 40 (31, Blizzard) | 3 / 537 | 3 / 1129 | 4 / 2320 | 4 / 4398 |
| 60 (165, Blizzard) | 3 / 431 | 3 / 943 | 4 / 1885 | 4 / 3454 |

No search fell back to the cheap action. Elapsed times stayed within about 1 ms of the budget.

**Interpretation:** at about 1 s per move, Boreas completes 3–4 player actions with weather chance nodes, at roughly 1,800–2,300 decision nodes per second. Depth is limited by selective widths and Python transition cost, not by the number of legal actions.

**Limitations:** five positions from one game, one run each. Wall-clock search is not reproducible. Depth also depends on the selective widths.

---

## E4. Smoke tournament and weather-model ablation

**Files** (all on a dirty tree at revision `25da4e9`):
- `benchmarks/results/match-greedy-vs-random-20261219T111121Z.json`
- `benchmarks/results/match-boreas-vs-random-20261219T111141Z.json`
- `benchmarks/results/match-boreas-vs-greedy-20261219T111230Z.json`
- `benchmarks/results/match-boreas-vs-boreas-persist-20261219T111525Z.json`
- Earlier identical run whose JSON saving crashed (fixed since): `benchmarks/results/match-smoke-unsaved-json-20261219.log`. Its console output is kept as raw evidence.

**Question:** Do all three agents complete games legally within budget? How do they compare in a small, time-bounded smoke test? Does weather-aware search differ from an otherwise identical search that assumes the current weather persists?

**Method:** `python -m benchmarks.match A B --pairs N --budget 0.5 --round-limit 60`.
- Each pair seed plays two games with colours swapped. Weather comes from `Random(seed)`, and the agent RNGs use `2*seed` and `2*seed+1`.
- Boreas uses the default `SearchConfig` with a 0.5 s wall-clock budget per decision.
- `boreas-persist` is identical except that its search assumes the current weather continues. The actual games still sample real weather.
- Every agent action is validated by `apply_action`.

**Results** (saved run):

| Match (seeds) | Games | Result for the first agent (W-L-D) | Terminal reasons | Mean decision latency |
| --- | ---: | --- | --- | --- |
| greedy vs random (0–2) | 6 | 6-0-0 | 6 checkmate | greedy 38 ms, random 0.6 ms |
| boreas vs random (0) | 2 | 2-0-0 | 2 checkmate | boreas 475 ms |
| boreas vs greedy (0–1) | 4 | 4-0-0 | 4 checkmate | boreas 478 ms, greedy 48 ms |
| boreas vs boreas-persist (0–1) | 4 | 0-2-2 | 2 checkmate (both by persist as White), 2 round limit | 489 ms / 479 ms |

- **Search depth:** the mean completed depth was about 2.9–3.05 as White and about 1.9–2.1 as Black (minimum 1). `boreas-persist` averaged 3.6–3.95.
- **Latency and fallbacks:** the maximum decision latency was 0.502 s, and no decision fell back to the cheap action.
- **Action mix:** Boreas both builds factories and manufactures. In the persist games, for example, it chose 2–3 builds, 4–13 orders and 14–46 moves per game.
- **Unsaved earlier run:** the same commands, run minutes earlier, gave the same first three matches as wins (boreas vs random 2-0-0 with different game lengths). The ablation came out 0-3-1 for weather-aware Boreas. Wall-clock search is not reproducible, so the runs differ.

**Interpretation:**
- All agents complete games and choose only legal actions within the configured budget.
- In this tiny sample, Boreas beat greedy and random, and greedy beat random.
- **Ablation:** the weather-blind search did not lose a game against weather-aware search in either run. One likely mechanism is visible in the data: enumerating 2–3 weather outcomes after every Black action makes the tree bushier. So the weather-aware search completes fewer plies within the same time, especially as Black, where a chance node sits directly below the root.
- This is a search-efficiency effect within a fixed time budget. It doesn't show that modelling weather is useless, and the sample can't separate it from colour effects.

**Limitations:**
- 16 games in the saved run.
- No confidence intervals or significance claims.
- Round limit 60 rather than the game's 100.
- Wall-clock budgets on one laptop.
- Untuned evaluation weights.
- These results do not establish engine strength.
- **Possible follow-ups (not run):** a fixed-work comparison (`--max-nodes`), more pairs, and cheaper chance handling (for example, sampling or skipping chance nodes at the deepest ply).

---

## E5. Technology-enabled smoke matches

**Files** (dirty tree at revision `d510f2a`, with the uncommitted technology tree):
- `benchmarks/results/match-greedy-vs-random-20261219T140447Z.json`
- `benchmarks/results/match-boreas-vs-greedy-20261219T140532Z.json`

**Question:** With the five research actions in the rules, do all agents still finish games with legal actions? Do the greedy agent and Boreas ever choose to research?

**Hypothesis:** Games still finish legally and within budget. Both agents choose research in at least some games, because the evaluation gives each owned technology a small positive value.

**Method:**
- Run 1: `python -m benchmarks.match greedy random --pairs 2 --round-limit 60`.
- Run 2: `python -m benchmarks.match boreas greedy --pairs 2 --max-nodes 400 --round-limit 30`.
- Seeds 0–1, each played twice with colours swapped. Weather comes from `Random(seed)`; agent RNGs are `2*seed` and `2*seed+1`.
- Research costs as configured: 40 / 35 / 30 / 45 / 40 gold for Mechanized Rooks, Mobile Cavalry, Efficient Furnaces, Winter Logistics and Royal Insulation.
- Boreas uses a fixed work limit of 400 decision nodes rather than a time budget, so its choices are reproducible from the seed. Run 2 uses a 30-round limit to keep it short.

**Results:**

| Match (seeds) | Games | First agent W-L-D | Endings | Mean latency | Research actions (first / second agent) |
| --- | ---: | --- | --- | --- | --- |
| greedy vs random (0–1) | 4 | 4-0-0 | 4 checkmate (46–114 plies) | greedy 55 ms, random 0.9 ms | 11 / 7 |
| boreas vs greedy (0–1) | 4 | 4-0-0 | 4 checkmate (52–60 plies) | boreas 336 ms, greedy 61 ms | 4 / 7 |

- **Every technology was researched at least once.** Across the 16 player-games, the number researching each technology was: Efficient Furnaces 10, Mobile Cavalry 6, Mechanized Rooks 6, Royal Insulation 4 and Winter Logistics 3.
- **Boreas** researched in 3 of its 4 games: Mechanized Rooks with Winter Logistics, Mobile Cavalry, and Mechanized Rooks. It also built 2–4 factories and placed 5–7 production orders per game.
- **Search depth:** Boreas's mean completed depth was 2.21, with a minimum of 1. There were no fallbacks.
- **Latency with a node limit:** latency varies with the position, from a mean of 0.34 s to a slowest decision of 0.92 s. A time budget would bound latency instead.

**Interpretation:** the technology actions integrate with every agent. Both search-based agents choose research some of the time, and nothing illegal or stuck occurred. This is a smoke test only. It says nothing about whether the costs are balanced or which technology is strongest.

**Limitations:**
- 8 games in total, short round limits, and two seeds.
- The two runs use different budgets and round limits, so they are not comparable with each other or with E4.
- Historical runs E0–E4 predate research. Rerunning them with today's default config would include research actions. To reproduce their rules, pass `GameConfig(research_cost={})`, which disables research. The benchmark CLIs don't expose that option.

---

## Engine laboratory (in-app view)

The game's "Engine lab" view (`GET /api/lab`, `api/lab.py`) shows E1–E5 as charts and tables. It computes every figure at request time from the result files named above and links each file through `GET /api/lab/evidence/{file}`, which serves only those files. Runs E1–E4 are labelled "Before technologies". E0 has no raw file, so it is not shown.

---

## Milestone 6 pre-registration (written before the runs below)

**Rules for every run in E6–E10:**
- Current technology-enabled rules, except where a coal variant is named.
- Each pair plays both colour assignments from one seed. Weather comes from `Random(seed)` and agent RNGs from `2*seed` and `2*seed+1`.
- Seeds 0–19 are tuning and screening seeds. Seeds 1000+ are held out for confirmation and are not reused for tuning.
- The frozen baseline engine is the engine at commit `f8cdd99`. Its fixed-work decisions are recorded in `tests/data/boreas_baseline_f8cdd99.json`, and `BASELINE` must reproduce them exactly.
- Total benchmark wall-clock time is capped at 30 minutes.

**Coal screening (E7):**
- Hold the agents fixed and vary one coal parameter at a time: `start-coal-15`, `passive-coal-1`, `blizzard-king-4` and `coal-yield-3`.
- Run greedy-vs-greedy and random-vs-random for 20 pairs per variant, with a 60-round limit.
- Metrics:
  - share of games ending in a frozen king
  - share of player-games with at least one decision at heating risk (P(freeze next turn) > 0)
  - warned decisions before each freeze
  - mean coal deposits controlled
  - terminal mix (checkmate, round limit, frozen king)
  - coal reserves by stage of the game

**Adoption rule for a coal change, decided in advance:** adopt the smallest single change only if the screen and then a held-out greedy-vs-greedy confirmation (seeds 1000–1019) both show all of the following:
1. Heating risk appears in at least 25% of player-games, against well under that for the baseline.
2. Frozen kings end at most 20% of games.
3. At least 80% of freezes follow at least 2 consecutive warned decisions.
4. Round-limit draws rise by no more than 10 percentage points.

A small Boreas sample must then show that the engine does not freeze needlessly. Otherwise the default stays, and the change is reported as a recommendation.

**Engine experiments (E8–E10), declared before any engine match was run:**
- Engines: `boreas-base` is the frozen baseline. `boreas` is the improved engine (`engine/presets.IMPROVED`), with `boreas-persist`, `boreas-hybrid1`, `boreas-hybrid2` and `boreas-noq` (no capture extension) as variants. All improved-engine weights were set by hand before these runs.
- Tuning check (not reported as evidence of strength): `boreas` and `boreas-noq` against `boreas-base` at 300 nodes on seeds 0–3. It only decides which improved configuration goes to the held-out runs.
- E8, old versus improved, on held-out seeds 1000–1007 (8 pairs, 60-round limit):
  - at equal fixed work (400 nodes per decision, counting capture-extension nodes)
  - at equal wall-clock (0.5 s per decision)
- E9, weather models with the improved engine, on seeds 1008–1015 (8 pairs, 40-round limit, 0.5 s): `boreas-persist`, `boreas-hybrid1` and `boreas-hybrid2`, each against `boreas` (stochastic).
- E10, difficulty ladder: completed depth and latency at 0.5, 1, 2 and 3 s on the 10 fixed positions of `tests/baseline_positions.py`, plus Commander (1 s) against Recruit (0.5 s) on seeds 1016–1019 (4 pairs, 40-round limit).
- Wall-clock runs use 7 worker processes on 8 physical cores.
- Reported per comparison: W/L/D from the first engine's view, score rate with a bootstrap interval over seeds, and latency mean, p95 and maximum and mean completed depth per engine. With 8 pairs these intervals are wide; no Elo or significance claims.
- The improved engine becomes the basis of the four difficulties unless E8 shows it scoring below 0.5 against the baseline at equal wall-clock, in which case the best-measured configuration is used and the result is reported.

## E6. Frozen baseline, trajectory accounting and profile

**Question:** can the current engine be frozen as a reproducible reference, and can every resource flow in a game be accounted for from the simulator itself?

**Method:**
- **Golden decisions:** `BASELINE` searched the 10 positions of `tests/baseline_positions.py` under the stochastic and persist weather models, at 300 nodes, on the clean commit `f8cdd99`. The action, value, nodes, depth, evaluations and chance outcomes are stored in `tests/data/boreas_baseline_f8cdd99.json` and checked by `tests/test_baseline_engine.py`. The 10 positions are decision states at fixed plies of two seeded greedy-vs-random games; they include both colours.
- **Trajectories:** `benchmarks/trajectory.py` records every decision and every automatic phase through an observe-only trace hook in `advance_turn`, which takes no part in rule logic. Each phase's inventory change is reconciled against its source:
  - income equals passive plus territorial income
  - heating equals the king's upkeep
  - production spending equals the number of advancing factories times their upkeep
  - deployment changes no inventory
- **Profile:** cProfile of `BASELINE` on 3 positions at 1,500 nodes each.

**Results:**
- All 20 golden cases reproduce exactly after every milestone 6 change.
- No reconciliation failures in any trajectory run of this milestone: 680 games, 0 failures, counted over every saved `trajectory-*.json` file.
- **Profile, 16.7 s total** (cumulative times overlap):

| Function | Time | Main cost inside |
| --- | ---: | --- |
| `advance_turn` | 7.2 s | `terminal_result` 3.9 s, `collect_income` 2.6 s |
| Candidate generation | 6.8 s | `legal_actions` 4.3 s, ordering 2.5 s |
| `piece_attacks` | 6.7 s | |
| `is_in_check` | 4.9 s | |
| `attack_map` | 4.3 s | |
| `evaluate` | 2.6 s | |

**Optimization taken:** territorial income now computes influence only on the six deposit squares instead of building full attack maps for both sides.
- **Exactness:** identical income in 1,354 checks over six seeded random games.
- **Speed:** the golden-decision test then took 8.0 s against 14.0 s before, in a single run each; this was not repeated as a benchmark.

**Limitations:** the profile covers only 3 positions. The legal-action and check-detection cost, the largest remaining hot spot, was not changed: doing so would touch the core rules shortly before the deadline.

## E7. Is coal a real constraint? (coal screen)

**Question:** does coal ever threaten a king under the current rules, and would a small parameter change make heating a visible, recoverable pressure without random losses?

**Hypothesis:** each single change makes heating risk appear in a meaningful share of games.

**Method:**
- **Analytic flows:** `benchmarks/coal_flow.py` gives net coal per turn for each weather, coal deposit count, running factory count and technology. It uses the authoritative upkeep functions and the stationary weather distribution (Clear 0.318, Snowfall 0.398, Blizzard 0.284).
- **Screen:** greedy-vs-greedy and random-vs-random, 20 pairs (seeds 0–19), 60-round limit, for the baseline and the four pre-registered single changes.
- **Exploratory variant, added after the screen:** `lean-coal` (1 passive coal and coal deposits yielding 2). It changes two parameters, so it is outside the pre-registered rule.
- **Confirmation:** held-out greedy-vs-greedy (seeds 1000–1019) for the baseline and `lean-coal`, plus `boreas-base` against greedy (4 pairs, seeds 1000–1003, 40-round limit, 200 nodes).
- **Configuration:** all variants are `COAL_VARIANTS` in `benchmarks/trajectory.py`.
- **Files:** summaries in `trajectory_summary-coal-screen-20261219T151633Z.json` and `trajectory_summary-coal-heldout-explore-20261219T152127Z.json`; analytic flows in `coal_flow-20261219T151117Z.json`.

**Analytic results** (king only, no coal deposit, no factory):
- **Baseline:**
  - Net per turn is +1 in Clear, 0 in Snowfall and −1 in Blizzard; the expected net is +0.034.
  - Passive income alone keeps the king warm indefinitely in expectation; an unbroken Blizzard takes 30 turns to freeze it.
  - One running factory makes the expected net −1.93 per turn, and each coal deposit adds +4.
- `passive-coal-1`: expected net −0.97 per turn, 15 Blizzard turns to a freeze.
- `blizzard-king-4`: expected net −0.25 per turn, 15 Blizzard turns to a freeze.
- `start-coal-15`: same flows as the baseline, 15 Blizzard turns to a freeze.

**Screen results** (all player-games; "at risk" means at least one decision where some next weather could freeze the king):

| Rules | Players | Games | Endings | At risk | Frozen (warned) | Lowest coal, median |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| baseline | greedy v greedy | 40 | 22 checkmate, 18 round limit | 0% | 0 | 35 |
| start-coal-15 | greedy v greedy | 40 | 20 checkmate, 20 round limit | 0% | 0 | 20 |
| passive-coal-1 | greedy v greedy | 40 | 20 checkmate, 20 round limit | 0% | 0 | 34 |
| blizzard-king-4 | greedy v greedy | 40 | 20 checkmate, 20 round limit | 0% | 0 | 35 |
| coal-yield-3 | greedy v greedy | 40 | 16 checkmate, 24 round limit | 0% | 0 | 34 |
| lean-coal (exploratory) | greedy v greedy | 40 | 6 checkmate, 28 round limit, 6 frozen | 7% | 6 (2) | 28 |
| lean-coal (exploratory) | random v random | 40 | 36 round limit, 4 frozen | 5% | 4 (0) | 32 |

- **Correction (added in milestone 7):** in these self-play rows the colour-swapped game of each pair is identical to the first (same agent kinds, agent seeds and weather), so each "40 games" row is 20 distinct games counted twice. The shares above are unaffected; the sample is half the stated size. Verified on every self-play file with `benchmarks/economy_screen.py`.
- Every random-vs-random run with the baseline and the single changes ended all 40 games at the round limit, with no decision at risk.
- Players held 0.8–0.9 coal deposits on average.
- **Baseline per player-game, greedy:** 98 passive and 168 territorial coal earned, against 85 burned for heating and 38 for production. Coal accumulates: the mean reserve in rounds 41+ is 179.

**Held-out results:**
- **Greedy v greedy (seeds 1000–1019):**
  - Baseline: 20 checkmates and 20 round-limit draws, no risk.
  - `lean-coal`: 16 checkmates, 18 round limits, 6 frozen kings; 10% of player-games at risk; 0 of 6 freezes warned; lowest coal median 23, 10th percentile 2.
- **`boreas-base` v greedy (8 games):** 5 checkmates and 3 round limits with the baseline rules; 7 checkmates and 1 frozen king (warned) with `lean-coal`.

**Interpretation:**
- No pre-registered single change met criterion 1: none put a single king at risk.
- The two-parameter variant creates freezes, but they are mostly unwarned. From the player's view the freeze usually comes when a coal deposit is lost to the opponent in one move. Round-limit draws also rose by 25 percentage points on the screen.
- **No coal change is adopted.** The defaults stay.
- **Recommendation, needing your approval because it changes a mechanic:** to make coal matter, the fixed passive coal alone is not enough. Candidates are a storage cap or decay on coal reserves, or upkeep that grows with the number of pieces. Any of these needs its own screen.

**Limitations:**
- The greedy and random agents ignore coal entirely, so these runs show the economy's natural slack, not how a coal-aware player fares.
- The warning metric counts only the frozen player's own decisions. A deposit captured on the opponent's turn gives no warning by construction.

## E8. Previous versus improved Boreas

**Question:** is the improved engine stronger than the frozen previous engine at equal work and at equal thinking time?

**Hypothesis:** the improved evaluation and tactical ordering outweigh their extra cost per position.

**Method:** see the pre-registration above. Each pair plays both colour assignments; the weather comes from `Random(seed)`. Both engines are deterministic. Agent names come from `engine/presets.py`, and each file stores the full configuration of each engine (`engine_configs`; the tuning files predate that field).

**Tuning check (seeds 0–3, 300 nodes, 60-round limit; not evidence of strength):**

| Engine v previous engine | W–L–D | Score (bootstrap range) | Mean depth | Mean latency |
| --- | --- | --- | --- | --- |
| Improved with capture extension (named `boreas` in that file, now `boreas-q`) | 3–3–2 | 0.50 (0.19–0.75) | 1.54 v 2.09 | 0.29 s v 0.42 s |
| Improved without capture extension (named `boreas-noq` in that file, now `boreas`) | 4–1–3 | 0.69 (0.38–0.94) | 1.90 v 2.09 | 0.53 s v 0.49 s |

As declared, the better configuration, without the capture extension, became `IMPROVED` and went to the held-out runs. Files: `trajectory-baseline-boreas-vs-boreas-base-tuning-20261219T152357Z.json` and `trajectory-baseline-boreas-noq-vs-boreas-base-tuning-20261219T152459Z.json`.

**Held-out results (seeds 1000–1007, 8 pairs, 16 games, 60-round limit):**

| Budget | W–L–D (improved first) | Score (bootstrap range) | Endings | Mean depth, improved v previous | Latency mean / slowest, improved v previous |
| --- | --- | --- | --- | --- | --- |
| 400 nodes (equal work) | 8–1–7 | 0.72 (0.59–0.84) | 9 checkmate, 7 round limit | 2.09 v 2.25 | 0.81 / 1.62 s v 0.76 / 1.41 s |
| 0.5 s (equal time) | 12–2–2 | 0.81 (0.66–0.94) | 14 checkmate, 2 round limit | 1.84 v 1.99 | 0.500 / 0.542 s v 0.496 / 0.545 s |

- **Files:** `trajectory-baseline-boreas-vs-boreas-base-e8-fixed-20261219T152951Z.json` and `trajectory-baseline-boreas-vs-boreas-base-e8-clock-20261219T153149Z.json`.
- **Workers:** the fixed-work run used 8 worker processes and the timed run 7, on 8 physical cores. Latencies in the fixed-work run include that contention, and its timings are not budgets.

**Interpretation:**
- The improved engine scored above 0.5 against the previous one at both budgets, and the lower ends of both bootstrap ranges are above 0.5.
- It searches slightly shallower at the same time: about 1.8 versus 2.0 actions ahead in mid-game positions, because its evaluation costs more per position. Its strength comes from what it evaluates and keeps, not from depth.
- By the pre-declared rule, the improved engine is the basis of all four difficulties.

**Limitations:**
- 16 games per budget, and one hand-set weight vector.
- The bootstrap resamples only 8 seeds.
- No Elo or significance claim.
- The round limit is 60, not the game's 100.

**Addendum to the pre-registration, written after the persist-v-stochastic result of E9 but before either hybrid result:**
- **Choosing the difficulties' weather model:** the model with the highest E9 score against `stochastic` wins.
- **Ties:** if a hybrid model scores within 0.05 of the best, it is preferred, because it still models the next weather change explicitly.
- **Fallback:** stochastic remains the choice unless some model scores above 0.5 against it.
- **Added to E10, also before the hybrid results:** each weather model at 1 s on the 10 fixed positions, plus two weather-sensitive positions from the tactical tests: the blizzard-range mate and the coal-risk position.

## E9. Weather models in the improved engine

**Question:** at equal thinking time, does enumerating weather outcomes (`stochastic`), assuming the weather holds (`persist`), or a hybrid (outcomes for the first 1 or 2 round boundaries on each line, then persistence) play best?

**Method:**
- Each variant plays the stochastic improved engine (`boreas`): 8 pairs on held-out seeds 1008–1015, 16 games, 40-round limit, 0.5 s per decision, 7 workers.
- Every variant shares the same evaluation and ordering; only the weather model differs.

**Results:**

| Variant v stochastic | W–L–D | Score (bootstrap range) | Score as White / as Black | Endings | Mean depth, variant v stochastic | Slowest move |
| --- | --- | --- | --- | --- | --- | --- |
| persist | 5–0–11 | 0.66 (0.56–0.72) | 0.75 / 0.56 | 5 checkmate, 11 round limit | 2.59 v 1.86 | 0.535 s v 0.549 s |
| hybrid, H=1 | 4–4–8 | 0.50 (0.50–0.50) | 0.75 / 0.25 | 8 checkmate, 8 round limit | 1.78 v 1.79 | 0.536 s v 0.541 s |
| hybrid, H=2 | 5–4–7 | 0.53 (0.50–0.59) | 0.81 / 0.25 | 9 checkmate, 7 round limit | 1.77 v 1.78 | 0.504 s v 0.536 s |

Files: `trajectory-baseline-boreas-persist-vs-boreas-e9-20261219T153336Z.json`, `trajectory-baseline-boreas-hybrid1-vs-boreas-e9-20261219T153519Z.json` and `trajectory-baseline-boreas-hybrid2-vs-boreas-e9-20261219T153702Z.json`.

**Interpretation:**
- `persist` gains about 0.7 actions of depth at the same time and scored above 0.5 at the lower end of its bootstrap range. This is consistent with the 4-game ablation in E4.
- The hybrids gain nothing at this budget. At about 2 actions ahead, a line crosses at most one or two round boundaries, so H=1 and H=2 enumerate almost exactly what the stochastic model does. Their mean depths match, and every seed pair split 1–1 or drew, which shows as the colour asymmetry.
- Under the selection rule declared before the hybrid results, `persist` is the difficulties' weather model (`engine/presets.DIFFICULTY_ENGINE`).
- **What persist gives up:** the engine still sees the current weather's effects (range, upkeep), and its coal evaluation still uses the published transition row. Only its search assumes the weather will not change.

**Limitations:**
- 16 games per comparison, all at 0.5 s. At 2–3 s the search reaches more round boundaries, and the hybrids may differ there; that was not measured.
- `persist` was not played directly against the previous engine.

## E10. Difficulty ladder

**Question:** do the four difficulties differ in what they see and how they play?

**Method:**
- **Depth:** `benchmarks/difficulty_depth.py` runs the difficulty engine (`DIFFICULTY_ENGINE`, improved search with the weather assumed to hold) at each budget. It searches the 10 positions of `tests/baseline_positions.py`, one at a time in one process.
- **Weather models on positions:** `benchmarks/weather_models.py` runs each weather model at 1 s on the same positions plus the two weather-sensitive positions from the tactical tests.
- **Ladder:** Commander (`boreas-persist@1`) against Recruit (`boreas-persist@0.5`), 4 pairs on held-out seeds 1016–1019, 40-round limit, 7 workers.
- **Files:**
  - `difficulty_depth-20261219T153921Z.json`
  - `weather_models-20261219T154011Z.json`
  - `trajectory-baseline-boreas-persist@1-vs-boreas-persist@0.5-e10-ladder-20261219T154155Z.json`

**Results by difficulty** (10 positions each):

| Difficulty | Budget | Actions ahead, mean (min–max) | Positions searched, mean | Slowest move |
| --- | --- | --- | --- | --- |
| Recruit | 0.5 s | 3.2 (3–4) | 403 | 0.501 s |
| Commander | 1 s | 3.9 (3–5) | 756 | 1.002 s |
| General | 2 s | 4.2 (3–5) | 1,239 | 2.002 s |
| Marshal | 3 s | 4.7 (4–6) | 2,246 | 3.001 s |

**Weather models at 1 s:**

| Model | Mean depth, ordinary positions | Weather branches per search | Weather-sensitive moves found | Slowest move |
| --- | --- | --- | --- | --- |
| stochastic | 2.5 | 524 | 2 of 2 | 1.001 s |
| persist | 3.7 | 0 | 2 of 2 | 1.001 s |
| hybrid, H=1 | 2.5 | 80 | 2 of 2 | 1.001 s |
| hybrid, H=2 | 2.4 | 470 | 2 of 2 | 1.001 s |

**Ladder match:** Commander against Recruit went 3–1–4, a score of 0.625 (bootstrap range 0.50–0.75), with 4 checkmates and 4 round limits. Commander scored 0.88 as White and 0.38 as Black. Mean depth in play was 3.20 against 2.64, and the slowest moves took 1.004 s and 0.504 s.

**Interpretation:**
- Depth and work rise with every step up the ladder, and every move ended within about 2 ms of its budget.
- One small match favours Commander over Recruit.
- General and Marshal were not played against each other or against Commander, because that would have exceeded the 30-minute benchmark cap. Their order rests only on depth, and their labels are budget-based, not verified strength.

**Limitations:**
- 8 games in the ladder.
- 10 positions for depth, from two greedy-versus-random games.
- All four weather models found both weather-sensitive moves, so those positions do not separate them.

**Benchmark wall-clock for E7–E10:** 250 s coal screen, 170 s exploratory and held-out coal, 103 s tuning check, 614 s E8 and E9, 222 s E10. That totals 1,359 s (22.7 min), within the 30-minute cap. The profile in E6 (16.7 s) and the analytic coal flows are not included.

---

## Milestone 7 pre-registration (written before the runs below)

**Question:** with movement fuel, reduced coal income, dearer king heating and gradual cold exposure, does coal become a constraint that shapes play, can a cold king recover, and do frozen kings stay a minority?

**Configurations** (`ECONOMIES` in `benchmarks/trajectory.py`; ruleset names are recorded in every game):
1. `m7-legacy`: the milestone 6 rules (`LEGACY_CONFIG`): 30 starting coal, 2 passive, heating 1/2/3, immediate freezing, free movement.
2. `m7-cold`: 25 starting coal, 1 passive, heating 2/3/4 and exposure threshold 3, with free movement.
3. `m7-candidate`: the same plus the movement costs of the milestone specification (the new default).
4. `m7-cheap-move`: the candidate with every positive movement cost one lower (zero costs stay zero).
5. Only if none of 2–4 meets the targets: one modest change to starting coal or passive income, justified here before it runs.

**Agents, held fixed across configurations:**
- Screening: `greedy-winter` (one-step greedy with `WINTER_WEIGHTS`; identical to the milestone 6 improved weights under legacy rules) against itself, and `random` against itself.
- Confirmation: the difficulty engine `boreas-persist` (milestone 7 weights, fuel-aware ordering) at a fixed 300 nodes per decision against `greedy-winter`.

**Seeds:** screening 0–19 (20 pairs, both colour assignments: 40 games per configuration and policy). Confirmation on fresh held-out seeds 2000–2007 (8 pairs, 16 games). Seeds 2000+ were never used before.

**Round limits:** greedy and Boreas games at 60 rounds, as in E7 (disclosed: shorter than the real 100). Random games at the full 100 rounds.

**Metrics, with denominators stated** (games for endings, player-games for exposure):
- coal by stage, passive and territorial income, heating, factory and movement spending
- unpaid heatings, exposure incidence (any turn start ending cold), maximum exposure, recoveries to warm, cold turns before a freeze (visible warnings)
- unaffordable share of geometric moves by piece and weather, decisions with at least one unaffordable move
- check decisions with an unaffordable evasion, checkmates or stalemates where a move lacked only fuel
- deposit control, production pauses and held orders, action mix, research, endings and game length
- resource reconciliation failures (must be 0)

**Targets (provisional design targets, not proof of enjoyment), judged on greedy-winter v greedy-winter:**
1. Exposure (at least one unpaid heating) in at least 20% of player-games.
2. Frozen kings end at most 20% of games.
3. Round-limit draws rise by at most 10 percentage points against `m7-legacy`.
4. Checkmate stays viable: checkmates fall by at most 15 points against `m7-legacy`.
5. Recovery: most cold episodes not ending the game return to warm.

**Adoption rule, decided in advance:** keep the candidate (configuration 3) as the default if it meets targets 1–4 on the screen and its held-out Boreas sample shows no needless freezes (no Boreas freeze without at least one earlier cold turn). If it fails, prefer `m7-cheap-move`, then `m7-cold`, under the same rule. If none passes, keep the safest tested configuration (fewest freezes) and ask for a product decision before changing the default.

**Hypotheses:**
- H1: the candidate meets targets 1–4.
- H2: movement fuel, not heating alone, is what makes coal bind: `m7-cold` shows less exposure and fewer fuel-constrained decisions than the candidate.
- H3: `m7-cheap-move` lies between `m7-cold` and the candidate.

**If time remains (lower priority):** persistence, hybrid H=1 and stochastic Boreas under the adopted economy, paired seeds 2100–2103 at 0.5 s. Hypothesis: fuel-dependent mobility and survival raise the value of weather foresight. The default weather model changes only on clear evidence.

**Budget:** total benchmark wall-clock capped at 25 minutes; partial runs are saved and disclosed.

**Addendum before configuration 5 (written after the screen of 1–4, before running 5):**
- None of configurations 2–4 met all targets on the screen (results in E11). The candidate came closest: exposure 30% of player-games but frozen kings in 25% of games, against the 20% limit.
- The candidate's greedy freezes came in rounds 25–59, after 2–6 unpaid heatings, from small shortfalls of a few heatings, not from an opening collapse.
- **Configuration 5, `m7-start-35`:** the candidate with 35 starting coal instead of 25 (5 more than the legacy 30). A one-time reserve of about three Snowfall heatings should rescue marginal mid-game shortfalls while leaving every per-turn flow, and so the fuel pressure, unchanged. Same agents, seeds and limits as the screen.
- **Method correction found while analysing the screen:** in self-play the colour-swapped game of a pair is the same game as the first (same agent kinds, agent seeds and weather), so each self-play cell holds 20 distinct games, each counted twice. Shares are unaffected; denominators are reported as distinct games from here on. The same applies to the self-play rows of E7.

## E11. The winter economy (milestone 7)

**Question:** which economy makes coal a real, survivable constraint? Pre-registration, targets and adoption rule are above, all written before the runs.

**Method and configuration:**
- **Screen:** `benchmarks.trajectory`, seeds 0–19 colour-swapped, `--keep 2`, 15 workers. Five configurations from `benchmarks/trajectory.VARIANTS`: `m7-legacy`, `m7-cold`, `m7-candidate` (= `DEFAULT_CONFIG`, ruleset `winter-economy-1`), `m7-cheap-move`, and `m7-start-35`, added under the addendum above. Policies: `greedy-winter` self-play, 60-round limit; `random` self-play, 100-round limit.
- **Held-out confirmation:** `boreas-persist` (the difficulty engine, `IMPROVED` = winter weights plus fuel-aware ordering) at `--max-nodes 300` against `greedy-winter`, seeds 2000–2007 colour-swapped (16 distinct games), 60-round limit, for legacy, candidate, cheap-move and start-35.
- **Summary:** `benchmarks/economy_screen.py`, which checks the targets against `m7-legacy` with the same agents and verifies the self-play duplication.
- Revision `ca7c925` plus uncommitted milestone 7 changes (files record `dirty: true`).

**Files** (`benchmarks/results/`): `trajectory-m7-*-m7-screen-20261219T16*.json` (10), `trajectory-m7-*-m7-heldout-20261219T16*.json` (4), summaries `economy_summary-m7-screen-final-20261219T165337Z.json` and `economy_summary-m7-heldout-20261220T032346Z.json`. Earlier summaries `economy_summary-m7-screen-20261219T164939Z.json` and `-with-5-20261219T165249Z.json` are the same numbers before the distinct-game count was added.

**Results, screen** (20 distinct games per row; "cold" = share of player-games with at least one unpaid heating; recoveries = cold spells that returned to Warm):

| Config | Policy | Checkmate | Round limit | Frozen | Cold | Recovered | Coal per player-game: moves / heating / production | Failed targets |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| legacy | greedy | 45% | 55% | 0% | 0% | – | 0 / 94 / 41 | reference |
| legacy | random | 10% | 90% | 0% | 0% | – | 0 / 154 / 38 | reference |
| cold | greedy | 75% | 20% | 5% | 5% | 10/14 | 0 / 117 / 35 | exposure |
| cold | random | 10% | 80% | 10% | 10% | 12/16 | 0 / 224 / 37 | exposure |
| candidate | greedy | 70% | 5% | 25% | 30% | 28/44 | 40 / 110 / 31 | frozen |
| candidate | random | 15% | 25% | 60% | 38% | 24/50 | 67 / 159 / 27 | frozen |
| cheap-move | greedy | 70% | 25% | 5% | 10% | 0/8 | 19 / 135 / 39 | exposure, recovery |
| cheap-move | random | 5% | 75% | 20% | 15% | 6/14 | 36 / 209 / 35 | exposure |
| start-35 | greedy | 45% | 40% | 15% | 17% | 20/34 | 45 / 126 / 35 | exposure |
| start-35 | random | 10% | 35% | 55% | 33% | 14/38 | 76 / 179 / 30 | frozen |

(Episode counts are counted over both copies of each duplicated self-play game, so they are doubled; the ratios are unaffected.)

**Results, held out with Boreas** (16 distinct games each):

| Config | Checkmate | Round limit | Frozen | Cold | Recovered | Boreas score | Freezes by side | Failed targets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| legacy | 88% | 12% | 0% | 0% | – | 14.0/16 | – | reference |
| candidate | 75% | 6% | 19% | 28% | 5/9 | 14.5/16 | 3 greedy, 0 Boreas | none |
| cheap-move | 75% | 6% | 19% | 19% | 11/14 | 15.5/16 | 3 greedy, 0 Boreas | exposure |
| start-35 | 69% | 6% | 25% | 28% | 18/25 | 11.5/16 | 2 greedy, 2 Boreas | frozen, checkmate fall |

- Round-limit draws fell under every winter rule set (the target was a rise of at most 10 points), and reconciliation failures were 0 in all 264 recorded games (200 screen recordings, 64 held out).
- Benchmark time: about 583 s for the first screen, 143 s for configuration 5, and about 390 s held out (87 s measured for the candidate; the other three estimated from file timestamps), about 18.6 minutes in total, inside the 25-minute cap. The optional weather-model comparison was not run.

**Interpretation:**
- **Adoption rule outcome: no configuration adopted.** The rule required targets 1–4 on the screen first. The candidate failed the frozen-king limit (25% of greedy games, 60% of random ones), cheap-move and cold failed the exposure target, and start-35 failed exposure (greedy) and frozen (random). So the rule's fallback applies: keep the safest tested configuration and ask for a product decision before changing the default. `DEFAULT_CONFIG` stays the candidate the milestone specified; nothing was changed on these results.
- **Decision (2026-12-20, product owner, after these results):** retain the candidate as the default. Recorded as a product decision, not as an outcome of the rule.
- **Evidence for the decision:** on held-out seeds with the real engine the candidate met every target, and Boreas itself never froze (no needless freezes), while still losing kings' warmth in 28% of player-games and recovering from most cold spells. Its screen failure comes from the greedy and random agents running out of coal. The safest winter configuration by freezes is `m7-cold` (5% / 10%), but it hardly creates cold kings, which defeats the milestone's goal.
- H1 (the candidate meets 1–4) is rejected on the screen and supported held out. H2 is supported: cold showed 5% / 10% cold player-games and no fuel-constrained decisions, against 30% / 38% and 5.5% / 4% of decisions for the candidate. H3 is supported: cheap-move lies between them on exposure (10% / 15%) and fuel-constrained decisions (0.5% / 0.9%).
- **Balance note found in play:** on passive income alone in Clear weather (1 coal against 2 upkeep) a king without coal deposits oscillates Cold ↔ Critical rather than freezing at once, because every second turn is affordable. The meter and warnings show this correctly.

**Limitations:** 16–20 distinct games per row; greedy and random are weak proxies for human coal management; wall-clock thresholds untested beyond 300 nodes; the start-35 variant was added after seeing the screen and is exploratory.

## E12. Cloud workload and capacity measurements (milestone 8A)

**Question:** what does one game, one request and one search cost, how does search behave under contention, and what do hypothetical traffic scenarios demand? This is input for choosing a cloud architecture; it is not a balance or strength experiment.

**Hypotheses (stated before measuring):**
- H1: a search's CPU time equals its wall budget.
- H2: concurrent searches on threads share one core (the GIL); a process pool scales with physical cores.
- H3: search, not state or requests, dominates resource demand.

**Method and configuration:**
- **Environment:** revision `a343eee`, dirty (uncommitted benchmark scripts only); Intel i9-9880H, 8 physical and 16 logical cores, 16 GB; macOS 26.7.5 x86_64; CPython 3.12.16.
- **Rules and engine:** ruleset `winter-economy-1`, engine `boreas-m7` (difficulty engine, persist weather model).
- **Script:** `benchmarks/cloud_capacity.py`, with five phases:
  - **sizes:** a local random-v-random game through the controller (seed 7, 200 plies).
  - **assets:** the built frontend and the lab.
  - **search:** 7 positions from greedy(winter)-v-random games (seeds 3 and 11; plies 0, 7, 24 and 45) at all 4 budgets, measured with `time.thread_time`.
  - **concurrency:** 1, 2, 4 and 8 simultaneous Commander searches, plus 1 and 4 Marshal searches, as threads and as a scratch `ProcessPoolExecutor` (spawn).
  - **load:** a uvicorn subprocess on loopback port 8011. Idle latency per endpoint; 4 spectate games looping AI moves while a probe reads a snapshot every 100 ms; and 8 simultaneous AI requests against the 4 admission slots.
- **Inline helpers** (commands recorded in their files): worker import time, and the RSS of a bare search process.
- **Model:** `benchmarks/capacity_model.py` combines the measurements with documented assumptions for four hypothetical scenarios and a sensitivity grid.
- **Budget:** about 3.5 minutes of benchmark wall time, against the 8-minute cap.

**Files** (`benchmarks/results/`):
- `cloud_capacity-m8a-sizes-20261220T070459Z.json`: the sizes phase **failed** (frozensets unsupported by the JSON helper, then fixed); its assets phase is valid and used.
- `cloud_capacity-m8a-sizes-20261220T070536Z.json`
- `cloud_capacity-m8a-compute-20261220T070820Z.json`
- `cloud_capacity-m8a-startup-20261220T070925Z.json`
- `cloud_capacity-m8a-worker-rss-20261220T071421Z.json`
- `capacity_model-m8a-20261220T071059Z.json`

**Results** (full tables in `docs/cloud/CAPACITY.md` §3–§4):
- **H1 supported:**
  - Isolated searches used 99.2–99.6% of their wall time as thread CPU, with a maximum overrun of 2.5 ms and no fallbacks.
  - Depth: Recruit 3.14, Commander 3.86, General 4.43, Marshal 4.86. Speed: about 560–600 nodes/s.
- **H2 supported:**
  - **Threads:** aggregate throughput stayed at one core. At 4 concurrent Commander searches, each kept 27% of its isolated nodes and lost 1.6 levels of depth on average.
  - **Process pool:** at 4, searches kept 92% of their nodes with unchanged depth; at 8 on 8 physical cores, 66% and −0.44 depth.
  - **Live server, 4 concurrent searches:** probe snapshot latency rose from 6.8 ms (median) to 222 ms (median; p95 347 ms). AI responses took a median 1.09 s (max 1.37 s), at an average depth of 2.5.
  - **Admission burst:** 8 requests against 4 slots all succeeded; the queued four took 2.08 s.
- **H3 supported:**
  - Search is about 99% of modelled CPU demand in every scenario.
  - A session is 10 KB resident when fresh, plus about 3.3 KB per ply. A durable state is about 5.1 KB, with config by ruleset id and RNG by draw count.
  - History grows 788 B per ply; every action response carries the full history, 164 KB at 200 plies uncompressed (11 KB gzipped).
- **Durability checks** (verified at 0, 20, 60, 120 and 200 plies):
  - Replaying the action log reproduces the exact state; replay takes 0.71 s at 200 plies.
  - The weather RNG is restorable from seed plus draw count.
  - `GameState` cannot be pickled, because of the mappingproxy in `GameConfig`.
- **Other costs:**
  - `GET /api/lab` costs 0.58 s of CPU per request.
  - Frontend: 102 KB gzipped.
  - A bare search worker: about 13 MB RSS.
- **Model** (hypothetical scenarios):

  | Scenario | Mean search demand | Searches in flight, p99 |
  | --- | ---: | ---: |
  | Judging (20 games) | 4.4 cores | 10 |
  | Small launch (100) | 17 cores | 27 |
  | Growth (1,000) | 170 cores | 199 |
  | Spectator peak (200, 60% spectating) | 74 cores | 94 |

  A spectated game at the default pace demands 0.56 cores, about 7 times a versus game.

**Interpretation:**
- **Capacity:** with search on request threads, the current single-process server cannot serve even the judging scenario at full search quality.
- **What capacity depends on:** search cores and admission policy dominate, and spectator pacing is the largest lever on them.
- **Storage:** small in bytes, but sensitive to write amplification if history is rewritten each ply.

**Limitations:**
- One laptop, so the numbers are not cloud calibrations.
- 1–2 rounds per concurrency level; a short live load test (8.7 s).
- Sizes come from random-agent games.
- The model's usage inputs are assumptions, not data.
- Not measured: network, page load, durable-store latency, a process pool behind the live API, and brotli.

## E13. Deployed cloud service: latency, search, admission and faults (milestone 8B/8C)

**Question:** does the deployed service meet its latency and correctness requirements over the public internet? How deep does Boreas search on a Lambda vCPU? Does human play stay responsive while every engine pool is saturated? Do the lease, idempotency and archive protocols hold against the real DynamoDB and S3?

**Hypotheses (stated before measuring):**
- H1: ordinary routes answer within NFR-02 (p95 < 200 ms server-side) even including the network.
- H2: engine turns take their budget plus a bounded overhead (under 0.3 s), with depth comparable to E12.
- H3: with both engine pools saturated, human actions are unaffected and excess engine requests get 503 or 429 with `Retry-After`, never errors.
- H4: dead leases are recovered, live leases reject, and an archive retry after a crash creates no second object.

**Method and configuration:**
- **Deployment:**
  - ap-south-1, release `a343eee-dirty` (uncommitted milestone 8B code).
  - CloudFront → HTTP API → Lambda (python3.12, arm64). AI functions get 1,769 MB, gameplay 1,024 MB.
  - DynamoDB on demand, S3 archive.
  - Slots 2 interactive and 1 spectator, spectator pause 5 s, account concurrency quota 10.
- **Client:** developer laptop in India over the public internet. Every latency is a full HTTPS round trip through CloudFront, so it includes the network and is an upper bound on server time.
- **Script:** `benchmarks/cloud_e2e.py --base https://dq5zk8dlcb0yl.cloudfront.net --latency-n 10 --engine-turns 8 --admission-s 45`.
  - **latency:** 10 rounds of presets, health, local create, get, 2 actions, record, text record and positions; 5 lab fetches.
  - **engines:** 8 engine turns per difficulty. The engine plays White; Black answers with its first legal action.
  - **admission** (45 s), run concurrently:
    - 4 clients playing General versus games;
    - 3 clients spectating Marshal games;
    - 1 client playing a local two-player game every 0.5 s.
  - **correctness:** duplicate request id, stale revision, wrong or missing key, wrong-mode routes, illegal action, resignation.
  - **faults** (`--phases faults`, with AWS credentials):
    - both interactive slots set to dead leases (expired 120 s ago), then to live ones (expire in 40 s);
    - a resigned game's state set back to `pending`, then the sweep function invoked.
- **Telemetry:** CloudWatch Lambda metrics (invocations, errors, throttles, peak concurrency) and Logs Insights over the functions' structured `search` lines.
- **Seeds:** server-chosen (the cloud ignores client seeds), so positions are not reproducible. Each archived record contains its seed.

**Files** (`benchmarks/results/`):
- `cloud_e2e-m8c-20261220T103447Z.json`: latency, engines, admission and correctness.
- `cloud_e2e-m8c-faults-20261220T103914Z.json`: the faults result.
- Failed attempts, kept:
  - `…103509Z`: boto3 found no credentials;
  - `…103522Z` and `…103901Z`: the probe itself used the reserved word `archive`;
  - `…103836Z`: the game-creation limit returned 429 after 30 games that hour.
- `cloud_telemetry-m8c-20261220T104109Z.json`: per-minute search telemetry, Lambda metrics and the sweep recovery.
- `cloud_prices-m8b-20261220T101905Z.json`: Mumbai list prices, the input for the cost estimate.

**Results:**
- **Ordinary routes**, end to end from India (median / p95 / max):

  | Route | Median | p95 | Max |
  | --- | ---: | ---: | ---: |
  | presets | 57 ms | 128 ms | 138 ms |
  | create | 120 ms | 145 ms | 158 ms |
  | get | 62 ms | 67 ms | 67 ms |
  | action | 81 ms | 140 ms | 150 ms |
  | record | 63 ms | 75 ms | 78 ms |
  | positions | 64 ms | 79 ms | 84 ms |
  | lab | 65 ms | 109 ms | 110 ms |

  The lab is 5.7 KB on the wire (gzip).
- **Engine turns, 8 per difficulty, 0 fallbacks:**

  | Difficulty | Latency median / p95 | Search median | Overhead median / p95 | Depth mean (E12 laptop) | Nodes median (E12 laptop) |
  | --- | --- | ---: | --- | --- | --- |
  | Recruit | 0.60 / 0.94 s | 0.50 s | 0.09 / 0.43 s | 3.0 (3.14) | 423 (302) |
  | Commander | 1.15 / 1.15 s | 1.00 s | 0.14 / 0.15 s | 3.75 (3.86) | 794 (559) |
  | General | 2.12 / 2.18 s | 2.00 s | 0.11 / 0.18 s | 4.5 (4.43) | 1,696 (1,153) |
  | Marshal | 3.12 / 3.23 s | 3.00 s | 0.12 / 0.23 s | 4.5 (4.86) | 2,429 (1,791) |
- **Admission under saturation (45 s):**

  | Client | Requests | Outcome | Latency of successes |
  | --- | ---: | --- | --- |
  | Interactive (4 clients) | 84 | 42 × 200, 42 × 503 `busy` | median 2.10 s, max 2.91 s |
  | Spectator (3 clients) | 31 | 11 × 200, 10 × 503 `busy`, 10 × 429 `paced` | median 3.14 s |
  | Local human (1 client) | 72 | 72 × 200 | median 84 ms, p95 151 ms, max 1.10 s |

  - Rejections answered in a median of 69 ms (interactive) and 63 ms (spectator).
  - CloudWatch recorded 0 errors and 0 throttles on all four functions. Peak concurrent executions: 7 of 10 for the account; 4 interactive (2 searching plus rejections in flight), 3 spectator and 5 gameplay.
- **Search under saturation** (Logs Insights; different positions, not a paired comparison):
  - 42 General searches: mean depth 4.19, median 1,387 nodes, every search 2.00 s.
  - The 8 isolated General searches a minute earlier: depth 4.5, median 1,668 nodes.
  - Marshal spectator searches during saturation: depth 5.0, median 2,694 nodes.
- **Correctness through CloudFront:**
  - A duplicate request id returned the identical snapshot, still at revision 1.
  - A stale revision got 409 `stale`.
  - A wrong or missing key got 401 for reads and actions.
  - `ai-move` and `spectate-move` on a local game got 409 `wrong_mode`.
  - An illegal action got 422, with the revision unchanged.
  - Resignation returned the result and revealed the seed.
  - A direct call to the API Gateway URL without the origin header got 403.
- **Faults:**
  - Dead leases were recovered: the engine turn was admitted (200) and committed.
  - Live leases were rejected with 503 and `Retry-After: 2`, revision unchanged.
  - After the leases were released, turns were admitted (200).
  - Archive retry: the resigned game was archived inline (1 S3 version). Set back to pending, the sweep reported `archived: 1`; the game left the index, still at 1 version.
- **Defect found and fixed during E13:**
  - The first fault run failed with `ValidationException: reserved keyword: archive`. `DynamoStore.set_archived` and `mark_expiring` used the reserved word `archive` without an alias, and the in-memory store used by the unit tests cannot reject that.
  - In production, finished games were written to S3 but never marked archived. Expiry of abandoned games would also have failed.
  - Fixed by aliasing (`#a`), with a regression test that runs every `DynamoStore` call against the official reserved-word list.
  - After redeploying, one sweep invocation found 3 stuck games and archived all 3. The bucket kept 3 objects with 3 versions, so the retry wrote nothing new.

**Interpretation:**
- **H1 holds.** Every ordinary route's p95 stays at or below 145 ms including the network; NFR-08 and NFR-09 hold as well.
- **H2 holds.** Engine overhead beyond the budget is about 0.1–0.15 s typical. Recruit had one slow turn (0.43 s at p95), likely a cold start. Depth matches E12 within about 0.4 plies. More nodes per budget on a Lambda vCPU than on the laptop, by about 40%, is suggestive only: the positions are different early-game positions.
- **H3 holds:**
  - Human play kept its idle latency while both pools were saturated, as the separate-function design intends (NFR-18).
  - Excess engine requests were rejected quickly with `Retry-After`; nothing failed.
  - The General depth and nodes under load were lower than the isolated sample, but the positions differ. Each search runs in its own Lambda execution, so a paired same-position test is needed before claiming NFR-14 either way.
- **H4 holds after the fix.** The reserved-word defect is exactly the kind of fault that only a live dependency reveals. The sweep recovering the stuck games is real evidence that the recovery path works.

**Limitations:**
- **Samples and client:** small samples (8 turns per difficulty, one 45 s saturation run) from one client location.
- **Not reproducible positions:** server seeds were not chosen, so there is no paired comparison with E12.
- **Lambda environments:** cold starts were not separated. Peak concurrency of 7 of 10 means a larger burst would reach account throttling before admission. This is why application admission is not a hard isolation guarantee.
- **Not measured:**
  - NFR-01 page load;
  - Firefox and Safari;
  - users outside India;
  - long games (more than 30 plies) in the cloud;
  - an expiry run with real 7-day-old sessions, though the sweep and expiry code paths are covered by unit tests and the alias fix;
  - ruleset migration with a stored legacy game in the cloud (unit tests only).


## E14. Online duels on the public deployment (milestone 9A)

- **Question:** do private online duels work end to end through CloudFront, API Gateway, Lambda and DynamoDB, with exactly one guest per invitation under concurrent redemption?
- **Hypothesis:** the conditional join admits exactly one of several simultaneous redemptions; moves reach the other seat within one polling interval (about 2.5–3 s); no response contains a key.
- **Method:** `python -m benchmarks.online_smoke https://dq5zk8dlcb0yl.cloudfront.net`, run from one laptop in India. The script plays two independent clients, each with its own key: a host as Black, a guest as White.
  - It checks that nothing happens before the join, the join and its retry, a rejected second guest, a rejected keyless read, and a rejected out-of-turn seat.
  - It then plays 6 alternating moves, each side learning of the other's move from the status route, followed by a resignation, polled game-over detection and record export from both seats.
  - Finally, a fresh invitation is redeemed by 8 threads at once.
  - Separately, a Playwright run drove two independent browser contexts on the same URL.
- **Configuration:** release deployed 2026-12-20 from the uncommitted 9A working tree on top of `d4bfdea`. Gameplay function 1,024 MB arm64; join route throttled to 1 rps, burst 5.
- **Seeds:** server-chosen (cloud), not recorded.
- **Results** (`benchmarks/results/online_smoke-m9a-20261220T114951Z.json`):
  - All 15 checks passed.
  - Race outcomes: 1 × 200, 6 × `invite_used` (409), 1 × 429 (route throttle).
  - End-to-end latency over 6 samples each: status median 76 ms (max 137); full snapshot median 112 ms (max 164); action median 99 ms (max 176).
  - Browser: moves appeared on the other screen after 3,014 ms and 2,450 ms; resignation detected after 8,060 ms (polling side on its own 10 s interval); no console errors.
- **Interpretation:** the join is atomic under concurrency, and the throttle also fires as designed. How fast the other screen updates depends on the polling interval, not the server: a move takes under 0.2 s to commit, and the opponent sees it within one 2.5 s interval.
- **Limitations:**
  - One run, with small samples and one client location.
  - The 8-way race exercises the DynamoDB condition only at one moment, and one request was throttled before reaching it, so 7 requests competed rather than 8.
  - Cost per poll is estimated, not measured (DESIGN §9).

## E15. Resource scarcity under the technology tree (milestone 9B)

**Pre-registration (written before any E15 game ran, 2026-12-20 about 18:00 IST; the screen started at about 18:03).**

- **Question:** does reducing gold, iron and coal make resources meaningful choices under the technology tree (ruleset `tech-tree-1`), or does it only suppress industry and research?
- **Hypothesis:** the baseline lets gold and iron accumulate unused, because the smoke game earlier hit 120 gold by midgame even in the lean configuration. At least one leaner vector cuts reserves and makes affordability bind more often, while factories, manufacturing and research continue.
- **Fixed:**
  - map The Foundry (standard deposits);
  - rules `tech-tree-1` except the three vectors below;
  - engine and technology set identical across configurations.
- **Configurations** (gold/iron/coal; `benchmarks/trajectory.SCARCITY`):

  | Configuration | Starting stock | Passive income | Deposit yield |
  |---|---|---|---|
  | `m9-baseline` | 50/30/25 | 5/2/1 | 3/3/4 |
  | `m9-lean` (A) | 35/20/25 | 3/1/1 | 3/3/4 |
  | `m9-territorial` (B) | 35/20/25 | 2/0/1 | 4/4/4 |
  | `m9-severe` (C) | 35/20/20 | 3/1/1 | 3/3/4 |
  | `m9-industrial` (D) | 40/15/25 | 3/1/1 | 3/2/4 |
- **Screen** (distinct games only: `--no-swap`, one game per seed):
  - `greedy-winter` self-play, seeds 3000–3019 (20 games per configuration), 60-round limit;
  - `random` self-play, seeds 3100–3119 (20 games), 100-round limit, as a diagnostic only.
- **Held-out confirmation:** `boreas-persist` at `--max-nodes 300` against `greedy-winter`, seeds 4000–4007 with both colours (16 games, 8 per colour for Boreas), 60-round limit. It covers the baseline and at most two screen survivors, chosen by the largest midgame gold-plus-iron reduction. If none survive, the closest configuration runs as a diagnostic that can't be adopted.
- **Wall-clock cap:** 15 minutes in total. Anything not run within it is reported as not run.
- **Screen targets** (`greedy-winter` self-play, compared with `m9-baseline` on the same seeds; design targets, not statistical tests):
  1. **Less hoarding:** mean midgame (rounds 16–40) gold and iron reserves each at least 20% below the baseline.
  2. **Affordability binds:** the share of decisions with at least one resource-blocked opportunity rises by at least 10 percentage points. An opportunity is research with its prerequisite owned, a factory under the cap, or a kind at an idle factory.
  3. **Industry and research continue:** per player-game, factories built, manufacture orders and research actions are each at least 50% of the baseline.
  4. **No extra draws:** round-limit draws no more than 10 percentage points above the baseline.
- **Held-out targets:**
  - frozen-king endings at most 20% of games;
  - round-limit draws at most 10 percentage points above the baseline;
  - Boreas's manufacture and research at least 50% of its baseline counts;
  - every Boreas freeze is investigated.
- **Adoption:** a configuration meeting every screen and held-out target becomes a recommendation, and the owner decides. Adoption would get a new ruleset id. If none passes, the baseline stays and the reasons are reported. Held-out seeds are not used for tuning.
- **Reported:** absolute counts with denominators:
  - reserves by stage and spending by purpose;
  - resource-blocked opportunities by type;
  - deposit control by resource; factories, orders and deployments; research by tier, including thermal tier II;
  - movement coal; cold exposure and recovery; freezes by agent;
  - endings, game length and the action mix.

**Results (run 2026-12-20, 18:03–18:19 IST).** Screen 477 s plus held-out 333 s, 13.5 minutes in total, inside the 15-minute cap. Zero resource-reconciliation failures in all 236 games. Raw files: `benchmarks/results/trajectory-m9-*-m9-screen-20261220T12*.json` and `trajectory-m9-*-m9-heldout-20261220T12*.json`. Summaries: `scarcity_summary-m9-screen-20261220T124254Z.json` and `scarcity_summary-m9-heldout-20261220T125032Z.json`. All screen games are distinct, one per seed with no colour swap.

Screen, `greedy-winter` self-play (20 games, 40 player-games each). Reserves are mean midgame (rounds 16–40) per player. "Blocked decisions" means decisions with at least one resource-blocked opportunity, out of all decisions. F/M/R are factories, manufacture orders and research per player-game.

| Configuration | Endings (mate / frozen / draw) | Midgame gold / iron / coal | Blocked decisions | F / M / R | Targets 1-2-3-4 |
|---|---|---|---|---|---|
| baseline | 16 / 2 / 2 | 136.5 / 34.1 / 25.1 | 545 / 1363 (40%) | 2.62 / 5.35 / 2.12 | reference |
| lean (A) | 13 / 2 / 5 | 102.8 / 25.5 / 30.7 | 1095 / 1703 (64%) | 2.85 / 6.72 / 1.88 | ✓ ✓ ✓ ✗ (draws +15 pp) |
| territorial (B) | 14 / 3 / 3 | 94.5 / 32.0 / 33.7 | 993 / 1814 (55%) | 2.48 / 5.75 / 2.10 | ✗ (iron −6%) ✓ ✓ ✓ |
| severe (C) | 12 / 4 / 4 | 105.8 / 25.4 / 23.3 | 794 / 1716 (46%) | 2.73 / 5.92 / 2.27 | ✓ ✗ (+6 pp) ✓ ✓ |
| industrial (D) | 8 / 2 / 10 | 112.4 / 16.9 / 33.9 | 1365 / 2085 (65%) | 3.60 / 9.20 / 2.40 | ✗ (gold −18%) ✓ ✓ ✗ (draws +40 pp) |

- **Random self-play (diagnostic, 20 games each):** frozen-king endings 11–15 of 20 in every configuration, including the baseline (11/20). Random play wastes coal regardless of economy, so it doesn't separate the configurations.
- **Resource-blocked opportunities in the screen:** mostly manufacturing (iron) and research (gold). Baseline: 915 of 3715 manufacture opportunities and 380 of 7958 research opportunities blocked. Lean: 1821 of 4685 and 1926 of 10105. Factory construction was almost never blocked by gold (5 of 1124 in the baseline): the factory cap, not gold, limits factories.

Held-out diagnostic, `boreas-persist` (300 nodes) against `greedy-winter`, seeds 4000–4007 with both colours (16 games). Lean and territorial were picked after the screen, as the two configurations meeting 3 of 4 targets with the largest midgame gold-plus-iron reduction; that tie-break was set after seeing the screen. Boreas's figures cover its 16 player-games.

| Configuration | Endings (mate / frozen / draw) | Boreas wins | Boreas midgame gold / iron / coal | Boreas F / M / R (tier II) | Freezes Boreas / greedy |
|---|---|---|---|---|---|
| baseline | 14 / 0 / 2 | 13 | 157.5 / 35.0 / 34.4 | 3.19 / 4.81 / 0.81 (0.25) | 0 / 0 |
| lean | 12 / 2 / 2 | 11 | 107.3 / 25.6 / 31.8 | 2.88 / 6.56 / 0.75 (0.12) | 2 / 0 |
| territorial | 15 / 1 / 0 | 14 | 94.7 / 27.8 / 34.5 | 2.00 / 5.12 / 1.00 (0.25) | 0 / 1 |

- **Boreas freezes (lean, investigated from the saved summaries):** both as Black, late in long games (round 49, seed 4000; round 56, seed 4006). Heating took 127 and 149 coal; Boreas rebuilt factories 4 times; there was one warned decision and 2 cold turns before each freeze.
  - Lean keeps the baseline coal vector (25 / 1 / 4), so these freezes come from longer games (40.9 rounds against 34.5) combined with Boreas's short look-ahead on coal, a known engine limitation (E11). The configuration doesn't starve coal.
  - Full trajectories weren't kept (`--keep 0`).
- **Thermal tier II and coal:** few non-random players bought a thermal tier II (baseline: 5 of 40 greedy, 5 of 32 held-out players), and their endgame coal was mixed (greedy 1.5, held-out 11.1, against 27.5 and 39.1 for non-owners).
  - In random play, owners ended with more coal (baseline 71.6 against 47.7). Ownership is self-selected, so this is no evidence either way that thermal tier II trivializes coal under competent play.
- **Research by tier:** research isn't pruned, but Boreas researches little: 0.81 per player-game in the baseline, including 0.25 tier II, against 2.25 for greedy. Possibly undervalued; not changed in this milestone.

**Interpretation:**
- **Gold:** it is the hoarded resource. Every configuration still holds 95–157 gold at midgame, because gold has few sinks: at most 2 factories, which the cap rather than gold limits, and a few research purchases. Cutting gold income lowers the pile but rarely makes gold bind. A better lever would be more gold sinks; that is a design question, not tested here.
- **Iron:** scarcity does bind on manufacturing, more blocked orders in every leaner configuration, without reducing how many orders are placed.
- **Territorial (B):** the most promising, with zero Boreas freezes, no draws and the largest gold reduction on held-out seeds. It failed the pre-registered iron-hoarding target on the screen (iron −6%, not −20%).
- **Lean (A):** failed the draw target on the screen, and Boreas froze twice held out.

**Adoption outcome:** no configuration met every pre-registered screen target, so none is adopted. The default economy stays the baseline (`tech-tree-1`). If the owner wants a scarcer economy anyway, territorial is the strongest candidate on this evidence. It would need its own ruleset id and a further, separately pre-registered confirmation.

**Limitations:**
- 20 distinct games per screen row and 16 held-out games per configuration: differences of a few games are within noise.
- Greedy and random are weak proxies for people.
- One map (The Foundry) and one engine budget (300 nodes); no contrasting-map diagnostic was run, for lack of time.
- Resource-blocked opportunities are an upper bound: king safety and site availability aren't checked.
- The held-out tie-break was chosen after the screen.

## E16. Reserved concurrency after the quota increase (milestone 10B)

**Question:** after AWS raised the account's Lambda concurrency quota from 10 to 1,000 in ap-south-1, can each workload function get its own reservation without changing gameplay, code or admission? Under the E13 saturation workload, does anything change measurably?

**Pre-registration status (deviation):** the protocol, the matched workload and the cost estimate (about $0.02; the owner approved the deployment before 00:35 UTC) were set before the runs. The hypotheses and acceptance criteria below were written up only after the runs, from that plan, so **they are not pre-registered**.

**Hypotheses:**
- H1: the update changes only `ReservedConcurrentExecutions` on the four functions. Code, memory, timeouts, slots, pacing, route throttles, the table, buckets, API and distribution are untouched, and games open before the update continue after it.
- H2: under the matched E13 admission workload, success counts, search latency and depth are unchanged within run-to-run noise. Application admission, not the reservations, is the binding limit at 2 + 1 searches.
- H3: a burst can reach the AI functions' Lambda ceilings. A Lambda throttle then shows as a bare 503, and a rejected request leaves the game unchanged.

**Acceptance criteria:**
- reservations read back as 20/8/3/2, with 967 unreserved;
- code SHA256 unchanged;
- 0 function errors;
- every human action succeeds in both runs;
- rejected requests never advance a revision;
- the pre-update games reopen at their saved revision and continue.

**Method and configuration:**
- **Deployment:** ap-south-1, release `41e936e-dirty` (the milestone 9B code; unchanged by this update). Slots 2 interactive and 1 spectator, spectator pause 5 s, route throttles as in ARCHITECTURE §2.
- **Quota:** 1,000 (Service Quotas `L-B99A9384` and `GetAccountSettings`, 2026-12-21 00:29 UTC). There were no reservations before the update.
- **Update:**
  - The change set `m10b-reserved-concurrency` was built from the deployed template, so the code artifacts were reused.
  - The parameters were `ReservedConcurrency=Enabled`, gameplay 20, interactive AI 8, spectator AI 3, sweep 2, with all other parameters kept at their previous values.
  - The change set was inspected before execution, and executed 00:35:10–00:35:19 UTC.
- **Matched runs:** `python -m benchmarks.cloud_e2e --base https://dq5zk8dlcb0yl.cloudfront.net --phases admission --admission-s 45 --quota 1000 --reserved …`, labels `m10b-baseline` (00:33:16 UTC) and `m10b-after` (00:36:22 UTC).
  - The workload is E13's, unchanged: 4 clients in General versus games, 3 in Marshal spectate games and 1 local human every 0.5 s, for 45 s.
  - Server seeds, so positions differ between runs.
- **Continuity:** before the update, one game per mode (versus Recruit, local, spectate Recruit, online with a joined guest) was created and advanced to revision 2. After the update each game was reopened and advanced once, then resigned, and its record and text record were fetched (both seats for online).
- **Burst:** 12 simultaneous same-revision requests on one new game, through CloudFront with the game's own key, run once for `ai-move` (versus, Commander) and once for `spectate-move` (Commander), at 00:37:30 UTC.
- **Telemetry:** CloudWatch `AWS/Lambda` 1-minute metrics per function, plus Logs Insights over the functions' `search` lines per run window.
- **Probe scripts:** `continuity.py`, `burst.py` and `telemetry.py` are kept locally in `.cloud-build/rollback-m10b/` (git-ignored), not in `benchmarks/`.

**Files** (`benchmarks/results/`):
- `cloud_config-m10b-20261221T004027Z.json`: quota, reservations, code hashes and the change set (sanitized).
  - `…003845Z` is a failed attempt, kept: the script keyed every function as "foundry", so only one survived.
- `cloud_e2e-m10b-baseline-20261221T003407Z.json` and `cloud_e2e-m10b-after-20261221T003712Z.json`: the matched admission runs.
- `cloud_continuity-m10b-20261221T003608Z.json`: continuity across the update.
- `cloud_burst-m10b-20261221T003731Z.json`: the bursts.
- `cloud_telemetry-m10b-20261221T004123Z.json`: Logs Insights search statistics. Its metric bins are 2-minute windows, and the after-run's window includes the burst minute.
- `cloud_telemetry-m10b-per-minute-20261221T004155Z.json`: per-minute Lambda metrics, keyed by IST minute; use these for attribution.

**Results:**
- **Configuration (H1):**
  - `GetFunctionConcurrency` returned gameplay 20, interactive AI 8, spectator AI 3 and sweep 2, with 967 unreserved of 1,000.
  - All four functions keep code SHA256 `jhz9mwII…` and `LastModified` 2026-12-20T12:51Z. Memory, timeouts and the slot and pause variables are unchanged.
  - Stack events show only the four functions updated. The change set listed the API, the schedule rule and its permission only as references to function ARNs, which did not change.
  - Health still reports `41e936e-dirty`.
- **Continuity (H1):** 12 of 13 checks passed. All four games reopened at revision 2 and advanced to 3 after the update; records were readable from both online seats.
  - The failed check was the probe's error: resigning a spectated game returns 409 `not_your_turn` by design (`api/controller.py`, "only a human player can resign"). The spectated game's records were still served.
- **Matched admission runs (H2):** one run each, different positions.

  | Client | Baseline (no reservations) | After (20/8/3/2) |
  | --- | --- | --- |
  | Interactive, 4 clients | 85 requests: 42 × 200, 42 × 503 `busy`, 1 × 429 (route throttle) | 83 requests: 42 × 200, 41 × 503 `busy` |
  | Interactive success latency, median / p95 / max | 2.08 / 2.13 / 2.56 s | 2.09 / 2.13 / 2.14 s |
  | Spectator, 3 clients | 31 requests: 8 × 200, 16 × 503 `busy`, 7 × 429 | 32 requests: 11 × 200, 11 × 503 `busy`, 10 × 429 |
  | Spectator success latency, median / p95 | 3.09 / 3.12 s | 3.12 / 3.14 s |
  | Local human, 1 client | 76 × 200; median 78 ms, p95 125 ms, max 130 ms | 74 × 200; median 116 ms, p95 132 ms, max 234 ms |
  | General searches (Logs Insights) | 42; mean depth 4.17; median 1,516 nodes; 0 fallbacks | 42; mean depth 4.29; median 1,516 nodes; 0 fallbacks |
  | Marshal spectator searches | 8; depth 5.0; median 1,900 nodes | 11; depth 4.91; median 1,917 nodes |
  | Peak concurrency in the run's minute: gameplay / interactive / spectator | 7 / 4 / 3 | 7 / 4 / 3 |
  | Lambda errors / throttles | 0 / 0 | 0 / 0 |
- **Burst (H3):** 12 simultaneous same-revision requests per game.
  - **`ai-move`:** 1 × 200, 4 × 503 `busy`, 5 × 409 `stale` and 2 × 429 from the route throttle. The revision went from 0 to 1.
    - In that minute the interactive function peaked at 8 concurrent executions, its reservation, with 0 throttles.
  - **`spectate-move`:** 1 × 200, 2 × 503 `busy`, 8 × 429 from the route throttle, and 1 bare 503 with no application code and no `Retry-After`, answered in 42 ms. The revision went from 0 to 1.
    - CloudWatch recorded **1 throttle** on the spectator function in that minute (peak 3, its reservation), and no other throttle in the window. The bare 503 is therefore a Lambda reservation throttle surfaced by API Gateway.
  - Rejected requests changed nothing: each game advanced exactly once.
- **Cost:** about 440 GB-s over about 650 Lambda invocations, plus their API Gateway and DynamoDB requests: roughly $0.01 at list prices. This is an estimate from invocation counts, not a bill.

**Interpretation:**
- **H1 holds.** The reservations are configured as approved and nothing else changed. The guarantee rests on this configuration evidence, not on a load test: each function now has its executions set aside. No other function in the account can take them, and none of these functions can exceed them.
- **H2 holds within the noise of single runs.** Admission, not the Lambda configuration, limits searches: 42 General searches in 45 s in both runs, the same median nodes, and similar depth. The human median rose from 78 to 116 ms while p95 barely moved. The gameplay function peaked at 7 of 20 with 0 throttles, and reserved concurrency neither queues nor slows requests, so the reservation cannot explain that rise. It is most likely internet-path or warm-instance variance; it was not investigated. Reservations bring **no speedup**, and none is claimed.
- **H3 holds.** The burst reached both AI ceilings: interactive at exactly 8 without throttling, and spectator past 3 with one throttle. The throttled request never ran. The frontend treats a bare 503 or 429 as `busy` and retries after 2 s, bounded at 12 tries (`frontend/src/api.ts`). A player therefore sees the same behaviour as an admission rejection.
- **Spectator headroom is thin.** Without reservations, the E13 workload already peaked at 3 spectator executions, equal to the new reservation. A small burst crossed it. This is acceptable because the frontend handles the throttle, but if production shows spectator throttles, raising `SpectatorAiReserved` to 4–6 is a free parameter change. It was not changed here: the owner approved 20/8/3/2.
- **What changed in practice:**
  - The quota increase removed E13's shared 10-execution ceiling, where peak use was 7 of 10.
  - The reservations then cap this stack at 33 executions and guarantee each workload its share.
  - Search capacity is unchanged at 2 + 1 slots. Raising it is a separate owner decision.

**Limitations:**
- **Samples:** one 45 s run per condition, from one client in India, with different positions in each run. These are matched-workload observations, not a causal comparison.
- **Metric timing:** CloudWatch metrics are 1-minute bins, and the after-run's last minute contains the burst. Attribution uses the per-minute file.
- **Shared dependencies:** API Gateway route throttles admitted only about 4 of 12 simultaneous spectate requests and about 10 of 12 `ai-move` requests. They, not the reservations, shape most bursts. DynamoDB on demand and API Gateway are shared by all functions; reservations don't isolate them, and end-to-end latency is not guaranteed.
- **Not tested:**
  - the gameplay reservation of 20 at its ceiling, which would need about 20 simultaneous gameplay requests beyond the route throttles;
  - the sweep at its ceiling;
  - the 1,000-unit account quota, deliberately never approached;
  - longer runs, other client locations, and cold-start separation.

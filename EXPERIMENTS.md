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

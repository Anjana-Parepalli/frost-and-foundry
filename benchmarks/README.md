# Benchmarks and experiments

Every script here is a module. Run it from the repository root with `.venv/bin/python -m benchmarks.<script> --help`. Each experiment's question, method, seeds, results and limitations are in [`EXPERIMENTS.md`](../EXPERIMENTS.md) under its E-number.

## Results

`results/` holds the raw machine-readable output of every recorded run. Files are named `<kind>-<label>-<UTC timestamp>.json` and are never overwritten (`records.write_result`). Each file starts with run metadata: commit, Python version, platform and arguments. The in-game Engine lab reads its charts directly from these files.

## Scripts

| Script | What it does | Experiments |
|---|---|---|
| `records.py` | Shared helpers: run metadata and non-overwriting result files | all |
| `match.py` | Paired-seed matches between random, greedy and the original Boreas | E4, E5 |
| `factory_cap.py` | Factory-cap comparison under a uniform random policy | E1 |
| `transitions.py` | Fixed workload for rule-transition throughput | E2 |
| `search_budget.py` | Search depth and nodes reached per time budget | E3 |
| `trajectory.py` | Per-decision trajectories with full resource accounting, for any two agents and economy variant | E6–E11, E15 |
| `compare.py` | Head-to-head summary of one two-agent trajectory file (`--save` writes it to results) | – |
| `analyze_trajectories.py` | Aggregates trajectory files by variant, agent and colour | E7 |
| `coal_flow.py` | Analytic coal income and spending per turn from the rules | E7 |
| `weather_models.py` | Boreas weather models compared at one budget | E10 |
| `difficulty_depth.py` | Depth, work and latency of each difficulty level | E10 |
| `economy_screen.py` | Fuel, cold-exposure and ending summary of the milestone 7 economy runs | E11 |
| `cloud_capacity.py` | Workload measurements for cloud capacity planning | E12 |
| `capacity_model.py` | Capacity model for hypothetical cloud load scenarios | E12 |
| `cloud_e2e.py` | Bounded end-to-end measurements of the deployed service | E13 |
| `online_smoke.py` | Smoke and concurrency check of online duels on the public URL | E14 |
| `scarcity_summary.py` | Pre-registered target table for the resource-scarcity runs | E15 |

`cloud_e2e.py` and `online_smoke.py` send real requests to the deployed game, and `cloud_e2e.py --phases faults` writes to the live table. Run them only against your own deployment.

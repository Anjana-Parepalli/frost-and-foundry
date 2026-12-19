"""Depth, work and latency of each difficulty on fixed positions (experiment E10).

Usage: python -m benchmarks.difficulty_depth

Runs the difficulty engine (improved search, weather assumed to hold) at each difficulty's wall-clock budget, one position at
a time in a single process, on the 10 positions of ``tests/baseline_positions.py``.
"""

from __future__ import annotations

import statistics
from dataclasses import asdict, replace

from api.controller import DIFFICULTIES
from benchmarks.records import run_metadata, write_result
from engine.presets import DIFFICULTY_ENGINE
from engine.search import search
from tests.baseline_positions import baseline_positions


def main() -> None:
    rows = []
    positions = baseline_positions()
    for preset, spec in DIFFICULTIES.items():
        config = replace(DIFFICULTY_ENGINE, time_budget_s=spec["time_budget_s"], max_nodes=None)
        for name, state in positions:
            r = search(state, config)
            rows.append({"preset": preset, "position": name, "active": state.active.name,
                         "completed_depth": r.completed_depth, "nodes": r.nodes,
                         "chance_outcomes": r.chance_outcomes, "elapsed_s": round(r.elapsed_s, 4),
                         "timed_out": r.timed_out, "fallback": r.fallback})
        mine = [x for x in rows if x["preset"] == preset]
        print(f"{preset:10} budget {spec['time_budget_s']}s: depth mean {statistics.mean(x['completed_depth'] for x in mine):.1f} "
              f"min {min(x['completed_depth'] for x in mine)} max {max(x['completed_depth'] for x in mine)}; "
              f"nodes mean {statistics.mean(x['nodes'] for x in mine):.0f}; "
              f"latency max {max(x['elapsed_s'] for x in mine):.3f}s")
    print("wrote", write_result("difficulty_depth", {
        "experiment": "E10", "metadata": run_metadata(),
        "engine": asdict(replace(DIFFICULTY_ENGINE, time_budget_s=None)), "difficulties": DIFFICULTIES, "rows": rows,
    }))


if __name__ == "__main__":
    main()

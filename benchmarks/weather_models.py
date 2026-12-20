"""Each weather model on fixed and weather-sensitive positions at one budget (experiment E10).

Usage: python -m benchmarks.weather_models [--budget 1.0]

Runs one position at a time in a single process. Weather-sensitive positions are
taken from the tactical regression tests, with the moves those tests accept.
"""

from __future__ import annotations

import argparse
from dataclasses import replace

from benchmarks.records import run_metadata, write_result
from core.config import Weather
from core.state import Move
from engine.presets import VARIANTS
from engine.search import search
from tests.baseline_positions import baseline_positions
from tests.helpers import make_state

MODELS = ("boreas", "boreas-persist", "boreas-hybrid1", "boreas-hybrid2")


def sensitive_positions():
    return [
        ("blizzard-range-mate", make_state({"g1": "K", "f6": "R", "h8": "k", "g7": "p", "h7": "p"}, weather=Weather.BLIZZARD),
         {"f6f8"}),
        ("coal-risk", make_state({"a1": "K", "d6": "N", "h8": "k", "a7": "p"}, weather=Weather.BLIZZARD,
                                 inventories=((0, 0, 0), (50, 30, 30))), {"d6e4", "d6f5"}),
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--budget", type=float, default=1.0)
    args = parser.parse_args()
    positions = [(n, s, None) for n, s in baseline_positions()] + sensitive_positions()
    rows = []
    for kind in MODELS:
        config = replace(VARIANTS[kind], time_budget_s=args.budget, max_nodes=None)
        for name, state, accepted in positions:
            r = search(state, config)
            uci = r.action.uci() if isinstance(r.action, Move) else type(r.action).__name__
            rows.append({"engine": kind, "position": name, "active": state.active.name, "action": uci,
                         "correct": None if accepted is None else uci in accepted,
                         "completed_depth": r.completed_depth, "nodes": r.nodes,
                         "chance_outcomes": r.chance_outcomes, "elapsed_s": round(r.elapsed_s, 4), "fallback": r.fallback})
        mine = [x for x in rows if x["engine"] == kind]
        ordinary = [x for x in mine if x["correct"] is None]
        print(f"{kind:15} depth mean {sum(x['completed_depth'] for x in ordinary) / len(ordinary):.2f} "
              f"chance {sum(x['chance_outcomes'] for x in ordinary) / len(ordinary):.0f} "
              f"sensitive correct {[x['position'] + ':' + str(x['correct']) for x in mine if x['correct'] is not None]} "
              f"max latency {max(x['elapsed_s'] for x in mine):.3f}s")
    print("wrote", write_result("weather_models", {
        "experiment": "E10-weather-models", "metadata": run_metadata(), "budget_s": args.budget, "rows": rows,
    }))


if __name__ == "__main__":
    main()

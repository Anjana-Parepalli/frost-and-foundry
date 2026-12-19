"""Fixed workload for transition throughput (before/after optimization).

Usage: python -m benchmarks.transitions [--label NAME] [--save]

Workload 1: 5 seeded uniform-random games (round limit 40) through the public
validated API (legal_actions, apply_action, weather_outcomes, advance_turn).
Workload 2: GreedyAgent(seed=0) decisions on the first 30 decision states of
seeded game 0 (each decision expands every legal action and weather outcome).
"""

from __future__ import annotations

import argparse
import random
import statistics
import time

from benchmarks.records import run_metadata, write_result
from core.config import GameConfig
from core.rules import advance_turn, apply_action, initial_state, legal_actions, weather_outcomes
from engine.agents import GreedyAgent


def _sample(rng, outcomes):
    return rng.choices([w for w, _ in outcomes], [p for _, p in outcomes])[0] if outcomes else None


def random_games():
    per_ply, states = [], []
    for seed in range(5):
        rng = random.Random(seed)
        state = initial_state(GameConfig(round_limit=40))
        while state.result is None:
            if seed == 0 and len(states) < 30:
                states.append(state)
            t = time.perf_counter()
            after = apply_action(state, rng.choice(legal_actions(state)))
            state = advance_turn(after, _sample(rng, weather_outcomes(after)))
            per_ply.append(time.perf_counter() - t)
    return per_ply, states


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="current")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    per_ply, states = random_games()
    agent = GreedyAgent(seed=0)
    greedy = []
    for state in states:
        t = time.perf_counter()
        agent.choose(state)
        greedy.append(time.perf_counter() - t)
    summary = {
        "random_ply_ms_mean": statistics.mean(per_ply) * 1000,
        "random_ply_ms_p95": sorted(per_ply)[int(0.95 * len(per_ply))] * 1000,
        "random_plies": len(per_ply),
        "greedy_decision_ms_mean": statistics.mean(greedy) * 1000,
        "greedy_decision_ms_max": max(greedy) * 1000,
        "greedy_decisions": len(greedy),
    }
    print(args.label, {k: round(v, 2) for k, v in summary.items()})
    if args.save:
        print("wrote", write_result(f"transitions-{args.label}", {
            "experiment": "transition_throughput", "label": args.label,
            "metadata": run_metadata(), "summary": summary,
        }))


if __name__ == "__main__":
    main()

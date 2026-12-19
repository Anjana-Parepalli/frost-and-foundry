"""Paired fixed-seed comparison of factory caps under a uniform random policy.

Usage: python -m benchmarks.factory_cap [--seeds 20] [--round-limit 60]

The same seeds are used for every cap: agent RNG = Random(seed), weather RNG =
Random(1_000_000 + seed). Random games describe rule-level effects on the action
space and game flow only; they say nothing about human play or enjoyment.
"""

from __future__ import annotations

import argparse
import random
import statistics
import time
from collections import Counter

from benchmarks.records import run_metadata, write_result
from core.config import GameConfig
from core.rules import advance_turn, apply_action, initial_state, legal_actions, weather_outcomes
from core.state import BuildFactory, Manufacture

CAPS = (1, 2, 3, None)


def play(config: GameConfig, seed: int) -> dict:
    agent_rng, weather_rng = random.Random(seed), random.Random(1_000_000 + seed)
    state = initial_state(config)
    branching, kinds, max_factories = [], Counter(), 0
    plies = 0
    while state.result is None:
        actions = legal_actions(state)
        branching.append(len(actions))
        action = agent_rng.choice(actions)
        kinds[type(action).__name__] += 1
        after = apply_action(state, action)
        outcomes = weather_outcomes(after)
        weather = weather_rng.choices([w for w, _ in outcomes], [p for _, p in outcomes])[0] if outcomes else None
        state = advance_turn(after, weather)
        plies += 1
        for owner in {f.owner for f in state.factories}:
            max_factories = max(max_factories, sum(f.owner is owner for f in state.factories))
    return {
        "seed": seed,
        "plies": plies,
        "completed_rounds": state.completed_rounds,
        "result": state.result.reason.name,
        "winner": state.result.winner.name if state.result.winner else None,
        "branching_mean": statistics.mean(branching),
        "branching_max": max(branching),
        "actions": dict(kinds),
        "max_factories_one_player": max_factories,
        "final_factories": len(state.factories),
    }


def summarize(games: list[dict]) -> dict:
    total = Counter()
    for g in games:
        total.update(g["actions"])
    n_actions = sum(total.values())
    return {
        "games": len(games),
        "branching_mean": statistics.mean(g["branching_mean"] for g in games),
        "branching_max": max(g["branching_max"] for g in games),
        "action_share": {k: total[k] / n_actions for k in ("Move", "BuildFactory", "Manufacture")},
        "max_factories_one_player_mean": statistics.mean(g["max_factories_one_player"] for g in games),
        "max_factories_one_player_max": max(g["max_factories_one_player"] for g in games),
        "final_factories_mean": statistics.mean(g["final_factories"] for g in games),
        "results": dict(Counter(g["result"] for g in games)),
        "plies_mean": statistics.mean(g["plies"] for g in games),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--round-limit", type=int, default=60)
    args = parser.parse_args()
    seeds = list(range(args.seeds))
    started = time.perf_counter()
    runs = {}
    for cap in CAPS:
        config = GameConfig(round_limit=args.round_limit, max_factories_per_player=cap)
        games = [play(config, seed) for seed in seeds]
        runs[str(cap)] = {"summary": summarize(games), "games": games}
        s = runs[str(cap)]["summary"]
        print(
            f"cap={cap}: branching mean {s['branching_mean']:.1f} max {s['branching_max']}, "
            f"shares {({k: round(v, 3) for k, v in s['action_share'].items()})}, "
            f"max factories mean {s['max_factories_one_player_mean']:.1f}, results {s['results']}, "
            f"plies {s['plies_mean']:.1f}"
        )
    payload = {
        "experiment": "factory_cap_random_policy",
        "metadata": run_metadata(),
        "policy": "uniform random over legal_actions",
        "seeds": seeds,
        "rng": {"agent": "Random(seed)", "weather": "Random(1_000_000 + seed)"},
        "round_limit": args.round_limit,
        "caps": [str(c) for c in CAPS],
        "elapsed_s": time.perf_counter() - started,
        "runs": runs,
    }
    print("wrote", write_result("factory_cap", payload))


if __name__ == "__main__":
    main()

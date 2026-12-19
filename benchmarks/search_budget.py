"""Search depth/nodes reached per wall-clock budget on fixed sampled positions.

Usage: python -m benchmarks.search_budget

Positions: decision states at plies 0, 10, 20, 40 and 60 of a seeded
greedy-vs-random game (seed 0, weather Random(0)), so they contain factories,
production and weather changes typical of play.
"""

from __future__ import annotations

import random
import time

from benchmarks.records import run_metadata, write_result
from core.config import GameConfig
from core.rules import advance_turn, apply_action, initial_state, weather_outcomes
from engine.agents import GreedyAgent, RandomAgent
from engine.search import SearchConfig, search

PLIES = (0, 10, 20, 40, 60)
BUDGETS = (0.25, 0.5, 1.0, 2.0)


def positions():
    agents = [GreedyAgent(0), RandomAgent(1)]
    weather_rng = random.Random(0)
    state, found = initial_state(GameConfig(round_limit=100)), {}
    for ply in range(max(PLIES) + 1):
        if ply in PLIES:
            found[ply] = state
        after = apply_action(state, agents[ply % 2].choose(state))
        outcomes = weather_outcomes(after)
        w = weather_rng.choices([x for x, _ in outcomes], [p for _, p in outcomes])[0] if outcomes else None
        state = advance_turn(after, w)
        if state.result is not None:
            break
    return found


def main() -> None:
    rows = []
    for ply, state in positions().items():
        for budget in BUDGETS:
            r = search(state, SearchConfig(time_budget_s=budget))
            rows.append({
                "ply": ply, "budget_s": budget, "legal_actions": r.legal_actions,
                "factories": len(state.factories), "weather": state.weather.name,
                "completed_depth": r.completed_depth, "nodes": r.nodes, "evaluations": r.evaluations,
                "chance_outcomes": r.chance_outcomes, "elapsed_s": r.elapsed_s, "fallback": r.fallback,
            })
            print(rows[-1])
    print("wrote", write_result("search_budget", {
        "experiment": "search_budget", "metadata": run_metadata(),
        "search_config": SearchConfig(), "rows": rows,
    }))


if __name__ == "__main__":
    main()

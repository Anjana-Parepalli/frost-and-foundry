"""Seeded decision states shared by the frozen-baseline engine test and its capture script."""

import random

from core.rules import apply_action, advance_turn, initial_state, is_round_boundary, weather_outcomes
from engine.agents import GreedyAgent, RandomAgent

SAMPLE_PLIES = (0, 7, 15, 24, 33, 45)


def baseline_positions():
    """Decision states from two seeded greedy-vs-random games (pure functions of the seeds)."""
    positions = []
    for game_seed in (3, 11):
        weather_rng = random.Random(1000 + game_seed)
        agents = (GreedyAgent(seed=2 * game_seed), RandomAgent(seed=2 * game_seed + 1))
        state = initial_state()
        ply = 0
        while state.result is None and ply <= max(SAMPLE_PLIES):
            if ply in SAMPLE_PLIES:
                positions.append((f"g{game_seed}p{ply}", state))
            action = agents[state.active.value].choose(state)
            after = apply_action(state, action)
            weather = None
            if is_round_boundary(after):
                outcomes = weather_outcomes(after)
                weather = weather_rng.choices([w for w, _ in outcomes], [p for _, p in outcomes])[0]
            state = advance_turn(after, weather)
            ply += 1
    return positions

"""Agents: seeded random, greedy one-step expected evaluation, and Boreas (search).

Every agent exposes ``choose(state) -> Action`` for a nonterminal decision state
and records diagnostics for the last decision in ``last_info``.
"""

from __future__ import annotations

import random

from core.board import Player
from core.rules import advance_turn, apply_trusted_action, legal_actions, weather_outcomes
from core.state import Action, GameState
from engine.evaluation import DEFAULT_WEIGHTS, EvalWeights, evaluate
from engine.search import SearchConfig, search


def _require_decision(state: GameState) -> list[Action]:
    if state.result is not None:
        raise ValueError("cannot choose an action in a terminal state")
    return legal_actions(state)


class RandomAgent:
    name = "random"

    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)
        self.last_info: dict = {}

    def choose(self, state: GameState) -> Action:
        actions = _require_decision(state)
        self.last_info = {"candidates": len(actions)}
        return self.rng.choice(actions)


def expected_after_action(state: GameState, action: Action, player: Player, weights: EvalWeights) -> float:
    """Expected evaluation of the next decision state(s) after a legal ``action``."""
    after = apply_trusted_action(state, action)
    outcomes = weather_outcomes(after) or [(None, 1.0)]
    return sum(p * evaluate(advance_turn(after, w), player, weights) for w, p in outcomes)


class GreedyAgent:
    """Maximizes the expected evaluation one action ahead (no opponent reply)."""

    name = "greedy"

    def __init__(self, seed: int = 0, weights: EvalWeights = DEFAULT_WEIGHTS):
        self.rng = random.Random(seed)
        self.weights = weights
        self.last_info: dict = {}

    def choose(self, state: GameState) -> Action:
        actions = _require_decision(state)
        player = state.active
        scored = [(expected_after_action(state, a, player, self.weights), a) for a in actions]
        best = max(value for value, _ in scored)
        ties = [a for value, a in scored if value == best]
        self.last_info = {"candidates": len(actions), "value": best}
        return self.rng.choice(ties)


class BoreasAgent:
    """Iterative-deepening expectiminimax within a configurable budget."""

    name = "boreas"

    def __init__(self, config: SearchConfig = SearchConfig()):
        self.config = config
        self.last_info: dict = {}

    def choose(self, state: GameState) -> Action:
        result = search(state, self.config)
        self.last_info = {k: v for k, v in vars(result).items() if k != "action"}
        return result.action

"""Optimized paths must match the straightforward authoritative definitions."""

import random

import pytest

from core.board import NUM_SQUARES, Player
from core.config import GameConfig, Weather
from core.movement import is_attacked, piece_attacks
from core.rules import (
    IllegalActionError,
    _has_legal_action,
    _legal_actions,
    advance_turn,
    apply_action,
    apply_trusted_action,
    initial_state,
    legal_actions,
    weather_outcomes,
)
from tests.helpers import make_state


def sampled_states():
    states = []
    for seed in range(4):
        rng = random.Random(seed)
        weather = random.Random(100 + seed)
        state = initial_state(GameConfig(round_limit=25))
        while state.result is None:
            states.append(state)
            after = apply_action(state, rng.choice(legal_actions(state)))
            outcomes = weather_outcomes(after)
            w = weather.choices([x for x, _ in outcomes], [p for _, p in outcomes])[0] if outcomes else None
            state = advance_turn(after, w)
    return states


STATES = sampled_states()
SPECIAL = [
    make_state({"a8": "k", "b6": "Q", "h1": "K"}, active=Player.BLACK),  # stalemate
    make_state({"h1": "K", "g2": "q", "f3": "p", "a8": "k"}),  # checkmate
    make_state({"a1": "R", "h1": "K", "h8": "k"}, weather=Weather.BLIZZARD),
]


def test_prefiltered_is_attacked_matches_brute_force():
    for state in STATES[::5] + SPECIAL:
        for player in Player:
            attacked = set()
            for sq, _ in state.pieces(player):
                attacked |= piece_attacks(state, sq)
            for target in range(NUM_SQUARES):
                assert is_attacked(state, target, player) == (target in attacked)


def test_has_legal_action_matches_full_generation():
    for state in STATES + SPECIAL:
        assert _has_legal_action(state) == bool(_legal_actions(state))


def test_trusted_application_equals_validated_application():
    for state in STATES[::7]:
        for action in legal_actions(state):
            trusted = apply_trusted_action(state, action)
            assert trusted == apply_action(state, action)
            outcomes = weather_outcomes(trusted) or [(None, 1.0)]
            for w, _ in outcomes:
                assert advance_turn(trusted, w) == advance_turn(apply_action(state, action), w)


def test_trusted_application_keeps_branches_isolated():
    parent = STATES[10]
    snapshot = (parent.board, parent.inventories, parent.factories)
    children = [apply_trusted_action(parent, a) for a in legal_actions(parent)]
    assert (parent.board, parent.inventories, parent.factories) == snapshot
    assert len({(c.board, c.inventories, c.factories) for c in children}) == len(children)


def test_trusted_application_refuses_terminal_states():
    state = initial_state(GameConfig(round_limit=0))
    assert state.result is not None
    with pytest.raises(IllegalActionError):
        apply_trusted_action(state, legal_actions(initial_state())[0])

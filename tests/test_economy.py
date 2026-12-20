import pytest

from core.board import Player, Resource, parse_square
from core.economy import add, can_afford, controlled_squares, spend, territorial_income, turn_income
from core.rules import apply_action, initial_state
from core.state import Move
from tests.helpers import make_state, play
from dataclasses import replace  # noqa: E402
from functools import partial  # noqa: E402

from core.config import LEGACY_CONFIG  # noqa: E402

# This module's expectations were written for the rules before the winter economy
# (milestone 7); they are pinned to LEGACY_CONFIG so they keep testing those exact
# values. The current rules are covered in tests/test_winter_economy.py.
make_state = partial(make_state, config=LEGACY_CONFIG)


sq = parse_square
W, B = Player.WHITE, Player.BLACK


def test_inventory_arithmetic_never_goes_negative():
    assert add((1, 2, 3), (4, 0, 1)) == (5, 2, 4)
    assert can_afford((25, 0, 0), (25, 0, 0)) and not can_afford((24, 99, 99), (25, 0, 0))
    assert spend((30, 5, 1), (25, 5, 0)) == (5, 0, 1)
    with pytest.raises(ValueError):
        spend((24, 0, 0), (25, 0, 0))
    with pytest.raises(ValueError):
        spend((30, 0, 0), (-1, 0, 0))
    with pytest.raises(ValueError):
        add((0, 0, 0), (0, -1, 0))


def test_neutral_deposit_yields_nothing():
    state = make_state({"a1": "K", "h8": "k"})
    assert territorial_income(state, W) == (0, 0, 0)
    assert turn_income(state, W) == (5, 2, 2)


def test_contested_deposit_tie_yields_nothing_and_majority_controls():
    tied = make_state({"b4": "P", "b6": "b", "a1": "K", "h8": "k"})  # both attack c5 (gold)
    assert territorial_income(tied, W) == (0, 0, 0)
    assert territorial_income(tied, B) == (0, 0, 0)
    majority = make_state({"b4": "P", "d4": "P", "b6": "b", "a1": "K", "h8": "k"})
    assert sq("c5") in controlled_squares(majority, W)
    assert territorial_income(majority, W) == (3, 0, 0)
    assert territorial_income(majority, B) == (0, 0, 0)


def test_each_deposit_type_yields_its_configured_amount():
    # Queen on d4 reaches c5 (gold), c3 (iron), f6 (iron), f4 (gold), g7... and b6 (coal).
    state = make_state({"d4": "Q", "a1": "K", "h8": "k"})
    assert territorial_income(state, W) == (6, 6, 4)


def test_initial_territory_and_income_on_turn_start_only():
    state = initial_state(LEGACY_CONFIG)
    assert territorial_income(state, W) == (0, 3, 4)  # c3 iron, g3 coal
    black = play(state, ["e2e4"])
    assert black.inventories[W.value] == state.inventories[W.value]  # no income on opponent's turn
    assert black.inventories[B.value] == (55, 35, 35)  # f6 iron, b6 coal, minus king heating


@pytest.mark.parametrize(
    "victim, reward", [("p", 1), ("n", 3), ("b", 3), ("r", 5), ("q", 9)]
)
def test_capture_rewards_gold_to_capturer(victim, reward):
    state = make_state({"d1": "R", "d5": victim, "a1": "K", "h8": "k"})
    after = apply_action(state, Move.from_uci("d1d5"))
    assert after.inventories[W.value] == (50 + reward, 30, 30)
    assert after.inventories[B.value] == (50, 30, 30)
    quiet = apply_action(state, Move.from_uci("d1d4"))
    assert quiet.inventories == state.inventories

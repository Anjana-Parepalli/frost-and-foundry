import random
from types import MappingProxyType

import pytest

from core.board import NUM_SQUARES, PieceType, Player, parse_square
from core.config import GameConfig, Weather
from core.rules import (
    advance_turn,
    apply_action,
    initial_state,
    is_in_check,
    legal_actions,
    weather_outcomes,
)
from core.state import BuildFactory, Factory, Manufacture, Move, ProductionOrder, TerminalReason
from tests.helpers import make_state
from dataclasses import replace  # noqa: E402
from functools import partial  # noqa: E402

from core.config import LEGACY_CONFIG  # noqa: E402

# This module's expectations were written for the rules before the winter economy
# (milestone 7); they are pinned to LEGACY_CONFIG so they keep testing those exact
# values. The current rules are covered in tests/test_winter_economy.py.
make_state = partial(make_state, config=LEGACY_CONFIG)


sq = parse_square
W, B = Player.WHITE, Player.BLACK
CLEAR, SNOW, BLIZZARD = Weather.CLEAR, Weather.SNOWFALL, Weather.BLIZZARD
N = PieceType.KNIGHT


def black_to_white(state, weather, move="h8g8"):
    """Black plays ``move``; advance into White's automatic phase with ``weather``."""
    return advance_turn(apply_action(state, Move.from_uci(move)), weather)


# --- weather model ----------------------------------------------------------------


@pytest.mark.parametrize(
    "current, expected",
    [
        (CLEAR, [(CLEAR, 0.75), (SNOW, 0.25)]),
        (SNOW, [(CLEAR, 0.20), (SNOW, 0.55), (BLIZZARD, 0.25)]),
        (BLIZZARD, [(SNOW, 0.35), (BLIZZARD, 0.65)]),
    ],
)
def test_weather_outcomes_follow_transition_table(current, expected):
    post_black = make_state({"a1": "K", "h8": "k"}, active=B, weather=current)
    outcomes = weather_outcomes(post_black)
    assert outcomes == expected
    assert sum(p for _, p in outcomes) == pytest.approx(1.0)
    assert weather_outcomes(make_state({"a1": "K", "h8": "k"}, weather=current)) == []


@pytest.mark.parametrize("current, impossible", [(CLEAR, BLIZZARD), (BLIZZARD, CLEAR)])
def test_impossible_weather_transitions_rejected(current, impossible):
    state = make_state({"a1": "K", "h8": "k"}, active=B, weather=current)
    after = apply_action(state, Move.from_uci("h8g8"))
    with pytest.raises(ValueError):
        advance_turn(after, impossible)
    for weather, _ in weather_outcomes(after):
        assert advance_turn(after, weather).weather is weather


def test_invalid_transition_table_rejected():
    bad = MappingProxyType({w: MappingProxyType({CLEAR: 0.5, SNOW: 0.4, BLIZZARD: 0.0}) for w in Weather})
    with pytest.raises(ValueError):
        replace(LEGACY_CONFIG, weather_transitions=bad)


# --- king heating and factory coal ---------------------------------------------------


@pytest.mark.parametrize("weather, upkeep", [(CLEAR, 1), (SNOW, 2), (BLIZZARD, 3)])
def test_king_heating_cost_by_weather(weather, upkeep):
    state = make_state({"a1": "K", "h8": "k"}, active=B, weather=weather)
    white = black_to_white(state, weather)
    assert white.inventories[W.value] == (55, 32, 32 - upkeep)
    assert white.result is None


def test_king_freezes_when_heating_unaffordable_after_income():
    poor = ((50, 30, 0), (50, 30, 30))
    state = make_state({"a1": "K", "h8": "k"}, active=B, weather=BLIZZARD, inventories=poor)
    frozen = black_to_white(state, BLIZZARD)  # 0 + 2 income < 3 upkeep
    assert frozen.result.reason is TerminalReason.KING_FROZEN and frozen.result.winner is B
    assert frozen.inventories[W.value][2] == 2  # no partial payment, never negative
    assert legal_actions(frozen) == []
    survives = black_to_white(state, SNOW)  # 0 + 2 income == 2 upkeep
    assert survives.result is None and survives.inventories[W.value][2] == 0


def test_king_freezing_takes_priority_over_checkmate():
    # Rook c3-c1 mates even with Blizzard range 2; with no coal the king also freezes.
    # (No coal deposit is controlled by White here.)
    pieces = {"a1": "K", "a2": "P", "b2": "P", "c3": "r", "h8": "k"}
    rich = make_state(pieces, active=B, weather=BLIZZARD)
    assert advance_turn(apply_action(rich, Move.from_uci("c3c1")), BLIZZARD).result.reason is (
        TerminalReason.CHECKMATE
    )
    poor = make_state(pieces, active=B, weather=BLIZZARD, inventories=((50, 30, 0), (50, 30, 30)))
    result = advance_turn(apply_action(poor, Move.from_uci("c3c1")), BLIZZARD).result
    assert result.reason is TerminalReason.KING_FROZEN and result.winner is B


def test_king_heating_paid_before_factory_production():
    # 0 coal + 2 income: Snowfall king upkeep (2) is paid, the factory (2) is paused.
    state = make_state(
        {"a1": "K", "h8": "k"},
        active=B,
        weather=SNOW,
        inventories=((50, 30, 0), (50, 30, 30)),
        factories=(Factory(sq("e3"), W, sq("e4"), ProductionOrder(N, 1)),),
    )
    white = black_to_white(state, SNOW)
    assert white.result is None and white.inventories[W.value][2] == 0
    assert white.factory_at(sq("e3")).order == ProductionOrder(N, 1)  # interrupted
    assert white.piece_at(sq("e4")) is None


def test_coal_scarcity_resolved_in_square_order_and_production_resumes():
    # 1 coal + 2 income - 1 king (Clear) = 2 coal: enough for two of three factories.
    factories = (
        Factory(sq("g3"), W, sq("g4"), ProductionOrder(N, 2)),
        Factory(sq("c3"), W, sq("c4"), ProductionOrder(N, 2)),
        Factory(sq("e3"), W, sq("e4"), ProductionOrder(N, 2)),
    )
    state = make_state(
        {"a1": "K", "h8": "k"}, active=B, inventories=((50, 30, 1), (50, 30, 30)), factories=factories
    )
    white = black_to_white(state, CLEAR)
    remaining = {f.square: f.order.remaining for f in white.factories}
    assert remaining == {sq("c3"): 1, sq("e3"): 1, sq("g3"): 2}
    assert white.inventories[W.value][2] == 0


def test_completed_order_waiting_for_deployment_costs_no_coal():
    state = make_state(
        {"e4": "n", "a1": "K", "h8": "k"},
        active=B,
        factories=(Factory(sq("e3"), W, sq("e4"), ProductionOrder(N, 0)),),
    )
    white = black_to_white(state, CLEAR)
    assert white.inventories[W.value] == (55, 32, 31)  # only king heating


# --- weather and king safety ---------------------------------------------------------


def test_weather_change_creates_checkmate_after_automatic_phase():
    # In Snowfall the a1 rook reaches only e1; in Clear it reaches h1 (7 squares).
    pieces = {"h1": "K", "g2": "P", "h2": "P", "a4": "r", "a8": "k"}
    state = make_state(pieces, active=B, weather=SNOW)
    after = apply_action(state, Move.from_uci("a4a1"))
    assert not is_in_check(after, W)
    stays = advance_turn(after, SNOW)
    assert stays.result is None and not is_in_check(stays, W)
    clears = advance_turn(after, CLEAR)
    assert clears.result.reason is TerminalReason.CHECKMATE and clears.result.winner is B


def test_weather_change_can_resolve_check_and_both_kings_can_be_attacked():
    # Clear: both kings attacked along the long a1-h1 / a8-h8 ranks. Snowfall resolves both.
    pieces = {"h1": "K", "a8": "R", "h8": "k", "a1": "r"}
    state = make_state(pieces, active=B, weather=CLEAR)
    assert is_in_check(state, W) and is_in_check(state, B)
    after = apply_action(state, Move.from_uci("h8g7"))  # Black must resolve its own check only
    assert is_in_check(after, W)
    snowy = advance_turn(after, SNOW)  # outcome never rejected because of check
    assert not is_in_check(snowy, W)
    clear = advance_turn(after, CLEAR)
    assert clear.result is None and is_in_check(clear, W)


def test_hypothetical_weather_branches_are_isolated():
    state = make_state({"a1": "K", "h8": "k"}, active=B, weather=SNOW)
    after = apply_action(state, Move.from_uci("h8g8"))
    branches = {w: advance_turn(after, w) for w, _ in weather_outcomes(after)}
    assert {w: b.weather for w, b in branches.items()} == {w: w for w in branches}
    assert after.weather is SNOW and after.active is B and after.completed_rounds == 0
    assert branches[BLIZZARD].inventories[W.value] == (55, 32, 29)
    assert branches[CLEAR].inventories[W.value] == (55, 32, 31)


# --- seeded smoke simulation ---------------------------------------------------------


def _sample(rng, outcomes):
    weathers, probs = zip(*outcomes)
    return rng.choices(weathers, probs)[0]


def test_seeded_games_with_military_and_economic_actions():
    seen = {"build": 0, "manufacture": 0, "deploy": 0, "capture": 0, "weather": set()}
    results = []
    for seed in range(6):
        rng = random.Random(seed)
        state = initial_state(replace(LEGACY_CONFIG, round_limit=40))
        while state.result is None:
            actions = legal_actions(state)
            economic = [a for a in actions if not isinstance(a, Move)]
            # Bias towards economic actions so industry is exercised.
            action = rng.choice(economic if economic and rng.random() < 0.3 else actions)
            before_pieces = sum(p is not None for p in state.board)
            after = apply_action(state, action)
            assert not is_in_check(after, state.active)
            outcomes = weather_outcomes(after)
            state = advance_turn(after, _sample(rng, outcomes) if outcomes else None)
            seen["weather"].add(state.weather)
            seen["build"] += isinstance(action, BuildFactory)
            seen["manufacture"] += isinstance(action, Manufacture)
            seen["capture"] += sum(p is not None for p in after.board) < before_pieces
            seen["deploy"] += sum(p is not None for p in state.board) > sum(p is not None for p in after.board)
            assert all(q >= 0 for inv in state.inventories for q in inv)
            assert sum(1 for p in state.board if p and p.kind is PieceType.KING) == 2
            assert len(state.board) == NUM_SQUARES
        results.append(state.result.reason)
    assert seen["build"] and seen["manufacture"] and seen["deploy"] and seen["capture"]
    assert len(seen["weather"]) >= 2
    assert all(reason is not None for reason in results)


def test_seeded_simulation_is_reproducible():
    def run(seed):
        rng = random.Random(seed)
        state = initial_state(replace(LEGACY_CONFIG, round_limit=15))
        while state.result is None:
            after = apply_action(state, rng.choice(legal_actions(state)))
            outcomes = weather_outcomes(after)
            state = advance_turn(after, _sample(rng, outcomes) if outcomes else None)
        return state

    assert run(3) == run(3)

import random
from dataclasses import replace

import pytest

from core.board import PieceType, Player, parse_square
from core.config import LEGACY_CONFIG, GameConfig, Weather
from core.rules import advance_turn, apply_action, initial_state, legal_actions, weather_outcomes
from core.state import Factory, GameResult, Move, ProductionOrder, TerminalReason
from engine.agents import GreedyAgent, RandomAgent
from engine.evaluation import DEFAULT_WEIGHTS, evaluate
from tests.helpers import make_state

sq = parse_square
W, B = Player.WHITE, Player.BLACK
BASE = {"e1": "K", "e8": "k", "a2": "P", "h7": "p"}


def sample_states(n_games=3, plies=40):
    states = []
    for seed in range(n_games):
        rng = random.Random(seed)
        state = initial_state(GameConfig(round_limit=plies // 2))
        while state.result is None:
            states.append(state)
            after = apply_action(state, rng.choice(legal_actions(state)))
            outcomes = weather_outcomes(after)
            w = rng.choices([x for x, _ in outcomes], [p for _, p in outcomes])[0] if outcomes else None
            state = advance_turn(after, w)
    return states


# --- evaluation ---------------------------------------------------------------------


def test_terminal_values_dominate_and_follow_perspective():
    state = make_state(BASE)
    won = replace(state, result=GameResult(W, TerminalReason.CHECKMATE))
    drawn = replace(state, result=GameResult(None, TerminalReason.ROUND_LIMIT))
    assert evaluate(won, W) == DEFAULT_WEIGHTS.win and evaluate(won, B) == -DEFAULT_WEIGHTS.win
    assert evaluate(drawn, W) == 0.0
    for s in sample_states():
        assert abs(evaluate(s, W)) < DEFAULT_WEIGHTS.win / 100


def test_evaluation_is_antisymmetric():
    for s in sample_states(n_games=2):
        assert evaluate(s, W) == pytest.approx(-evaluate(s, B))


def test_material_counts():
    with_queen = make_state({**BASE, "d4": "q"})
    without = make_state(BASE)
    assert evaluate(without, W) - evaluate(with_queen, W) > 7


def test_reserves_have_diminishing_returns():
    def gold(g):
        return evaluate(make_state(BASE, inventories=((g, 30, 30), (50, 30, 30))), W)

    assert gold(20) > gold(10)
    assert gold(20) - gold(10) > gold(110) - gold(100)


def test_factories_diminishing_and_production_discounted():
    def value(factories):
        return evaluate(make_state(BASE, factories=factories), W)

    f1 = Factory(sq("c3"), W, sq("c4"))
    f2 = Factory(sq("f3"), W, sq("f4"))
    assert value((f1,)) - value(()) > value((f1, f2)) - value((f1,)) > 0
    near = value((replace(f1, order=ProductionOrder(PieceType.ROOK, 1)),))
    far = value((replace(f1, order=ProductionOrder(PieceType.ROOK, 3)),))
    assert near > far > value((f1,))
    assert near < evaluate(make_state({**BASE, "c4": "R"}, factories=(f1,)), W)  # undeployed < on board


def test_deposit_control_counts():
    controlling = make_state({**BASE, "b4": "P"})  # pawn b4 attacks c5 (gold)
    not_controlling = make_state({**BASE, "b3": "P"})  # pawn b3 attacks a4, c4 (no deposit)
    assert evaluate(controlling, W) > evaluate(not_controlling, W)


def test_critical_heating_risk_strongly_penalized():
    # Legacy rules: the next unpaid heating freezes the king.
    safe = make_state(BASE, weather=Weather.BLIZZARD, config=LEGACY_CONFIG)
    cold = make_state(BASE, weather=Weather.BLIZZARD, inventories=((50, 30, 0), (50, 30, 30)), config=LEGACY_CONFIG)
    assert evaluate(safe, W) - evaluate(cold, W) > 20


# --- agents ----------------------------------------------------------------------------


@pytest.mark.parametrize("agent_cls", [RandomAgent, GreedyAgent])
def test_agents_choose_legal_actions_and_reject_terminal_states(agent_cls):
    agent = agent_cls(seed=1)
    state = initial_state(GameConfig(round_limit=4))
    while state.result is None:
        action = agent.choose(state)
        assert action in legal_actions(state)
        after = apply_action(state, action)
        state = advance_turn(after, Weather.CLEAR if weather_outcomes(after) else None)
    with pytest.raises(ValueError):
        agent.choose(state)


def test_greedy_takes_immediate_checkmate_and_free_queen():
    mate = make_state({"a1": "R", "e1": "K", "g8": "k", "f7": "p", "g7": "p", "h7": "p"})
    assert GreedyAgent().choose(mate) == Move.from_uci("a1a8")
    queen = make_state({"d1": "R", "e1": "K", "g8": "k", "d6": "q", "f7": "p", "g7": "p", "h7": "p"})
    assert GreedyAgent().choose(queen) == Move.from_uci("d1d6")


def test_agents_are_reproducible_with_seed():
    state = initial_state()
    assert RandomAgent(7).choose(state) == RandomAgent(7).choose(state)
    assert GreedyAgent(7).choose(state) == GreedyAgent(7).choose(state)

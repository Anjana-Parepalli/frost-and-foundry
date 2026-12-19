import random

import pytest

from core.board import Player
from core.config import GameConfig, Weather
from core.rules import (
    advance_turn,
    apply_action,
    initial_state,
    is_in_check,
    legal_actions,
    weather_outcomes,
)
from core.state import BuildFactory, Move
from engine.agents import BoreasAgent, RandomAgent
from engine.evaluation import DEFAULT_WEIGHTS, evaluate
from engine.search import SearchConfig, _order, search
from tests.helpers import make_state

W, B = Player.WHITE, Player.BLACK
WIN = DEFAULT_WEIGHTS.win
NO_FACTORIES = GameConfig(max_factories_per_player=0)
EXACT = dict(time_budget_s=None, selective=False)


def reference(state, depth, root, ply=0):
    """Brute-force expectiminimax through the validated public API."""
    if state.result is not None:
        v = evaluate(state, root)
        return v - ply if v > 0 else v + ply if v < 0 else v
    if depth == 0:
        return evaluate(state, root)
    values = []
    for action in legal_actions(state):
        after = apply_action(state, action)
        outcomes = weather_outcomes(after) or [(None, 1.0)]
        values.append(sum(p * reference(advance_turn(after, w), depth - 1, root, ply + 1) for w, p in outcomes))
    return max(values) if state.active is root else min(values)


@pytest.mark.parametrize(
    "pieces, active, weather",
    [
        ({"e1": "K", "a1": "R", "e8": "k", "h7": "p"}, W, Weather.CLEAR),  # MAX, MIN, chance
        ({"e1": "K", "a1": "R", "e8": "k", "h7": "p"}, B, Weather.SNOWFALL),  # chance at root's children
        ({"h1": "K", "g2": "P", "h2": "P", "a4": "r", "a8": "k"}, B, Weather.SNOWFALL),  # weather-dependent mate
    ],
)
def test_unpruned_search_matches_reference_expectiminimax(pieces, active, weather):
    state = make_state(pieces, active=active, weather=weather, config=NO_FACTORIES)
    result = search(state, SearchConfig(max_depth=2, **EXACT))
    assert result.completed_depth == 2 or abs(result.value) >= WIN / 2
    assert result.value == pytest.approx(reference(state, result.completed_depth, active))
    assert result.chance_outcomes > 0


def test_weather_dependent_mate_has_expected_value():
    # Black a4-a1 mates only if the next weather is Clear (p = 0.20 from Snowfall).
    state = make_state({"h1": "K", "g2": "P", "h2": "P", "a4": "r", "a8": "k"}, active=B,
                       weather=Weather.SNOWFALL, config=NO_FACTORIES)
    after = apply_action(state, Move.from_uci("a4a1"))
    expected = 0.2 * (WIN - 1) + sum(
        p * evaluate(advance_turn(after, w), B) for w, p in weather_outcomes(after) if w is not Weather.CLEAR
    )
    result = search(state, SearchConfig(max_depth=1, **EXACT))
    assert result.action == Move.from_uci("a4a1")
    assert result.value == pytest.approx(expected)


@pytest.mark.parametrize("selective", [True, False])
def test_finds_immediate_checkmate(selective):
    mate = make_state({"a1": "R", "e1": "K", "g8": "k", "f7": "p", "g7": "p", "h7": "p"})
    result = search(mate, SearchConfig(time_budget_s=None, max_depth=2, selective=selective))
    assert result.action == Move.from_uci("a1a8")
    assert result.value == pytest.approx(WIN - 1)


def test_perspective_for_black_root():
    mate = make_state({"a8": "r", "e8": "k", "g1": "K", "f2": "P", "g2": "P", "h2": "P"}, active=B)
    result = search(mate, SearchConfig(time_budget_s=None, max_depth=2))
    assert result.action == Move.from_uci("a8a1") and result.value > WIN / 2


def test_defends_against_mate_threat():
    # Black threatens Re8-e1#. White must make luft, guard e1 or otherwise defend.
    state = make_state(
        {"g1": "K", "f2": "P", "g2": "P", "h2": "P", "b1": "N", "e8": "r", "g8": "k", "f7": "p", "g7": "p", "h7": "p"},
        config=NO_FACTORIES,
    )
    result = search(state, SearchConfig(time_budget_s=None, max_depth=2))
    after = advance_turn(apply_action(state, result.action))
    for reply in legal_actions(after):
        nxt = advance_turn(apply_action(after, reply), Weather.CLEAR)
        assert not (nxt.result and nxt.result.winner is B), f"{result.action} allows {reply}"


def test_check_evasion_keeps_every_legal_action():
    state = make_state({"e1": "K", "a2": "R", "e8": "r", "a8": "k"})
    assert is_in_check(state, W)
    ordered = _order(state, legal_actions(state), SearchConfig(inner_width=1), 1, lambda: None)
    assert set(ordered) == set(legal_actions(state))
    assert search(state, SearchConfig(time_budget_s=0.3)).action in legal_actions(state)


def test_selective_candidates_nonempty_legal_and_limit_build_variants():
    config = SearchConfig(root_width=5, build_sites=2, deploy_variants=1)
    state = initial_state()
    ordered = _order(state, legal_actions(state), config, config.root_width, lambda: None)
    assert 0 < len(ordered) <= 5 and set(ordered) <= set(legal_actions(state))
    builds = [a for a in ordered if isinstance(a, BuildFactory)]
    assert len({a.square for a in builds}) == len(builds) <= 2
    full = _order(state, legal_actions(state), SearchConfig(selective=False), 1, lambda: None)
    assert sorted(map(repr, full)) == sorted(map(repr, legal_actions(state)))


def test_timeout_returns_legal_fallback():
    state = initial_state()
    result = search(state, SearchConfig(time_budget_s=0.0))
    assert result.fallback and result.timed_out and result.completed_depth == 0 and result.value is None
    assert result.action in legal_actions(state)
    bounded = search(state, SearchConfig(time_budget_s=0.2))
    assert bounded.action in legal_actions(state) and bounded.elapsed_s < 0.2 + 0.2


def test_fixed_work_search_is_reproducible():
    state = initial_state()
    config = SearchConfig(time_budget_s=None, max_nodes=400)
    a, b = search(state, config), search(state, config)
    assert (a.action, a.value, a.completed_depth, a.nodes, a.evaluations) == (
        b.action, b.value, b.completed_depth, b.nodes, b.evaluations
    )


def test_persist_weather_model_and_config_validation():
    state = make_state({"e1": "K", "a1": "R", "e8": "k", "h7": "p"}, active=B, weather=Weather.SNOWFALL)
    result = search(state, SearchConfig(time_budget_s=None, max_depth=2, weather_model="persist"))
    assert result.action in legal_actions(state) and result.chance_outcomes == 0
    with pytest.raises(ValueError):
        SearchConfig(weather_model="oracle")
    with pytest.raises(ValueError):
        search(initial_state(GameConfig(round_limit=0)))  # terminal state


def test_boreas_plays_complete_seeded_game_with_legal_actions():
    boreas = BoreasAgent(SearchConfig(time_budget_s=None, max_nodes=60))
    opponent = RandomAgent(seed=5)
    weather_rng = random.Random(11)
    state = initial_state(GameConfig(round_limit=6))
    while state.result is None:
        agent = boreas if state.active is W else opponent
        action = agent.choose(state)
        assert action in legal_actions(state)
        after = apply_action(state, action)
        outcomes = weather_outcomes(after)
        w = weather_rng.choices([x for x, _ in outcomes], [p for _, p in outcomes])[0] if outcomes else None
        state = advance_turn(after, w)
    assert boreas.last_info["nodes"] > 0

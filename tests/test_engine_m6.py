"""Milestone 6 engine: hybrid weather search, guards and a tactical regression suite."""

import math
import random
from dataclasses import replace

import pytest

from core.board import Player, parse_square
from core.config import DEFAULT_CONFIG, LEGACY_CONFIG, Technology, Weather, _frozen
from core.rules import advance_turn, apply_action, is_round_boundary, legal_actions
from core.state import Move, TerminalReason
from engine.presets import BASELINE, IMPROVED, VARIANTS
from engine.search import SearchConfig, _Searcher, search
from tests.baseline_positions import baseline_positions
from tests.helpers import make_state

POSITIONS = baseline_positions()
FIXED = dict(time_budget_s=None, max_nodes=250)


def signature(result):
    return (result.action, result.value, result.nodes, result.completed_depth, result.chance_outcomes,
            result.quiescence_nodes)


@pytest.mark.parametrize("engine", [BASELINE, IMPROVED], ids=["baseline", "improved"])
def test_hybrid_horizon_zero_is_persistence_and_large_horizon_is_stochastic(engine):
    colours = set()
    for name, state in POSITIONS[:8]:
        colours.add(state.active)
        persist = search(state, replace(engine, weather_model="persist", **FIXED))
        zero = search(state, replace(engine, weather_model="hybrid", weather_horizon=0, **FIXED))
        assert signature(zero) == signature(persist), name
        stochastic = search(state, replace(engine, weather_model="stochastic", **FIXED))
        full = search(state, replace(engine, weather_model="hybrid", weather_horizon=engine.max_depth, **FIXED))
        assert signature(full) == signature(stochastic), name
    assert colours == {Player.WHITE, Player.BLACK}


def test_hybrid_counts_round_boundaries_and_persists_the_hypothetical_weather():
    # Black has just moved, so ``after`` is a round boundary in Snowfall while the
    # search root was in Clear: beyond the horizon the *current* weather persists.
    root = make_state({"e1": "K", "e8": "k", "a2": "P"}, weather=Weather.CLEAR)
    after = make_state({"e1": "K", "e8": "k", "a3": "P"}, active=Player.BLACK, weather=Weather.SNOWFALL)
    after = apply_action(after, Move.from_uci("e8d8"))
    assert is_round_boundary(after)
    searcher = _Searcher(root, replace(IMPROVED, weather_model="hybrid", weather_horizon=1), 0.0)
    assert len(searcher.outcomes(after, 0)) == 3  # first boundary on the path: enumerated
    assert searcher.outcomes(after, 1) == [(Weather.SNOWFALL, 1.0)]  # beyond: persists, not the root's Clear
    mid_round = apply_action(root, Move.from_uci("a2a3"))
    assert searcher.outcomes(mid_round, 5) == [(None, 1.0)]  # not a boundary: no weather at all


def test_weather_models_that_persist_reject_tables_without_self_transitions():
    table = dict(DEFAULT_CONFIG.weather_transitions)
    table[Weather.CLEAR] = _frozen({Weather.CLEAR: 0.0, Weather.SNOWFALL: 1.0, Weather.BLIZZARD: 0.0})
    config = replace(DEFAULT_CONFIG, weather_transitions=_frozen(table))
    state = make_state({"e1": "K", "e8": "k", "a2": "P"}, config=config)
    # Capture extension also persists the weather, so it is refused here too.
    for engine in (replace(IMPROVED, weather_model="hybrid"), replace(BASELINE, weather_model="persist"),
                   VARIANTS["boreas-q"]):
        with pytest.raises(ValueError):
            search(state, replace(engine, **FIXED))
    for engine in (BASELINE, IMPROVED):  # full stochastic enumeration needs no self-transitions
        assert search(state, replace(engine, **FIXED)).action in legal_actions(state)


@pytest.mark.parametrize("kind", sorted(VARIANTS))
def test_every_variant_returns_a_legal_fallback_when_out_of_time(kind):
    state = POSITIONS[3][1]
    result = search(state, replace(VARIANTS[kind], time_budget_s=1e-6, max_nodes=None))
    assert result.fallback and result.completed_depth == 0 and result.value is None
    assert result.action in legal_actions(state)


def test_fixed_work_search_is_deterministic_and_ignores_global_randomness():
    state = POSITIONS[4][1]
    config = replace(VARIANTS["boreas-hybrid2"], **FIXED)
    random.seed(1)
    first = signature(search(state, config))
    random.seed(99)
    random.random()
    assert signature(search(state, config)) == first


def test_improved_engine_does_not_stop_early_on_an_apparent_win():
    state = make_state({"g1": "K", "a1": "R", "h8": "k", "g7": "p", "h7": "p"})
    baseline = search(state, replace(BASELINE, time_budget_s=None, max_nodes=3000))
    improved = search(state, replace(IMPROVED, time_budget_s=None, max_nodes=3000))
    assert baseline.completed_depth == 1  # stopped at the first apparently forced result
    assert improved.completed_depth > 1 and improved.action == baseline.action == Move.from_uci("a1a8")


# --- tactical regression suite (improved engine, fixed work) ----------------------------------

TACTICS = replace(IMPROVED, time_budget_s=None, max_nodes=2500)


def best(state, config=TACTICS):
    action = search(state, config).action
    assert action in legal_actions(state)
    return action


@pytest.mark.parametrize("colour", [Player.WHITE, Player.BLACK])
def test_finds_back_rank_mate_for_both_colours(colour):
    if colour is Player.WHITE:
        state, mate = make_state({"g1": "K", "a1": "R", "h8": "k", "g7": "p", "h7": "p"}), "a1a8"
    else:
        state, mate = make_state({"g8": "k", "a8": "r", "h1": "K", "g2": "P", "h2": "P"}, active=Player.BLACK), "a8a1"
    action = best(state)
    assert action == Move.from_uci(mate)
    after = apply_action(state, action)
    nxt = advance_turn(after, after.weather if is_round_boundary(after) else None)
    assert nxt.result.reason is TerminalReason.CHECKMATE


def test_respects_blizzard_range_when_looking_for_mate():
    # Range 2: Rf8 reaches g8 and h8 (mate), while a rook on a8 would not even give check.
    state = make_state({"g1": "K", "f6": "R", "h8": "k", "g7": "p", "h7": "p"}, weather=Weather.BLIZZARD)
    assert best(state) == Move.from_uci("f6f8")
    far = make_state({"g1": "K", "a6": "R", "h8": "k", "g7": "p", "h7": "p"}, weather=Weather.BLIZZARD)
    assert advance_turn(apply_action(far, Move.from_uci("a6a8"))).result is None


def test_takes_a_free_queen():
    state = make_state({"e1": "K", "e8": "k", "c3": "N", "d5": "q", "h2": "P"})
    assert best(state) == Move.from_uci("c3d5")


def test_saves_an_attacked_queen():
    state = make_state({"e1": "K", "e8": "k", "d4": "Q", "e5": "p", "a7": "p", "h2": "P"})
    assert best(state).from_sq == parse_square("d4")


def test_stops_a_back_rank_mate_threat():
    state = make_state({"g1": "K", "f2": "P", "g2": "P", "h2": "P", "a4": "R", "h8": "k", "g7": "p", "h7": "p",
                        "e8": "r"})
    after = apply_action(state, best(state))
    reply_state = advance_turn(after)
    for reply in legal_actions(reply_state):
        after_reply = apply_action(reply_state, reply)
        weather = after_reply.weather if is_round_boundary(after_reply) else None
        result = advance_turn(after_reply, weather).result
        assert result is None or result.reason is not TerminalReason.CHECKMATE, reply


def test_uses_a_mechanized_rook_diagonal_capture():
    state = make_state({"e1": "K", "e8": "k", "d4": "R", "e5": "q", "h2": "P"})
    state = replace(state, technologies=(frozenset({Technology.MECHANIZED_ROOKS}), frozenset()))
    assert best(state) == Move.from_uci("d4e5")


def test_secures_coal_when_the_king_would_otherwise_freeze():
    # Legacy rules (immediate freezing, free moves). White has no coal or gold; passive
    # income is 2 and Blizzard heating costs 3, so the king freezes next turn with
    # probability 0.65 unless White controls the g3 coal deposit by then. Only Ne4 or
    # Nf5 brings it under control.
    state = make_state({"a1": "K", "d6": "N", "h8": "k", "a7": "p"}, weather=Weather.BLIZZARD,
                       inventories=((0, 0, 0), (50, 30, 30)), config=LEGACY_CONFIG)
    action = best(state)
    assert action in (Move.from_uci("d6e4"), Move.from_uci("d6f5"))
    reply = advance_turn(apply_action(state, action))
    after = apply_action(reply, Move.from_uci("a7a6"))
    for weather in (Weather.SNOWFALL, Weather.BLIZZARD):
        assert advance_turn(after, weather).result is None


def test_chance_node_is_the_probability_weighted_value_of_its_outcomes():
    # Black's move ends the round: the chance node must average the exact value of
    # each weather outcome, each searched with a full window.
    state = make_state({"e1": "K", "a1": "R", "e8": "k", "h7": "p"}, active=Player.BLACK, weather=Weather.SNOWFALL)
    after = apply_action(state, Move.from_uci("h7h6"))
    assert is_round_boundary(after)
    config = replace(IMPROVED, time_budget_s=None, max_nodes=None)
    searcher = _Searcher(state, config, 0.0)
    value = searcher.chance(after, 1, -math.inf, math.inf, 1)
    outcomes = searcher.outcomes(after, 0)
    assert len(outcomes) == 3 and math.isclose(sum(p for _, p in outcomes), 1.0)
    expected = sum(
        p * _Searcher(state, config, 0.0).decision(advance_turn(after, w), 1, -math.inf, math.inf, 1)
        for w, p in outcomes
    )
    assert math.isclose(value, expected)
    # A narrow window at the chance node must not change the expectation.
    assert math.isclose(_Searcher(state, config, 0.0).chance(after, 1, value - 0.01, value + 0.01, 1), value)


# --- benchmark accounting and rule variants ----------------------------------------------------


def test_trajectory_reconciles_every_resource_flow():
    from benchmarks.trajectory import play

    game = play(("greedy", "random", 3, "baseline", 20, None, None, True))
    assert game["reconciliation_failures"] == 0
    assert game["plies"] > 0 and game["trajectory"]


@pytest.mark.parametrize("variant", ["start-coal-15", "passive-coal-1", "blizzard-king-4", "coal-yield-3", "lean-coal"])
def test_coal_variants_change_only_their_named_parameters(variant):
    from dataclasses import fields

    from benchmarks.trajectory import COAL_VARIANTS

    changed = {f.name for f in fields(LEGACY_CONFIG)
               if getattr(COAL_VARIANTS[variant], f.name) != getattr(LEGACY_CONFIG, f.name)}
    expected = {
        "start-coal-15": {"initial_stock"}, "passive-coal-1": {"passive_income"},
        "blizzard-king-4": {"king_upkeep"}, "coal-yield-3": {"deposit_yield"},
        "lean-coal": {"passive_income", "deposit_yield"},
    }[variant]
    assert changed == expected
    assert COAL_VARIANTS["baseline"] == LEGACY_CONFIG

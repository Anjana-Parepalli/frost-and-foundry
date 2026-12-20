"""The winter economy (milestone 7): movement fuel, cold exposure and their invariants.

Attacks are geometry and ignore fuel; only voluntary movement must be affordable.
"""

from dataclasses import replace

import pytest

from core.board import PieceType, Player, Resource, parse_square
from core.config import DEFAULT_CONFIG, LEGACY_CONFIG, WINTER_ECONOMY_1, Technology, Weather
from core.economy import movement_cost, territorial_income
from core.movement import attack_map
from core.rules import (
    IllegalActionError,
    advance_turn,
    apply_action,
    apply_trusted_action,
    initial_state,
    is_in_check,
    legal_actions,
    terminal_result,
    unaffordable_moves,
)
from core.state import Factory, Move, ProductionOrder, Research, TerminalReason
from tests.helpers import legal_moves, make_state, ucis

W, B = Player.WHITE, Player.BLACK
COAL = Resource.COAL.value
P, N, BI, R, Q, K = (PieceType.PAWN, PieceType.KNIGHT, PieceType.BISHOP, PieceType.ROOK, PieceType.QUEEN,
                     PieceType.KING)
mv = Move.from_uci


def sq(name):
    return parse_square(name)


def coal(state, player=W):
    return state.inventories[player.value][COAL]


def stock(c, gold=50, iron=30):
    return (gold, iron, c)


def exposed(state, white=0, black=0):
    return replace(state, exposure=(white, black))


SPEC = {P: (0, 1, 1), N: (1, 1, 2), BI: (1, 1, 2), R: (1, 2, 3), Q: (2, 3, 4), K: (0, 0, 0)}
WEATHERS = (Weather.CLEAR, Weather.SNOWFALL, Weather.BLIZZARD)
SAMPLE_MOVE = {P: ("P", "d4d5"), N: ("N", "d4e6"), BI: ("B", "d4e5"), R: ("R", "d4d5"), Q: ("Q", "d4d5"), K: (None, "a1b1")}


# --- rules parameters ------------------------------------------------------------------


def test_candidate_economy_and_legacy_configuration():
    c = DEFAULT_CONFIG
    assert c.initial_stock[COAL] == 25 and c.passive_income[COAL] == 1 and c.deposit_yield[Resource.COAL] == 4
    assert dict(c.king_upkeep) == {Weather.CLEAR: 2, Weather.SNOWFALL: 3, Weather.BLIZZARD: 4}
    assert c.exposure_threshold == 3
    # Unchanged parameters.
    assert c.initial_stock[:2] == (50, 30) and c.passive_income[:2] == (5, 2)
    assert dict(c.factory_upkeep) == {Weather.CLEAR: 1, Weather.SNOWFALL: 2, Weather.BLIZZARD: 3}
    assert c.max_factories_per_player == 2
    legacy = LEGACY_CONFIG
    assert legacy.initial_stock == (50, 30, 30) and legacy.passive_income == (5, 2, 2)
    assert dict(legacy.king_upkeep) == {Weather.CLEAR: 1, Weather.SNOWFALL: 2, Weather.BLIZZARD: 3}
    assert legacy.exposure_threshold == 1
    assert all(cost == 0 for row in legacy.movement_cost.values() for cost in row.values())
    m7 = WINTER_ECONOMY_1
    assert replace(legacy, ruleset=m7.ruleset, initial_stock=m7.initial_stock, passive_income=m7.passive_income,
                   king_upkeep=m7.king_upkeep, exposure_threshold=3, movement_cost=m7.movement_cost) == m7
    # The technology tree (tech-tree-1) changes only research: same economy as winter-economy-1.
    assert replace(m7, ruleset=c.ruleset, research_cost=c.research_cost,
                   research_prerequisites=c.research_prerequisites) == c


def test_invalid_exposure_threshold_and_movement_table_are_rejected():
    with pytest.raises(ValueError):
        replace(DEFAULT_CONFIG, exposure_threshold=0)
    with pytest.raises(ValueError):
        replace(DEFAULT_CONFIG, movement_cost={k: v for k, v in DEFAULT_CONFIG.movement_cost.items() if k is not K})


# --- movement costs --------------------------------------------------------------------


@pytest.mark.parametrize("weather", WEATHERS, ids=lambda w: w.value)
@pytest.mark.parametrize("kind", list(SPEC), ids=lambda k: k.name.lower())
def test_movement_cost_by_piece_and_weather(kind, weather):
    symbol, uci = SAMPLE_MOVE[kind]
    pieces = {"a1": "K", "h8": "k"} | ({"d4": symbol} if symbol else {})
    state = make_state(pieces, weather=weather)
    move = mv(uci)
    assert move in legal_actions(state)
    expected = SPEC[kind][WEATHERS.index(weather)]
    assert movement_cost(state, move) == (0, 0, expected)
    after = apply_action(state, move)
    assert coal(after) == coal(state) - expected


def test_cost_does_not_depend_on_distance():
    state = make_state({"d1": "R", "a1": "K", "h8": "k"})
    assert movement_cost(state, mv("d1d2")) == movement_cost(state, mv("d1d7")) == (0, 0, 1)


def test_zero_cost_moves_need_no_coal():
    state = make_state({"a1": "K", "e2": "P", "h8": "k"}, inventories=(stock(0), stock(30)))
    assert {"a1a2", "a1b1", "e2e3"} <= ucis(legal_moves(state))  # clear-weather pawns and kings move free
    assert coal(apply_action(state, mv("e2e3"))) == 0


def test_capture_pays_the_same_cost_plus_the_reward():
    state = make_state({"d1": "R", "d5": "n", "a1": "K", "h8": "k"}, weather=Weather.SNOWFALL,
                       inventories=(stock(5), stock(30)))
    after = apply_action(state, mv("d1d5"))
    assert after.inventories[W.value] == (53, 30, 3)  # 2 coal for the rook, 3 gold for the knight
    assert after.inventories[B.value] == stock(30)


def test_promotion_pays_the_pawn_cost():
    state = make_state({"b7": "P", "a1": "K", "h8": "k"}, weather=Weather.SNOWFALL, inventories=(stock(1), stock(30)))
    after = apply_action(state, Move(sq("b7"), sq("b8"), Q))
    assert coal(after) == 0 and after.piece_at(sq("b8")).kind is Q
    broke = replace(state, inventories=(stock(0), stock(30)))
    assert not legal_moves(broke) or all(m.from_sq != sq("b7") for m in legal_moves(broke))
    assert Move(sq("b7"), sq("b8"), Q) in unaffordable_moves(broke)


def test_upgraded_movement_pays_the_piece_cost():
    state = make_state({"d4": "R", "a1": "K", "h8": "k"}, inventories=(stock(1), stock(30)))
    state = replace(state, technologies=(frozenset({Technology.MECHANIZED_ROOKS}), frozenset()))
    diagonal = mv("d4e5")
    assert diagonal in legal_actions(state)
    assert movement_cost(state, diagonal) == (0, 0, 1) and coal(apply_action(state, diagonal)) == 0


def test_deployment_is_not_movement():
    state = make_state({"a1": "K", "h8": "k"}, active=B, weather=Weather.BLIZZARD, inventories=(stock(10), stock(30)),
                       factories=(Factory(sq("e3"), W, sq("e4"), ProductionOrder(Q, 0)),))
    nxt = advance_turn(apply_action(state, mv("h8g8")), Weather.BLIZZARD)
    assert nxt.piece_at(sq("e4")).kind is Q
    assert coal(nxt) == 10 + 1 - 4  # passive income minus Blizzard heating; nothing for the deployment


# --- affordability ---------------------------------------------------------------------


def test_exact_affordability_boundary():
    rich = make_state({"d4": "Q", "a1": "K", "h8": "k"}, weather=Weather.BLIZZARD, inventories=(stock(4), stock(30)))
    assert mv("d4d5") in legal_actions(rich)
    assert coal(apply_action(rich, mv("d4d5"))) == 0  # never negative
    poor = replace(rich, inventories=(stock(3), stock(30)))
    assert all(m.from_sq != sq("d4") for m in legal_moves(poor))
    assert mv("d4d5") in unaffordable_moves(poor)
    assert all(m.from_sq == sq("d4") for m in unaffordable_moves(poor))


def test_unaffordable_move_is_rejected_without_changing_state():
    build = lambda: make_state({"d4": "Q", "a1": "K", "h8": "k"}, weather=Weather.BLIZZARD,  # noqa: E731
                               inventories=(stock(3), stock(30)))
    state = build()
    with pytest.raises(IllegalActionError):
        apply_action(state, mv("d4d5"))
    assert state == build()


def test_validated_and_trusted_paths_charge_exactly_once():
    state = make_state({"d4": "Q", "a1": "K", "h8": "k"}, weather=Weather.SNOWFALL, inventories=(stock(5), stock(30)))
    validated = apply_action(state, mv("d4d6"))
    trusted = apply_trusted_action(state, mv("d4d6"))
    assert validated == trusted and coal(validated) == 2
    nxt = advance_turn(validated)  # Black's turn start does not touch White's coal
    assert coal(nxt) == 2


def test_unaffordable_moves_respect_king_safety():
    # The pinned rook could only move along the pin; none of its moves are affordable.
    state = make_state({"e1": "K", "e2": "R", "e8": "r", "h8": "k"}, inventories=(stock(0), stock(30)))
    lacking = unaffordable_moves(state)
    assert lacking and all(m.from_sq == sq("e2") and m.to_sq in {sq(s) for s in ("e3", "e4", "e5", "e6", "e7", "e8")}
                           for m in lacking)


# --- attacks ignore fuel ---------------------------------------------------------------


@pytest.mark.parametrize("weather", WEATHERS, ids=lambda w: w.value)
def test_attacks_check_and_deposit_control_ignore_coal(weather):
    pieces = {"a1": "K", "e6": "R", "c4": "N", "e8": "k", "f6": "q"}  # e6 reaches e8 even in a Blizzard
    full = make_state(pieces, weather=weather, inventories=(stock(50), stock(50)))
    empty = make_state(pieces, weather=weather, inventories=(stock(0), stock(0)))
    for player in Player:
        assert attack_map(full, player) == attack_map(empty, player)
        assert territorial_income(full, player) == territorial_income(empty, player)
    assert is_in_check(empty, B) and is_in_check(full, B)  # the unfuelled rook still gives check


# --- check, checkmate and stalemate ----------------------------------------------------

MATE_FRAME = {"a1": "K", "a2": "P", "b2": "P", "d4": "R", "h1": "r", "h8": "k"}


def test_affordable_block_is_a_legal_evasion():
    state = make_state(MATE_FRAME, inventories=(stock(1), stock(30)))
    assert is_in_check(state, W)
    assert ucis(legal_moves(state)) == {"d4d1"}
    assert terminal_result(state) is None


def test_unaffordable_evasion_is_not_legal_and_checkmates():
    state = make_state(MATE_FRAME, inventories=(stock(0), stock(30)))
    assert legal_actions(state) == []
    assert mv("d4d1") in unaffordable_moves(state)
    result = terminal_result(state)
    assert result.winner is B and result.reason is TerminalReason.CHECKMATE


def test_simultaneous_check_still_requires_an_affordable_evasion():
    # White's queen checks Black's king, but White is to move and in check itself.
    pieces = MATE_FRAME | {"c8": "Q"}
    one = make_state(pieces, inventories=(stock(1), stock(30)))
    assert is_in_check(one, W) and is_in_check(one, B)
    assert ucis(legal_moves(one)) == {"d4d1"}  # the queen's block on c1 costs 2
    two = replace(one, inventories=(stock(2), stock(30)))
    assert ucis(legal_moves(two)) == {"d4d1", "c8c1"}
    zero = replace(one, inventories=(stock(0), stock(30)))
    assert terminal_result(zero).reason is TerminalReason.CHECKMATE


STALEMATE_FRAME = {"a1": "K", "a2": "P", "b2": "P", "a3": "p", "b3": "p", "d2": "n", "h5": "R", "h8": "k"}


def test_no_affordable_action_without_check_is_stalemate():
    state = make_state(STALEMATE_FRAME, weather=Weather.SNOWFALL, inventories=((0, 0, 0), stock(30)))
    assert not is_in_check(state, W) and legal_actions(state) == []
    assert terminal_result(state).reason is TerminalReason.STALEMATE
    fuelled = replace(state, inventories=((0, 0, 1), stock(30)))
    assert ucis(legal_moves(fuelled)) == {"a2b3", "b2a3"}  # 1 coal moves a pawn in Snowfall, not the rook
    assert terminal_result(fuelled) is None


# --- heating and cold exposure ---------------------------------------------------------


def white_turn_start(state, weather):
    """Advance a Black-to-move state through a quiet king move into White's turn start."""
    move = mv("h8g8") if state.piece_at(sq("h8")) else mv("g8h8")
    return advance_turn(apply_action(state, move), weather)


def bare(white_coal, weather=Weather.SNOWFALL, **kw):
    return make_state({"a1": "K", "h8": "k"}, active=B, weather=weather, inventories=(stock(white_coal), stock(30)), **kw)


def test_unpaid_heating_raises_exposure_and_spends_nothing():
    nxt = white_turn_start(bare(1), Weather.SNOWFALL)  # 1 + 1 passive < 3
    assert nxt.result is None and nxt.exposure == (1, 0) and coal(nxt) == 2


def test_paid_heating_lowers_exposure_gradually():
    state = exposed(bare(20), white=2)
    one = white_turn_start(state, Weather.SNOWFALL)
    assert one.exposure == (1, 0) and coal(one) == 20 + 1 - 3
    two = white_turn_start(exposed(replace(one, active=B), white=1), Weather.SNOWFALL)
    assert two.exposure == (0, 0)
    three = white_turn_start(replace(two, active=B), Weather.SNOWFALL)
    assert three.exposure == (0, 0)  # never below zero


def test_exposure_threshold_freezes_the_king():
    nxt = white_turn_start(exposed(bare(0), white=2), Weather.SNOWFALL)
    assert nxt.result.winner is B and nxt.result.reason is TerminalReason.KING_FROZEN
    assert nxt.exposure == (3, 0)


def test_freezing_takes_priority_over_checkmate():
    # White is checkmated by the rooks, and its king also freezes.
    state = make_state({"a1": "K", "h2": "r", "g1": "r", "h8": "k"}, active=B, inventories=(stock(0), stock(30)))
    nxt = advance_turn(apply_action(exposed(state, white=2), mv("h8g8")), Weather.CLEAR)
    assert nxt.result.reason is TerminalReason.KING_FROZEN


def test_threshold_is_configurable():
    config = replace(DEFAULT_CONFIG, exposure_threshold=1)
    nxt = white_turn_start(bare(0, config=config), Weather.SNOWFALL)
    assert nxt.result.reason is TerminalReason.KING_FROZEN


def test_unpaid_heating_holds_unfinished_orders_but_deploys_finished_ones():
    factories = (Factory(sq("c3"), W, sq("c4"), ProductionOrder(N, 0)), Factory(sq("e3"), W, sq("e4"), ProductionOrder(N, 2)))
    nxt = white_turn_start(bare(1, factories=factories), Weather.SNOWFALL)  # 2 coal: heating 3 unpaid
    assert nxt.exposure == (1, 0)
    assert nxt.factory_at(sq("e3")).order.remaining == 2  # held: the 2 coal stay for the king
    assert coal(nxt) == 2
    assert nxt.piece_at(sq("c4")).kind is N and nxt.factory_at(sq("c3")).order is None


def test_heating_is_paid_before_production():
    factory = (Factory(sq("e3"), W, sq("e4"), ProductionOrder(N, 2)),)
    nxt = white_turn_start(bare(2, factories=factory), Weather.SNOWFALL)  # 3 coal: heating only
    assert nxt.exposure == (0, 0) and coal(nxt) == 0
    assert nxt.factory_at(sq("e3")).order.remaining == 2  # paused: nothing left


def test_royal_insulation_reduces_heating_under_exposure_rules():
    state = bare(1)
    insulated = replace(state, technologies=(frozenset({Technology.ROYAL_INSULATION}), frozenset()))
    assert white_turn_start(state, Weather.SNOWFALL).exposure == (1, 0)
    warm = white_turn_start(insulated, Weather.SNOWFALL)  # 2 coal pays the reduced 2
    assert warm.exposure == (0, 0) and coal(warm) == 0


def test_legacy_rules_keep_free_movement_and_immediate_freezing():
    queen = make_state({"d4": "Q", "a1": "K", "h8": "k"}, weather=Weather.BLIZZARD, inventories=(stock(0), stock(30)),
                       config=LEGACY_CONFIG)
    assert mv("d4d5") in legal_actions(queen) and unaffordable_moves(queen) == []
    nxt = white_turn_start(bare(0, config=LEGACY_CONFIG), Weather.BLIZZARD)  # 0 + 2 passive < 3
    assert nxt.result.reason is TerminalReason.KING_FROZEN
    start = initial_state(LEGACY_CONFIG)
    assert start.inventories == ((55, 35, 35), (50, 30, 30))


def test_research_remains_available_without_coal():
    state = make_state({"a1": "K", "h8": "k"}, inventories=((40, 0, 0), stock(30)))
    assert Research(Technology.ROYAL_INSULATION) in legal_actions(state)

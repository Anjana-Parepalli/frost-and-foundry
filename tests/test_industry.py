import pytest

from core.board import Piece, PieceType, Player, parse_square
from core.config import Weather
from core.movement import piece_attacks
from core.rules import (
    IllegalActionError,
    advance_turn,
    apply_action,
    initial_state,
    is_in_check,
    legal_actions,
    terminal_result,
)
from core.state import BuildFactory, Factory, Manufacture, Move, ProductionOrder, Research, TerminalReason
from tests.helpers import legal_moves, make_state, play
from dataclasses import replace  # noqa: E402
from functools import partial  # noqa: E402

from core.config import LEGACY_CONFIG  # noqa: E402

# This module's expectations were written for the rules before the winter economy
# (milestone 7); they are pinned to LEGACY_CONFIG so they keep testing those exact
# values. The current rules are covered in tests/test_winter_economy.py.
make_state = partial(make_state, config=LEGACY_CONFIG)


sq = parse_square
W, B = Player.WHITE, Player.BLACK
P, N, R, Q, K = PieceType.PAWN, PieceType.KNIGHT, PieceType.ROOK, PieceType.QUEEN, PieceType.KING


def build(at: str, deploy: str) -> BuildFactory:
    return BuildFactory(sq(at), sq(deploy))


def make(at: str, kind: PieceType) -> Manufacture:
    return Manufacture(sq(at), kind)


def factory(at: str, owner: Player, deploy: str, kind=None, remaining=0) -> Factory:
    order = ProductionOrder(kind, remaining) if kind else None
    return Factory(sq(at), owner, sq(deploy), order)


# --- construction ------------------------------------------------------------------


def test_build_factory_pays_gold_and_consumes_turn():
    state = initial_state(LEGACY_CONFIG)
    after = apply_action(state, build("e3", "e4"))
    assert after.inventories[W.value] == (55 - 25, 35, 35)
    assert after.factories == (Factory(sq("e3"), W, sq("e4")),)
    black = advance_turn(after)
    assert black.active is B and black.factory_at(sq("e3")) is not None


@pytest.mark.parametrize(
    "action",
    [
        build("e2", "e3"),  # occupied by a pawn
        build("e5", "e4"),  # no friendly influence
        build("e6", "e5"),  # enemy influence only
        build("e3", "e5"),  # deployment square not adjacent
        build("a3", "h4"),  # not adjacent (would wrap around the board)
        build("e3", "e3"),  # deployment square must differ from the factory
    ],
)
def test_invalid_construction_rejected(action):
    with pytest.raises(IllegalActionError):
        apply_action(initial_state(LEGACY_CONFIG), action)


def test_construction_requires_strictly_superior_influence_free_site_and_gold():
    # d4 is attacked once by each side: tie -> no construction.
    tied = make_state({"c3": "P", "c5": "p", "a1": "K", "h8": "k"})
    assert not any(isinstance(a, BuildFactory) and a.square == sq("d4") for a in legal_actions(tied))
    existing = make_state({"d2": "P", "a1": "K", "h8": "k"}, factories=(factory("e3", W, "e4"),))
    assert build("e3", "f4") not in legal_actions(existing)
    assert build("c3", "c4") in legal_actions(existing)
    poor = make_state({"d2": "P", "a1": "K", "h8": "k"}, inventories=((24, 99, 99), (50, 30, 30)))
    assert not any(isinstance(a, BuildFactory) for a in legal_actions(poor))


# --- manufacturing ------------------------------------------------------------------


def test_invalid_manufacturing_rejected():
    factories = (
        factory("e3", W, "e4"),
        factory("c3", W, "c4", N, 2),  # busy
        factory("d6", B, "d5"),  # enemy
        factory("g2", W, "g1"),  # back-rank deployment square
    )
    state = make_state({"a1": "K", "h8": "k"}, factories=factories, inventories=((50, 20, 30), (50, 30, 30)))
    legal = set(a for a in legal_actions(state) if isinstance(a, Manufacture))
    assert legal == {make("e3", P), make("e3", N), make("e3", PieceType.BISHOP), make("g2", N), make("g2", PieceType.BISHOP)}
    for bad in [make("e3", R), make("e3", Q), make("e3", K), make("c3", P), make("d6", P), make("g2", P), make("f3", P)]:
        with pytest.raises(IllegalActionError):
            apply_action(state, bad)


def test_manufacture_pays_iron_immediately():
    state = make_state({"a1": "K", "h8": "k"}, factories=(factory("e3", W, "e4"),))
    after = apply_action(state, make("e3", N))
    assert after.inventories[W.value] == (50, 15, 30)
    assert after.factory_at(sq("e3")).order == ProductionOrder(N, 2)


# --- destruction and coexistence ---------------------------------------------------------


def test_enemy_piece_landing_destroys_factory_and_order():
    state = make_state(
        {"e3": "N", "e8": "r", "a1": "K", "h8": "k"},
        active=B,
        factories=(factory("e3", W, "e4", Q, 3), factory("c3", W, "c4")),
    )
    after = apply_action(state, Move.from_uci("e8e3"))  # captures the defending knight
    assert after.factory_at(sq("e3")) is None and after.factory_at(sq("c3")) is not None
    assert after.inventories[B.value] == (53, 30, 30)  # knight capture reward, no factory refund


def test_friendly_piece_on_factory_keeps_it_and_factories_do_not_block():
    state = make_state({"e1": "R", "a1": "K", "h8": "k"}, factories=(factory("e3", W, "e4", N, 1), factory("e5", B, "e6")))
    assert {sq("e3"), sq("e5"), sq("e8")} <= piece_attacks(state, sq("e1"))
    onto_own = apply_action(state, Move.from_uci("e1e3"))
    assert onto_own.factory_at(sq("e3")) is not None
    through = apply_action(state, Move.from_uci("e1e8"))  # passes over both factories
    assert through.factory_at(sq("e5")) is not None
    onto_enemy = apply_action(state, Move.from_uci("e1e5"))
    assert onto_enemy.factory_at(sq("e5")) is None


# --- production and deployment ----------------------------------------------------------


def test_production_timing_from_order_to_deployment():
    state = play(initial_state(LEGACY_CONFIG), [build("e3", "e4"), "a7a6", make("e3", N), "a6a5"])
    assert state.factory_at(sq("e3")).order == ProductionOrder(N, 1)  # first tick this phase
    assert state.piece_at(sq("e4")) is None
    state = play(state, ["b1c3", "h7h6"])
    assert state.piece_at(sq("e4")) == Piece(W, N)
    assert state.factory_at(sq("e3")).order is None
    assert make("e3", P) in legal_actions(state)  # slot free again


def test_pawn_deploys_at_next_owner_phase_without_double_step():
    state = play(initial_state(LEGACY_CONFIG), [build("e3", "d3"), "a7a6", make("e3", P), "a6a5"])
    pawn = state.piece_at(sq("d3"))
    assert pawn == Piece(W, P) and not pawn.can_double_step
    assert {m.uci() for m in legal_moves(state) if m.from_sq == sq("d3")} == {"d3d4"}


def test_manufactured_pawn_on_second_rank_has_no_double_step():
    state = make_state({"a1": "K", "h8": "k"}, active=B, factories=(factory("e3", W, "e2", P, 1),))
    state = advance_turn(apply_action(state, Move.from_uci("h8g8")), Weather.CLEAR)
    assert state.piece_at(sq("e2")) == Piece(W, P)
    assert {m.uci() for m in legal_moves(state) if m.from_sq == sq("e2")} == {"e2e3"}


def test_blocked_deployment_waits_without_progress_then_deploys():
    state = make_state(
        {"e4": "n", "a1": "K", "h8": "k"}, active=B, factories=(factory("e3", W, "e4", N, 1),)
    )
    state = advance_turn(apply_action(state, Move.from_uci("h8g8")), Weather.CLEAR)
    assert state.factory_at(sq("e3")).order == ProductionOrder(N, 0)  # complete, waiting
    assert state.piece_at(sq("e4")) == Piece(B, N)
    assert not any(isinstance(a, Manufacture) for a in legal_actions(state))  # slot still occupied
    state = play(state, ["a1b1", "e4c5"])  # blocker leaves
    assert state.piece_at(sq("e4")) == Piece(W, N)
    assert state.factory_at(sq("e3")).order is None


def test_deployment_blocked_by_enemy_factory_and_resolved_when_cleared():
    state = make_state(
        {"a1": "K", "h8": "k", "a8": "r"},
        active=B,
        factories=(factory("e3", W, "e4", N, 0), factory("e4", B, "e5")),
    )
    state = advance_turn(apply_action(state, Move.from_uci("h8g8")), Weather.CLEAR)
    assert state.piece_at(sq("e4")) is None and state.factory_at(sq("e3")).order is not None
    # Destroy the enemy factory by moving onto it and back off.
    state = play(state, ["a1b1", "g8h8", "b1c2", "h8g8", "c2d3", "g8h8", "d3e4", "h8g8", "e4d3", "g8h8"])
    assert state.factory_at(sq("e4")) is None
    assert state.piece_at(sq("e4")) == Piece(W, N)


def test_stable_order_resolves_deployment_conflicts():
    state = make_state(
        {"a1": "K", "h8": "k"},
        active=B,
        factories=(factory("e3", W, "d4", N, 0), factory("c3", W, "d4", R, 0)),
    )
    state = advance_turn(apply_action(state, Move.from_uci("h8g8")), Weather.CLEAR)
    assert state.piece_at(sq("d4")) == Piece(W, R)  # c3 (lower square) deploys first
    assert state.factory_at(sq("e3")).order == ProductionOrder(N, 0)


# --- economic actions and king safety ---------------------------------------------------


def test_economic_actions_illegal_while_in_check():
    state = make_state({"e1": "K", "e8": "r", "d2": "P", "h8": "k"}, factories=(factory("c3", W, "c4"),))
    actions = legal_actions(state)
    assert actions and all(isinstance(a, Move) for a in actions)
    with pytest.raises(IllegalActionError):
        apply_action(state, make("c3", N))
    with pytest.raises(IllegalActionError):
        apply_action(state, build("e3", "e4"))


def test_economic_action_avoids_stalemate():
    # Black has no piece moves (king boxed in, pawn h3 blocked) but controls g2.
    pieces = {"a8": "k", "b6": "Q", "e1": "K", "h3": "p", "h2": "P"}
    state = make_state(pieces, active=B)
    actions = [a for a in legal_actions(state) if not isinstance(a, Research)]
    assert actions and all(isinstance(a, BuildFactory) and a.square == sq("g2") for a in actions)
    assert terminal_result(state) is None
    # 24 gold affords neither a factory (25) nor any technology (30 or more).
    broke = make_state(pieces, active=B, inventories=((50, 30, 30), (24, 30, 30)))
    assert terminal_result(broke).reason is TerminalReason.STALEMATE


def test_automatic_deployment_can_give_check():
    state = make_state(
        {"a1": "K", "h8": "k", "a7": "p"}, active=B, factories=(factory("f5", W, "f7", N, 1),)
    )
    state = advance_turn(apply_action(state, Move.from_uci("a7a6")), Weather.CLEAR)
    assert state.piece_at(sq("f7")) == Piece(W, N)
    black = advance_turn(apply_action(state, Move.from_uci("a1b1")))
    assert is_in_check(black, B)
    assert all(isinstance(a, Move) for a in legal_actions(black))


def test_deployment_before_terminal_evaluation_prevents_checkmate():
    pieces = {"h1": "K", "g2": "P", "h2": "P", "a7": "r", "h8": "k"}
    plain = make_state(pieces, active=B)
    mated = advance_turn(apply_action(plain, Move.from_uci("a7a1")), Weather.CLEAR)
    assert mated.result.reason is TerminalReason.CHECKMATE and mated.result.winner is B

    rescued = make_state(pieces, active=B, factories=(factory("c2", W, "c1", N, 1),))
    rescued = advance_turn(apply_action(rescued, Move.from_uci("a7a1")), Weather.CLEAR)
    assert rescued.result is None
    assert rescued.piece_at(sq("c1")) == Piece(W, N)


def test_hypothetical_economic_branches_are_isolated():
    parent = make_state({"d2": "P", "a1": "K", "h8": "k"}, factories=(factory("e3", W, "e4"),))
    a = apply_action(parent, make("e3", N))
    b = apply_action(parent, build("c3", "c4"))
    assert parent.factory_at(sq("e3")).order is None and parent.factory_at(sq("c3")) is None
    assert parent.inventories[W.value] == (50, 30, 30)
    assert a.factory_at(sq("c3")) is None and a.inventories[W.value] == (50, 15, 30)
    assert b.factory_at(sq("e3")).order is None and b.inventories[W.value] == (25, 30, 30)

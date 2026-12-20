import random
from dataclasses import replace

import pytest

from core.board import (
    Piece,
    PieceType,
    Player,
    Resource,
    parse_square,
    square_name,
    standard_map,
)
from core.config import LEGACY_CONFIG, GameConfig, Weather
from core.movement import attack_map, piece_attacks, pseudo_legal_moves
from core.rules import (
    IllegalActionError,
    advance_turn,
    apply_action,
    initial_state,
    is_in_check,
    legal_actions,
    terminal_result,
)
from core.state import Move, TerminalReason
from tests.helpers import legal_moves, make_state, play, ucis

sq = parse_square


def names(squares) -> set[str]:
    return {square_name(s) for s in squares}


# --- coordinates and initial setup -------------------------------------------------


def test_coordinate_convention():
    assert sq("a1") == 0 and sq("h1") == 7 and sq("a8") == 56 and sq("h8") == 63
    assert all(parse_square(square_name(s)) == s for s in range(64))


def test_initial_position_and_map():
    state = initial_state()
    assert state.piece_at(sq("e1")) == Piece(Player.WHITE, PieceType.KING)
    assert state.piece_at(sq("d8")) == Piece(Player.BLACK, PieceType.QUEEN)
    assert state.piece_at(sq("e2")).can_double_step
    assert state.active is Player.WHITE and state.weather is Weather.CLEAR
    assert state.result is None and state.completed_rounds == 0
    # White's first automatic phase has run: passive income (5/2/1) plus c3 (iron) and
    # g3 (coal), minus 2 coal king heating in Clear.
    assert state.inventories[Player.WHITE.value] == (55, 35, 28)
    assert state.inventories[Player.BLACK.value] == (50, 30, 25)
    assert state.exposure == (0, 0)
    legacy = initial_state(LEGACY_CONFIG)  # the rules before milestone 7
    assert legacy.inventories == ((55, 35, 35), (50, 30, 30))
    deposits = {square_name(s): t.deposit for s, t in enumerate(standard_map().tiles) if t.deposit}
    assert deposits == {
        "b6": Resource.COAL, "g3": Resource.COAL,
        "f6": Resource.IRON, "c3": Resource.IRON,
        "c5": Resource.GOLD, "f4": Resource.GOLD,
    }


def test_initial_twenty_legal_moves():
    state = initial_state()
    assert len(legal_moves(state)) == 20
    black = play(state, ["e2e4"])
    assert len(legal_moves(black)) == 20
    # Plus factory construction on each rank-3 square (6 x 8 + 2 x 5 deploy squares)
    # and every technology without a prerequisite, all affordable with the starting 50 gold.
    roots = [t for t in state.config.research_cost if t not in state.config.research_prerequisites]
    assert max(state.config.research_cost[t][0] for t in roots) <= 50
    assert len(legal_actions(state)) == 20 + 58 + len(roots)


# --- attacks and influence ----------------------------------------------------------


def test_blocked_rays_include_first_blocker():
    state = initial_state()
    assert names(piece_attacks(state, sq("a1"))) == {"a2", "b1"}
    assert names(piece_attacks(state, sq("f1"))) == {"e2", "g2"}
    open_rook = make_state({"d4": "R", "d6": "p", "f4": "P", "a1": "K", "h8": "k"})
    assert names(piece_attacks(open_rook, sq("d4"))) == {
        "d5", "d6", "d3", "d2", "d1", "c4", "b4", "a4", "e4", "f4"
    }


def test_pawn_attacks_differ_from_movement():
    state = initial_state()
    assert names(piece_attacks(state, sq("e2"))) == {"d3", "f3"}
    assert {m.uci() for m in legal_moves(state) if m.from_sq == sq("e2")} == {"e2e3", "e2e4"}
    blocked = make_state({"e4": "P", "e5": "p", "a1": "K", "h8": "k"})
    assert {m.uci() for m in legal_moves(blocked) if m.from_sq == sq("e4")} == set()
    capture = make_state({"e4": "P", "e5": "p", "d5": "n", "a1": "K", "h8": "k"})
    assert {m.uci() for m in legal_moves(capture) if m.from_sq == sq("e4")} == {"e4d5"}


def test_influence_counts_defended_friendly_squares():
    state = initial_state()
    white = attack_map(state, Player.WHITE)
    assert white[sq("e2")] == 4  # king, queen, bishop f1, knight g1
    assert white[sq("f3")] == 3  # pawns e2, g2 and knight g1
    assert white[sq("d3")] == 2  # pawns c2, e2; queen and bishop are blocked
    assert white[sq("e4")] == 0
    assert attack_map(state, Player.BLACK)[sq("f6")] == 3


def test_each_piece_counted_once_per_square():
    # Queen on d1 and rook on d2 both reach d3 only through the rook (queen blocked).
    state = make_state({"d1": "Q", "d2": "R", "a1": "K", "h8": "k"})
    white = attack_map(state, Player.WHITE)
    assert white[sq("d2")] == 1 and white[sq("d3")] == 1
    total = sum(len(piece_attacks(state, s)) for s, _ in state.pieces(Player.WHITE))
    assert sum(white) == total


def test_pinned_piece_still_attacks_but_cannot_move():
    state = make_state({"e1": "K", "e2": "N", "e8": "r", "a8": "k"})
    assert legal_moves(state) and all(m.from_sq != sq("e2") for m in legal_moves(state))
    assert any(m.from_sq == sq("e2") for m in pseudo_legal_moves(state, Player.WHITE))
    white = attack_map(state, Player.WHITE)
    assert white[sq("d4")] == 1 and white[sq("f4")] == 1
    # The pinned knight still gives check to a king on c3.
    check_state = make_state({"e1": "K", "e2": "N", "e8": "r", "c3": "k"})
    assert is_in_check(check_state, Player.BLACK)


def test_weather_limits_sliding_range():
    pieces = {"a1": "R", "h1": "K", "h8": "k"}
    clear = make_state(pieces)
    snow = make_state(pieces, weather=Weather.SNOWFALL)
    blizzard = make_state(pieces, weather=Weather.BLIZZARD)
    assert "a8" in names(piece_attacks(clear, sq("a1")))
    assert max(int(n[1]) for n in names(piece_attacks(snow, sq("a1"))) if n[0] == "a") == 5
    assert names(piece_attacks(blizzard, sq("a1"))) == {"a2", "a3", "b1", "c1"}


# --- moves and legality -------------------------------------------------------------


def test_double_step_only_for_original_pawns():
    state = initial_state()
    after = play(state, ["e2e3", "a7a6"])
    assert not after.piece_at(sq("e3")).can_double_step
    assert "e3e5" not in ucis(legal_moves(after))
    manufactured = make_state({"e2": "P", "a1": "K", "h8": "k"})
    assert ucis(m for m in legal_moves(manufactured) if m.from_sq == sq("e2")) == {"e2e3"}
    # An original pawn may not jump over, or land on, an occupied square.
    def with_original_pawn(pieces):
        st = make_state(pieces)
        board = list(st.board)
        board[sq("e2")] = Piece(Player.WHITE, PieceType.PAWN, can_double_step=True)
        return replace(st, board=tuple(board))

    far = with_original_pawn({"e4": "n", "a1": "K", "h8": "k"})
    assert ucis(m for m in legal_moves(far) if m.from_sq == sq("e2")) == {"e2e3"}
    near = with_original_pawn({"e3": "n", "a1": "K", "h8": "k"})
    assert not any(m.from_sq == sq("e2") for m in legal_moves(near))


def test_promotion_choices_and_result():
    state = make_state({"a7": "P", "b8": "n", "e1": "K", "h3": "k"})
    pawn_moves = ucis(m for m in legal_moves(state) if m.from_sq == sq("a7"))
    assert pawn_moves == {"a7a8q", "a7a8r", "a7a8b", "a7a8n", "a7b8q", "a7b8r", "a7b8b", "a7b8n"}
    after = apply_action(state, Move.from_uci("a7b8n"))
    assert after.piece_at(sq("b8")) == Piece(Player.WHITE, PieceType.KNIGHT)
    assert after.piece_at(sq("a7")) is None
    with pytest.raises(IllegalActionError):
        apply_action(state, Move.from_uci("a7a8"))  # promotion choice is mandatory


def test_check_evasion():
    state = make_state({"e1": "K", "a2": "R", "e8": "r", "a8": "k"})
    assert is_in_check(state, Player.WHITE)
    legal = ucis(legal_moves(state))
    assert legal == {"e1d1", "e1d2", "e1f1", "e1f2", "a2e2"}
    for move in legal_moves(state):
        assert not is_in_check(apply_action(state, move), Player.WHITE)


def test_king_cannot_be_captured_or_approach_king():
    # White to move with the black king attacked (reachable only through automatic events).
    state = make_state({"e1": "K", "e4": "Q", "e8": "k", "a2": "P"})
    assert is_in_check(state, Player.BLACK)
    for move in pseudo_legal_moves(state, Player.WHITE):
        assert move.to_sq != sq("e8")
    with pytest.raises(IllegalActionError):
        apply_action(state, Move.from_uci("e4e8"))
    adjacent = make_state({"e4": "K", "e6": "k"})
    assert not {"d5", "e5", "f5"} & {square_name(m.to_sq) for m in legal_moves(adjacent)}


def test_simultaneous_check_only_actor_must_be_safe():
    # Both kings attacked; White must resolve its own check only.
    state = make_state({"e1": "K", "e8": "r", "a5": "k", "h5": "R"})
    assert is_in_check(state, Player.WHITE) and is_in_check(state, Player.BLACK)
    legal = legal_moves(state)
    assert legal and all(m.from_sq == sq("e1") or m.to_sq == sq("e5") for m in legal)
    after = apply_action(state, Move.from_uci("e1d1"))
    assert is_in_check(after, Player.BLACK) and not is_in_check(after, Player.WHITE)
    # Checkmated actor loses even though the opponent's king is also attacked.
    mated = make_state({"h1": "K", "g2": "q", "f3": "p", "a5": "k", "h5": "R"})
    assert is_in_check(mated, Player.BLACK)
    assert terminal_result(mated).reason is TerminalReason.CHECKMATE
    assert terminal_result(mated).winner is Player.BLACK


def test_illegal_and_wrong_player_actions_rejected():
    state = initial_state()
    with pytest.raises(IllegalActionError):
        apply_action(state, Move.from_uci("e7e5"))  # black piece on White's turn
    with pytest.raises(IllegalActionError):
        apply_action(state, Move.from_uci("e2e5"))


# --- terminal states and the turn driver -------------------------------------------


def test_fools_mate_via_driver():
    state = play(initial_state(), ["f2f3", "e7e5", "g2g4"])
    after = apply_action(state, Move.from_uci("d8h4"))
    assert after.result is None  # terminal evaluation happens only at the decision boundary
    final = advance_turn(after, Weather.CLEAR)
    assert final.result is not None
    assert final.result.reason is TerminalReason.CHECKMATE and final.result.winner is Player.BLACK
    assert final.completed_rounds == 2 and final.active is Player.WHITE
    assert legal_actions(final) == []
    with pytest.raises(IllegalActionError):
        apply_action(final, Move.from_uci("e2e3"))


def test_stalemate():
    # Black cannot afford any technology, so it has no action of any kind.
    state = make_state({"a8": "k", "b6": "Q", "h1": "K"}, active=Player.BLACK, inventories=((50, 30, 30), (0, 30, 30)))
    assert not is_in_check(state, Player.BLACK)
    result = terminal_result(state)
    assert result.reason is TerminalReason.STALEMATE and result.winner is None


def test_round_limit_draw_has_lower_priority_than_checkmate():
    config = GameConfig(round_limit=1)
    state = play(initial_state(config), ["e2e4", "e7e5"])
    assert state.result.reason is TerminalReason.ROUND_LIMIT and state.result.winner is None
    mated = make_state({"h1": "K", "g2": "q", "f3": "p", "a8": "k"}, config=config)
    mated = replace(mated, completed_rounds=1)
    assert terminal_result(mated).reason is TerminalReason.CHECKMATE


def test_weather_outcome_only_at_round_boundaries():
    after_white = apply_action(initial_state(), Move.from_uci("e2e4"))
    with pytest.raises(ValueError):
        advance_turn(after_white, Weather.SNOWFALL)
    black = advance_turn(after_white)
    after_black = apply_action(black, Move.from_uci("e7e5"))
    with pytest.raises(ValueError):
        advance_turn(after_black)
    snowy = advance_turn(after_black, Weather.SNOWFALL)
    assert snowy.weather is Weather.SNOWFALL and snowy.completed_rounds == 1
    assert black.weather is Weather.CLEAR


# --- state isolation and smoke -----------------------------------------------------


def test_sibling_states_are_isolated():
    parent = initial_state()
    snapshot = parent.board
    a = apply_action(parent, Move.from_uci("e2e4"))
    b = apply_action(parent, Move.from_uci("d2d4"))
    assert parent.board == snapshot and parent.piece_at(sq("e2")) is not None
    assert a.piece_at(sq("e4")) is not None and a.piece_at(sq("d4")) is None
    assert b.piece_at(sq("d4")) is not None and b.piece_at(sq("e4")) is None
    assert apply_action(parent, Move.from_uci("e2e4")) == a
    with pytest.raises(TypeError):
        parent.board[0] = None  # type: ignore[index]


def test_seeded_random_game_smoke():
    rng = random.Random(1234)
    state = initial_state(GameConfig(round_limit=60))
    plies = 0
    while state.result is None:
        actions = legal_actions(state)
        after = apply_action(state, rng.choice(actions))
        outcome = Weather.CLEAR if after.active is Player.BLACK else None
        state = advance_turn(after, outcome)
        plies += 1
        kings = [p for p in state.board if p and p.kind is PieceType.KING]
        assert len(kings) == 2
        assert not is_in_check(after, after.active)
    assert state.result is not None and plies <= 120

from __future__ import annotations

from core.board import Piece, PieceType, Player, parse_square, standard_map
from core.config import DEFAULT_CONFIG, GameConfig, Weather
from core.rules import is_round_boundary, apply_action, advance_turn
from core.state import GameState, Move


def make_state(
    pieces: dict[str, str],
    active: Player = Player.WHITE,
    weather: Weather = Weather.CLEAR,
    config: GameConfig = DEFAULT_CONFIG,
) -> GameState:
    """Build a position from {"e1": "K", "e8": "k", ...} (uppercase = White).

    Pawns placed here never have the double-step right; result is not evaluated.
    """
    board: list[Piece | None] = [None] * 64
    for name, symbol in pieces.items():
        owner = Player.WHITE if symbol.isupper() else Player.BLACK
        board[parse_square(name)] = Piece(owner, PieceType(symbol.lower()))
    return GameState(
        board=tuple(board),
        board_map=standard_map(),
        config=config,
        inventories=(config.initial_stock, config.initial_stock),
        weather=weather,
        active=active,
        completed_rounds=0,
    )


def play(state: GameState, moves: list[str]) -> GameState:
    """Play UCI moves, keeping the weather unchanged at round boundaries."""
    for text in moves:
        after = apply_action(state, Move.from_uci(text))
        outcome = after.weather if is_round_boundary(after) else None
        state = advance_turn(after, outcome)
    return state


def ucis(moves) -> set[str]:
    return {m.uci() for m in moves}

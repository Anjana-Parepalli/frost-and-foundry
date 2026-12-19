from __future__ import annotations

from core.board import Piece, PieceType, Player, parse_square, standard_map
from core.config import DEFAULT_CONFIG, GameConfig, Weather
from core.rules import advance_turn, apply_action, is_round_boundary, legal_actions
from core.board import Inventory
from core.state import Action, Factory, GameState, Move


def make_state(
    pieces: dict[str, str],
    active: Player = Player.WHITE,
    weather: Weather = Weather.CLEAR,
    config: GameConfig = DEFAULT_CONFIG,
    factories: tuple[Factory, ...] = (),
    inventories: tuple[Inventory, Inventory] | None = None,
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
        inventories=inventories or (config.initial_stock, config.initial_stock),
        weather=weather,
        active=active,
        completed_rounds=0,
        factories=tuple(sorted(factories, key=lambda f: f.square)),
    )


def play(state: GameState, actions: list[str | Action]) -> GameState:
    """Play actions (UCI strings for moves), keeping the weather unchanged at round boundaries."""
    for action in actions:
        after = apply_action(state, Move.from_uci(action) if isinstance(action, str) else action)
        outcome = after.weather if is_round_boundary(after) else None
        state = advance_turn(after, outcome)
    return state


def ucis(moves) -> set[str]:
    return {m.uci() for m in moves}


def legal_moves(state: GameState) -> list[Move]:
    """Legal actions restricted to piece moves."""
    return [a for a in legal_actions(state) if isinstance(a, Move)]

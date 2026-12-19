"""Authoritative transitions: legality, voluntary actions, turn advancement and
terminal detection.

Turn pipeline: ``apply_action`` performs only the voluntary action and returns
an intermediate state (the actor is still ``active``). ``advance_turn`` then
switches player, applies the weather outcome at round boundaries, runs the
automatic phase (empty in milestone 1) and evaluates terminal conditions,
yielding the next decision state.
"""

from __future__ import annotations

from dataclasses import replace

from core.board import BoardMap, Piece, PieceType, Player, Square, standard_map
from core.config import DEFAULT_CONFIG, GameConfig, Weather
from core.movement import is_attacked, pseudo_legal_moves
from core.state import (
    Action,
    GameResult,
    GameState,
    Move,
    TerminalReason,
    standard_board,
)


class IllegalActionError(ValueError):
    pass


def find_king(state: GameState, player: Player) -> Square:
    for sq, piece in state.pieces(player):
        if piece.kind is PieceType.KING:
            return sq
    raise ValueError(f"{player.name} has no king")


def is_in_check(state: GameState, player: Player) -> bool:
    return is_attacked(state, find_king(state, player), player.opponent)


def _apply_unchecked(state: GameState, move: Move) -> GameState:
    """Apply a voluntary move without validation or turn advancement."""
    piece = state.board[move.from_sq]
    moved = Piece(piece.owner, move.promotion or piece.kind)  # clears double-step right
    board = list(state.board)
    board[move.from_sq] = None
    board[move.to_sq] = moved
    return replace(state, board=tuple(board))


def _legal_moves(state: GameState) -> list[Move]:
    # Only the acting king must be safe; the opponent's king may remain attacked.
    player = state.active
    return [
        move
        for move in pseudo_legal_moves(state, player)
        if not is_in_check(_apply_unchecked(state, move), player)
    ]


def legal_actions(state: GameState) -> list[Action]:
    if state.result is not None:
        return []
    return _legal_moves(state)


def apply_action(state: GameState, action: Action) -> GameState:
    """Validate and apply one voluntary action. Does not advance the turn."""
    if state.result is not None:
        raise IllegalActionError("the game is over")
    if action not in _legal_moves(state):
        raise IllegalActionError(f"illegal action: {action}")
    return _apply_unchecked(state, action)


def is_round_boundary(state: GameState) -> bool:
    """Whether advancing this post-action state starts a new round."""
    return state.active is Player.BLACK


def terminal_result(state: GameState) -> GameResult | None:
    """Terminal evaluation at a decision boundary, by priority."""
    if not _legal_moves(state):
        if is_in_check(state, state.active):
            return GameResult(state.active.opponent, TerminalReason.CHECKMATE)
        return GameResult(None, TerminalReason.STALEMATE)
    if state.completed_rounds >= state.config.round_limit:
        return GameResult(None, TerminalReason.ROUND_LIMIT)
    return None


def _enter_decision(state: GameState) -> GameState:
    # Automatic phase (income, upkeep, production, deployment) goes here in
    # later milestones, before terminal evaluation.
    return replace(state, result=terminal_result(state))


def advance_turn(state: GameState, weather_outcome: Weather | None = None) -> GameState:
    """Switch player and enter the next decision state.

    A weather outcome must be supplied exactly at round boundaries (after Black
    acts) and must be omitted otherwise.
    """
    if state.result is not None:
        raise IllegalActionError("the game is over")
    boundary = is_round_boundary(state)
    if boundary and weather_outcome is None:
        raise ValueError("a weather outcome is required at a round boundary")
    if not boundary and weather_outcome is not None:
        raise ValueError("weather can only change at a round boundary")
    nxt = replace(
        state,
        active=state.active.opponent,
        completed_rounds=state.completed_rounds + (1 if boundary else 0),
        weather=weather_outcome if boundary else state.weather,
    )
    return _enter_decision(nxt)


def initial_state(config: GameConfig = DEFAULT_CONFIG, board_map: BoardMap | None = None) -> GameState:
    state = GameState(
        board=standard_board(),
        board_map=board_map or standard_map(),
        config=config,
        inventories=(config.initial_stock, config.initial_stock),
        weather=Weather.CLEAR,
        active=Player.WHITE,
        completed_rounds=0,
    )
    return _enter_decision(state)


def step(state: GameState, action: Action, weather_outcome: Weather | None = None) -> GameState:
    """Alternating-turn driver: one voluntary action, then advance to the next decision."""
    return advance_turn(apply_action(state, action), weather_outcome)

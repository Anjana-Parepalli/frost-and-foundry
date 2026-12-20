"""Authoritative transitions: legality, voluntary actions, turn advancement and
terminal detection.

Turn pipeline: ``apply_action`` performs only the voluntary action and returns
an intermediate state (the actor is still ``active``). ``advance_turn`` then
switches player, applies the weather outcome at round boundaries (randomness
stays with the caller; ``weather_outcomes`` lists the possibilities), runs the
automatic phase (income, king heating, production, deployment) and evaluates
terminal conditions, yielding the next decision state.

Fuel: a piece move costs ``economy.movement_cost`` coal, checked when legal
actions are generated and paid once when the move is applied. Attacks are pure
geometry and ignore fuel: a piece that cannot afford to move still gives check,
defends squares and counts toward territorial influence.
"""

from __future__ import annotations

from dataclasses import replace

from core.board import BoardMap, Piece, PieceType, Player, Resource, Square, standard_map
from core.config import DEFAULT_CONFIG, GameConfig, Weather
from core.economy import add, can_afford, can_afford_move, collect_income, movement_cost, single, spend, with_inventory
from core.industry import (
    advance_production,
    apply_build,
    apply_manufacture,
    build_actions,
    deploy_completed,
    destroy_enemy_factory,
    manufacture_actions,
)
from core.movement import is_attacked, pseudo_legal_moves
from core.state import (
    Action,
    BuildFactory,
    GameResult,
    GameState,
    Manufacture,
    Move,
    Research,
    TerminalReason,
    standard_board,
)
from core.technology import apply_research, king_upkeep, research_actions


class IllegalActionError(ValueError):
    pass


def find_king(state: GameState, player: Player) -> Square:
    for sq, piece in state.pieces(player):
        if piece.kind is PieceType.KING:
            return sq
    raise ValueError(f"{player.name} has no king")


def is_in_check(state: GameState, player: Player) -> bool:
    return is_attacked(state, find_king(state, player), player.opponent)


def _apply_move(state: GameState, move: Move) -> GameState:
    piece = state.board[move.from_sq]
    victim = state.board[move.to_sq]
    fuel = movement_cost(state, move)  # priced on the pre-move piece and weather
    if any(fuel):
        state = with_inventory(state, piece.owner, spend(state.inventories[piece.owner.value], fuel))
    moved = Piece(piece.owner, move.promotion or piece.kind)  # clears double-step right
    board = list(state.board)
    board[move.from_sq] = None
    board[move.to_sq] = moved
    state = replace(state, board=tuple(board))
    if victim is not None:
        reward = state.config.capture_reward[victim.kind]
        state = with_inventory(state, piece.owner, add(state.inventories[piece.owner.value], reward))
    return destroy_enemy_factory(state, move.to_sq, piece.owner)


def _apply_unchecked(state: GameState, action: Action) -> GameState:
    """Apply a voluntary action without validation or turn advancement."""
    if isinstance(action, Move):
        return _apply_move(state, action)
    if isinstance(action, BuildFactory):
        return apply_build(state, action)
    if isinstance(action, Manufacture):
        return apply_manufacture(state, action)
    if isinstance(action, Research):
        return apply_research(state, action)
    raise TypeError(f"unknown action: {action!r}")


def _safe_research(state: GameState) -> list[Research]:
    # Research changes the researcher's own geometry, which could in principle
    # matter for king safety, so each one is checked on its resulting state
    # rather than assumed safe like the board-neutral economic actions.
    player = state.active
    return [a for a in research_actions(state) if not is_in_check(apply_research(state, a), player)]


def _fuelled_moves(state: GameState, player: Player) -> list[Move]:
    """Pseudo-legal moves the player can pay for; king safety not yet checked."""
    return [m for m in pseudo_legal_moves(state, player) if can_afford_move(state, m)]


def _has_legal_action(state: GameState) -> bool:
    """Same result as ``bool(_legal_actions(state))``, stopping at the first one."""
    player = state.active
    for move in _fuelled_moves(state, player):
        if not is_in_check(_apply_unchecked(state, move), player):
            return True
    if _safe_research(state):
        return True
    if is_in_check(state, player):
        return False
    return bool(manufacture_actions(state)) or bool(build_actions(state))


def _legal_actions(state: GameState) -> list[Action]:
    # Only the acting king must be safe; the opponent's king may remain attacked.
    player = state.active
    actions: list[Action] = [
        move
        for move in _fuelled_moves(state, player)
        if not is_in_check(_apply_unchecked(state, move), player)
    ]
    # Economic actions never change the board, so they leave the king safe exactly
    # when it is safe now; this avoids simulating each one.
    if not is_in_check(state, player):
        actions.extend(build_actions(state))
        actions.extend(manufacture_actions(state))
    actions.extend(_safe_research(state))
    return actions


def legal_actions(state: GameState) -> list[Action]:
    if state.result is not None:
        return []
    return _legal_actions(state)


def unaffordable_moves(state: GameState) -> list[Move]:
    """Moves that would be legal but for their fuel cost (king safety checked).

    For explanations in the interface; these are never legal actions.
    """
    if state.result is not None:
        return []
    player = state.active
    return [
        move
        for move in pseudo_legal_moves(state, player)
        if not can_afford_move(state, move)
        and not is_in_check(_apply_unchecked(_with_fuel_for(state, move), move), player)
    ]


def _with_fuel_for(state: GameState, move: Move) -> GameState:
    # Grants exactly the missing fuel so the hypothetical move can be simulated.
    player = state.active
    have = state.inventories[player.value]
    need = movement_cost(state, move)
    return with_inventory(state, player, tuple(max(h, n) for h, n in zip(have, need)))


def apply_action(state: GameState, action: Action) -> GameState:
    """Validate and apply one voluntary action. Does not advance the turn."""
    if state.result is not None:
        raise IllegalActionError("the game is over")
    if action not in _legal_actions(state):
        raise IllegalActionError(f"illegal action: {action}")
    return _apply_unchecked(state, action)


def apply_trusted_action(state: GameState, action: Action) -> GameState:
    """Apply an action taken from ``legal_actions(state)`` for this exact state.

    Skips re-validation (which regenerates every legal action) for internal
    callers such as search and agents; otherwise identical to ``apply_action``.
    Externally supplied actions must use ``apply_action``.
    """
    if state.result is not None:
        raise IllegalActionError("the game is over")
    return _apply_unchecked(state, action)


def is_round_boundary(state: GameState) -> bool:
    """Whether advancing this post-action state starts a new round."""
    return state.active is Player.BLACK


def terminal_result(state: GameState) -> GameResult | None:
    """Terminal evaluation at a decision boundary, by priority."""
    if not _has_legal_action(state):
        if is_in_check(state, state.active):
            return GameResult(state.active.opponent, TerminalReason.CHECKMATE)
        return GameResult(None, TerminalReason.STALEMATE)
    if state.completed_rounds >= state.config.round_limit:
        return GameResult(None, TerminalReason.ROUND_LIMIT)
    return None


def weather_outcomes(state: GameState) -> list[tuple[Weather, float]]:
    """Possible weather outcomes for advancing this post-action state, with their
    probabilities; empty when advancing does not start a new round."""
    if not is_round_boundary(state):
        return []
    row = state.config.weather_transitions[state.weather]
    return [(weather, p) for weather, p in row.items() if p > 0]


def _with_exposure(state: GameState, player: Player, level: int) -> GameState:
    exposure = list(state.exposure)
    exposure[player.value] = level
    return replace(state, exposure=tuple(exposure))


def _heat_king(state: GameState) -> tuple[GameState, bool]:
    """Heat the active king; returns the new state and whether heating was paid.

    Full heating is paid when affordable and lowers cold exposure by one. Otherwise
    nothing is paid and exposure rises by one; at ``exposure_threshold`` the king
    freezes and its owner loses.
    """
    player = state.active
    upkeep = single(Resource.COAL, king_upkeep(state, player))
    inventory = state.inventories[player.value]
    level = state.exposure[player.value]
    if can_afford(inventory, upkeep):
        state = with_inventory(state, player, spend(inventory, upkeep))
        return (_with_exposure(state, player, level - 1) if level else state), True
    state = _with_exposure(state, player, level + 1)
    if level + 1 >= state.config.exposure_threshold:
        state = replace(state, result=GameResult(player.opponent, TerminalReason.KING_FROZEN))
    return state, False


def _enter_decision(state: GameState, trace: list | None = None) -> GameState:
    """Run the active player's automatic phase, then evaluate terminal conditions.

    Weather has already been applied by ``advance_turn``. Order: income (from
    current influence), king heating, factory production, deployment, terminal
    evaluation. On a turn whose heating went unpaid, unfinished orders do not run:
    the remaining coal is kept for the king. Finished pieces still deploy.

    ``trace``, if given, receives ``(phase, state)`` after each phase. It only
    observes the authoritative states; it never changes the transition.
    """
    def mark(phase: str, s: GameState) -> GameState:
        if trace is not None:
            trace.append((phase, s))
        return s

    mark("start", state)
    state = mark("income", collect_income(state))
    state, heated = _heat_king(state)
    mark("heating", state)
    if state.result is not None:
        return state
    state = mark("production", advance_production(state) if heated else state)
    state = mark("deployment", deploy_completed(state))
    return replace(state, result=terminal_result(state))


def advance_turn(state: GameState, weather_outcome: Weather | None = None, trace: list | None = None) -> GameState:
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
    if boundary and weather_outcome not in dict(weather_outcomes(state)):
        raise ValueError(f"impossible weather transition: {state.weather.name} -> {weather_outcome.name}")
    nxt = replace(
        state,
        active=state.active.opponent,
        completed_rounds=state.completed_rounds + (1 if boundary else 0),
        weather=weather_outcome if boundary else state.weather,
    )
    return _enter_decision(nxt, trace)


def initial_state(
    config: GameConfig = DEFAULT_CONFIG, board_map: BoardMap | None = None, trace: list | None = None
) -> GameState:
    state = GameState(
        board=standard_board(),
        board_map=board_map or standard_map(),
        config=config,
        inventories=(config.initial_stock, config.initial_stock),
        weather=Weather.CLEAR,
        active=Player.WHITE,
        completed_rounds=0,
    )
    return _enter_decision(state, trace)


def step(state: GameState, action: Action, weather_outcome: Weather | None = None) -> GameState:
    """Alternating-turn driver: one voluntary action, then advance to the next decision."""
    return advance_turn(apply_action(state, action), weather_outcome)

"""Inventory arithmetic, territorial control and income.

All transactions go through ``add``/``spend`` so balances can never become
negative. Territorial control reuses the geometric influence from
``core.movement.attack_map``.
"""

from __future__ import annotations

from dataclasses import replace

from core.board import NUM_SQUARES, Inventory, PieceType, Player, Resource, Square
from core.config import Technology
from core.movement import attack_map, may_reach, piece_attacks
from core.state import GameState, Move

EMPTY: Inventory = (0,) * len(Resource)


def add(inventory: Inventory, amount: Inventory) -> Inventory:
    if any(q < 0 for q in amount):
        raise ValueError("income amounts must be nonnegative")
    return tuple(a + b for a, b in zip(inventory, amount))


def can_afford(inventory: Inventory, cost: Inventory) -> bool:
    return all(have >= need for have, need in zip(inventory, cost))


def spend(inventory: Inventory, cost: Inventory) -> Inventory:
    if any(q < 0 for q in cost):
        raise ValueError("costs must be nonnegative")
    if not can_afford(inventory, cost):
        raise ValueError(f"cannot afford {cost} with {inventory}")
    return tuple(a - b for a, b in zip(inventory, cost))


def single(resource: Resource, quantity: int) -> Inventory:
    amounts = [0] * len(Resource)
    amounts[resource.value] = quantity
    return tuple(amounts)


def movement_cost(state: GameState, move: Move) -> Inventory:
    """Fuel to make ``move`` in ``state``: the authoritative movement cost.

    Depends on the moving piece's type before the move (a promotion pays the pawn
    cost) and the current weather; distance, captures and upgraded movement
    patterns do not change it. Future modifiers (distance, terrain, technology)
    belong here so that callers stay unchanged.
    """
    piece = state.board[move.from_sq]
    return single(Resource.COAL, fuel_cost(state, piece.owner, piece.kind, state.weather))


def fuel_cost(state: GameState, player: Player, kind: PieceType, weather) -> int:
    """Coal for one move of a ``kind`` piece in ``weather``, after ``player``'s Fuel Efficiency.

    The discount applies only to moves whose table cost is 2 or more: tier I takes one
    coal off, tier II two, never below one. Free and one-coal moves are unchanged.
    """
    base = state.config.movement_cost[kind][weather]
    if base < 2:
        return base
    if state.has_tech(player, Technology.FUEL_EFFICIENCY_2):
        return max(1, base - 2)
    if state.has_tech(player, Technology.FUEL_EFFICIENCY):
        return base - 1
    return base


def can_afford_move(state: GameState, move: Move) -> bool:
    return can_afford(state.inventories[state.board[move.from_sq].owner.value], movement_cost(state, move))


def with_inventory(state: GameState, player: Player, inventory: Inventory) -> GameState:
    inventories = list(state.inventories)
    inventories[player.value] = inventory
    return replace(state, inventories=tuple(inventories))


def controlled_squares(state: GameState, player: Player) -> list[Square]:
    """Squares where ``player`` has strictly greater influence than the opponent."""
    mine = attack_map(state, player)
    theirs = attack_map(state, player.opponent)
    return [sq for sq in range(NUM_SQUARES) if mine[sq] > theirs[sq]]


def influence(state: GameState, player: Player, target: Square) -> int:
    """``attack_map(state, player)[target]``, computed for one square only."""
    return sum(
        1
        for sq, piece in state.pieces(player)
        if may_reach(sq, piece.kind, target) and target in piece_attacks(state, sq)
    )


def territorial_income(state: GameState, player: Player) -> Inventory:
    # Same result as checking ``controlled_squares`` against the deposits, but only
    # the deposit squares' influence is computed (income runs every turn).
    income = EMPTY
    for sq in range(NUM_SQUARES):
        deposit = state.board_map.tile(sq).deposit
        if deposit is not None and influence(state, player, sq) > influence(state, player.opponent, sq):
            income = add(income, single(deposit, state.config.deposit_yield[deposit]))
    return income


def turn_income(state: GameState, player: Player) -> Inventory:
    return add(state.config.passive_income, territorial_income(state, player))


def collect_income(state: GameState) -> GameState:
    player = state.active
    return with_inventory(state, player, add(state.inventories[player.value], turn_income(state, player)))

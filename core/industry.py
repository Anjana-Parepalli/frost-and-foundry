"""Factories: construction and manufacturing actions, production and deployment.

Factories are an infrastructure layer independent of pieces: they never block
movement or attacks, and a piece may stand on one. Factories are kept sorted by
square, which is the stable order used for coal allocation and deployment.
"""

from __future__ import annotations

from dataclasses import replace

from core.board import NUM_SQUARES, Piece, PieceType, Player, Resource, Terrain, rank_of
from core.economy import can_afford, single, spend, with_inventory
from core.movement import KING_STEPS, attack_map, step_targets
from core.state import BuildFactory, Factory, GameState, Manufacture, ProductionOrder
from core.technology import production_upkeep


def _with_factories(state: GameState, factories) -> GameState:
    return replace(state, factories=tuple(sorted(factories, key=lambda f: f.square)))


def _replace_factory(state: GameState, updated: Factory) -> GameState:
    return _with_factories(
        state, [updated if f.square == updated.square else f for f in state.factories]
    )


def _is_back_rank(sq: int) -> bool:
    return rank_of(sq) in (Player.WHITE.back_rank, Player.BLACK.back_rank)


# --- voluntary economic actions --------------------------------------------------------


def build_actions(state: GameState) -> list[BuildFactory]:
    """Construction on empty land with strictly superior friendly influence and no
    existing infrastructure, while the player is below the factory cap; the
    deployment square is any adjacent land square."""
    player = state.active
    if not can_afford(state.inventories[player.value], state.config.factory_cost):
        return []
    cap = state.config.max_factories_per_player
    if cap is not None and sum(f.owner is player for f in state.factories) >= cap:
        return []
    mine = attack_map(state, player)
    theirs = attack_map(state, player.opponent)
    occupied_infrastructure = {f.square for f in state.factories}
    actions = []
    for sq in range(NUM_SQUARES):
        if (
            mine[sq] > theirs[sq]
            and state.board[sq] is None
            and sq not in occupied_infrastructure
            and state.board_map.tile(sq).terrain is Terrain.LAND
        ):
            for deploy_sq in sorted(step_targets(state, sq, KING_STEPS)):
                actions.append(BuildFactory(sq, deploy_sq))
    return actions


def manufacture_actions(state: GameState) -> list[Manufacture]:
    player = state.active
    inventory = state.inventories[player.value]
    actions = []
    for factory in state.factories:
        if factory.owner is not player or factory.order is not None:
            continue
        for kind, spec in state.config.production.items():
            if kind is PieceType.PAWN and _is_back_rank(factory.deploy_sq):
                continue
            if can_afford(inventory, spec.cost):
                actions.append(Manufacture(factory.square, kind))
    return actions


def apply_build(state: GameState, action: BuildFactory) -> GameState:
    player = state.active
    state = with_inventory(
        state, player, spend(state.inventories[player.value], state.config.factory_cost)
    )
    return _with_factories(state, [*state.factories, Factory(action.square, player, action.deploy_sq)])


def apply_manufacture(state: GameState, action: Manufacture) -> GameState:
    player = state.active
    spec = state.config.production[action.kind]
    state = with_inventory(state, player, spend(state.inventories[player.value], spec.cost))
    factory = state.factory_at(action.factory_sq)
    return _replace_factory(state, replace(factory, order=ProductionOrder(action.kind, spec.ticks)))


def destroy_enemy_factory(state: GameState, sq: int, mover: Player) -> GameState:
    """An enemy piece landing on a factory destroys it and its order, without refund."""
    factory = state.factory_at(sq)
    if factory is None or factory.owner is mover:
        return state
    return _with_factories(state, [f for f in state.factories if f.square != sq])


# --- automatic phase -------------------------------------------------------------------


def advance_production(state: GameState) -> GameState:
    """Advance the active player's unfinished orders by one tick each, in square order.

    Each tick costs the weather's factory coal upkeep; a factory that cannot pay
    is paused this phase. Completed orders awaiting deployment cost nothing.
    """
    player = state.active
    upkeep = single(Resource.COAL, production_upkeep(state, player))
    for factory in state.factories:
        order = factory.order
        if factory.owner is not player or order is None or order.remaining == 0:
            continue
        inventory = state.inventories[player.value]
        if not can_afford(inventory, upkeep):
            continue  # paused
        state = with_inventory(state, player, spend(inventory, upkeep))
        state = _replace_factory(
            state, replace(factory, order=replace(order, remaining=order.remaining - 1))
        )
    return state


def _can_deploy(state: GameState, factory: Factory, kind: PieceType) -> bool:
    target = factory.deploy_sq
    blocking = state.factory_at(target)
    return (
        state.board[target] is None
        and state.board_map.tile(target).terrain is Terrain.LAND
        and (blocking is None or blocking.owner is factory.owner)
        and not (kind is PieceType.PAWN and _is_back_rank(target))
    )


def deploy_completed(state: GameState) -> GameState:
    """Place completed pieces on free deployment squares; others keep waiting."""
    player = state.active
    for factory in state.factories:
        order = factory.order
        if factory.owner is not player or order is None or order.remaining > 0:
            continue
        if not _can_deploy(state, factory, order.kind):
            continue
        board = list(state.board)
        board[factory.deploy_sq] = Piece(player, order.kind)  # never a double-step pawn
        state = replace(state, board=tuple(board))
        state = _replace_factory(state, replace(factory, order=None))
    return state

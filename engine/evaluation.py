"""Static evaluation from a specified player's perspective.

``evaluate(state, player)`` is antisymmetric: it equals the player's side score
minus the opponent's, so ``evaluate(s, WHITE) == -evaluate(s, BLACK)``.
Terminal results return +/- ``weights.win`` (0 for draws), which dominates any
nonterminal score. Both attack maps are computed once and shared by king
safety, deposit control and heating-risk terms.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from core.board import NUM_SQUARES, PieceType, Player, Resource, Square
from core.config import Technology
from core.movement import KING_STEPS, attack_map, step_targets
from core.rules import find_king
from core.technology import king_upkeep
from core.state import GameState

PIECE_VALUES = {
    PieceType.PAWN: 1.0,
    PieceType.KNIGHT: 3.0,
    PieceType.BISHOP: 3.0,
    PieceType.ROOK: 5.0,
    PieceType.QUEEN: 9.0,
    PieceType.KING: 0.0,
}


@dataclass(frozen=True)
class EvalWeights:
    win: float = 100_000.0
    material: float = 1.0  # multiplies PIECE_VALUES (pawn = 1)
    king_zone_pressure: float = 0.12  # per enemy attack on the king and adjacent squares
    in_check: float = 0.5
    gold: float = 0.12  # per sqrt(unit): diminishing returns on reserves
    iron: float = 0.12
    coal: float = 0.2
    factory: float = 1.2  # per sqrt(factory count)
    production: float = 0.8  # fraction of an ordered piece's value ...
    production_discount: float = 0.85  # ... discounted per remaining tick
    deposit_control: float = 0.25  # per unit of per-turn deposit yield controlled
    heating_risk: float = 40.0  # times probability the king cannot be heated next phase
    technology: float = 1.0  # multiplies technology_value for each owned technology


DEFAULT_WEIGHTS = EvalWeights()


def terminal_value(state: GameState, player: Player, weights: EvalWeights = DEFAULT_WEIGHTS) -> float:
    winner = state.result.winner
    if winner is None:
        return 0.0
    return weights.win if winner is player else -weights.win


def technology_value(state: GameState, player: Player, tech: Technology) -> float:
    """Modest heuristic worth of owning ``tech`` in this position, in pawn units.

    Most of a technology's effect already shows up elsewhere in the evaluation
    (extra attacks raise deposit control and king pressure; cheaper upkeep keeps
    coal and lowers heating risk), so this only rewards the lasting option value,
    scaled by how many pieces or factories benefit.
    """
    count = sum(1 for _, piece in state.pieces(player) if piece.kind is _BENEFITS.get(tech))
    if tech is Technology.MECHANIZED_ROOKS or tech is Technology.MOBILE_CAVALRY:
        return 0.2 * count
    if tech is Technology.EFFICIENT_FURNACES:
        return 0.1 + 0.15 * sum(1 for f in state.factories if f.owner is player)
    if tech is Technology.WINTER_LOGISTICS:
        sliders = sum(1 for _, piece in state.pieces(player) if piece.kind in _SLIDERS)
        return 0.08 * sliders
    if tech is Technology.ROYAL_INSULATION:
        return 0.4
    return 0.0


_BENEFITS = {Technology.MECHANIZED_ROOKS: PieceType.ROOK, Technology.MOBILE_CAVALRY: PieceType.KNIGHT}
_SLIDERS = (PieceType.ROOK, PieceType.BISHOP, PieceType.QUEEN)


def _king_zone(state: GameState, king_sq: Square) -> set[Square]:
    return step_targets(state, king_sq, KING_STEPS) | {king_sq}


def _heating_risk(state: GameState, player: Player, coal_income: int) -> float:
    """Probability that the player's next king heating is unaffordable.

    The player's next automatic phase follows a weather transition unless White
    is to act and the player is Black (then the phase is in the same round).
    """
    config = state.config
    available = state.inventories[player.value][Resource.COAL.value] + coal_income
    if state.active is Player.WHITE and player is Player.BLACK:
        outcomes = [(state.weather, 1.0)]
    else:
        outcomes = config.weather_transitions[state.weather].items()
    return sum(p for w, p in outcomes if king_upkeep(state, player, w) > available)


def _side_score(
    state: GameState,
    player: Player,
    mine: tuple[int, ...],
    theirs: tuple[int, ...],
    weights: EvalWeights,
) -> float:
    config = state.config
    score = 0.0

    material = 0.0
    for sq in range(NUM_SQUARES):
        piece = state.board[sq]
        if piece is not None and piece.owner is player:
            material += PIECE_VALUES[piece.kind]
    score += weights.material * material

    king_sq = find_king(state, player)
    score -= weights.king_zone_pressure * sum(theirs[s] for s in _king_zone(state, king_sq))
    if theirs[king_sq] > 0:
        score -= weights.in_check

    gold, iron, coal = state.inventories[player.value]
    score += weights.gold * math.sqrt(gold) + weights.iron * math.sqrt(iron) + weights.coal * math.sqrt(coal)

    factories = [f for f in state.factories if f.owner is player]
    score += weights.factory * math.sqrt(len(factories))
    for factory in factories:
        if factory.order is not None:
            value = PIECE_VALUES[factory.order.kind]
            score += weights.production * value * weights.production_discount ** factory.order.remaining

    coal_income = config.passive_income[Resource.COAL.value]
    for sq, tile in enumerate(state.board_map.tiles):
        if tile.deposit is not None and mine[sq] > theirs[sq]:
            yield_ = config.deposit_yield[tile.deposit]
            score += weights.deposit_control * yield_
            if tile.deposit is Resource.COAL:
                coal_income += yield_
    score -= weights.heating_risk * _heating_risk(state, player, coal_income)
    score += weights.technology * sum(technology_value(state, player, t) for t in state.technologies[player.value])
    return score


def evaluate(state: GameState, player: Player, weights: EvalWeights = DEFAULT_WEIGHTS) -> float:
    if state.result is not None:
        return terminal_value(state, player, weights)
    white = attack_map(state, Player.WHITE)
    black = attack_map(state, Player.BLACK)
    mine, theirs = (white, black) if player is Player.WHITE else (black, white)
    return _side_score(state, player, mine, theirs, weights) - _side_score(
        state, player.opponent, theirs, mine, weights
    )


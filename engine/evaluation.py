"""Static evaluation from a specified player's perspective.

``evaluate(state, player)`` is antisymmetric: it equals the player's side score
minus the opponent's, so ``evaluate(s, WHITE) == -evaluate(s, BLACK)``.
Terminal results return +/- ``weights.win`` (0 for draws), which dominates any
nonterminal score. Both attack maps are computed once and shared by king
safety, deposit control and heating-risk terms.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from core.board import NUM_SQUARES, PieceType, Player, Resource, Square, rank_of
from core.config import Technology, Weather
from core.economy import fuel_cost
from core.movement import KING_STEPS, attack_map, piece_attacks, step_targets
from core.rules import find_king
from core.technology import king_upkeep, production_upkeep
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
    # --- improved terms (milestone 6); zero keeps the baseline evaluation exactly ---
    # Pieces en prise: an attacked piece that is undefended, or attacked by a cheaper
    # piece, risks its value (minus the attacker's when defended). The side to move
    # can usually save its largest such piece; the side waiting usually cannot.
    hang_to_move: tuple[float, float] = (0.0, 0.0)  # (largest loss, second largest)
    hang_waiting: tuple[float, float] = (0.0, 0.0)
    mobility: float = 0.0  # per square attacked
    undeveloped: float = 0.0  # per knight or bishop still on its back rank before round 20
    deploy_safety: float = 0.0  # share of an order's value lost if its deployment square is unsafe
    # Coal as a runway: per unit up to the coal needed for ``coal_runway_turns`` turns of
    # worst-case heating and running production, then ``coal_surplus`` per extra unit.
    # When ``coal_runway`` is nonzero it replaces the square-root coal term.
    coal_runway: float = 0.0
    coal_runway_turns: int = 6
    coal_surplus: float = 0.0
    runway_risk: float = 0.0  # penalty as the projected coal runway falls below 10 turns
    # --- winter economy terms (milestone 7); zero keeps the milestone 6 evaluation ---
    # Penalty by current cold exposure level (index = level; level 0 is warm). Rising
    # steeply, it makes a critical king a serious threat while a frozen king (a
    # terminal result, worth ``win``) still dominates.
    cold_levels: tuple[float, ...] = ()
    # Times the probability that the next heating goes unpaid without freezing the
    # king (the freezing case is ``heating_risk``), scaled by the next level's penalty.
    cold_risk: float = 0.0
    # Expected share of turns spent moving a typical piece, for the coal runway; only
    # the expected flow includes it, never the worst-case need.
    move_fuel_share: float = 0.0
    stranded: float = 0.0  # per unit of piece value that cannot afford to move now


DEFAULT_WEIGHTS = EvalWeights()
# Improved evaluation (milestone 6). Values are hand-set, not tuned on held-out seeds.
IMPROVED_WEIGHTS = EvalWeights(
    hang_to_move=(0.15, 0.5),
    hang_waiting=(0.75, 0.25),
    mobility=0.02,
    undeveloped=0.15,
    deploy_safety=0.5,
    coal=0.0,
    coal_runway=0.06,
    coal_surplus=0.004,
    runway_risk=1.5,
)
# Winter economy evaluation (milestone 7): the improved terms plus cold exposure,
# fuel in the coal runway and stranded pieces. Under ``LEGACY_CONFIG`` (free moves,
# immediate freezing) every new term is zero, so it equals ``IMPROVED_WEIGHTS``
# there. Hand-set, not tuned on held-out seeds.
WINTER_WEIGHTS = replace(
    IMPROVED_WEIGHTS,
    cold_levels=(0.0, 2.0, 8.0),
    cold_risk=1.0,
    move_fuel_share=0.5,
    stranded=0.05,
)
KING_ATTACKER = 100.0  # a king can capture only undefended pieces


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
    tech = _LINE.get(tech, tech)  # a tier II upgrade is valued like its tier I (the same kind of benefit)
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
    if tech is Technology.FUEL_EFFICIENCY:
        # Pieces whose moves cost 2 or more coal in snowfall (the common winter weather).
        costly = sum(1 for _, p in state.pieces(player)
                     if state.config.movement_cost[p.kind][Weather.SNOWFALL] >= 2)
        return 0.05 * costly
    return 0.0


_BENEFITS = {Technology.MECHANIZED_ROOKS: PieceType.ROOK, Technology.MOBILE_CAVALRY: PieceType.KNIGHT}
_LINE = {Technology.MECHANIZED_ROOKS_2: Technology.MECHANIZED_ROOKS, Technology.MOBILE_CAVALRY_2: Technology.MOBILE_CAVALRY,
         Technology.EFFICIENT_FURNACES_2: Technology.EFFICIENT_FURNACES,
         Technology.WINTER_LOGISTICS_2: Technology.WINTER_LOGISTICS,
         Technology.ROYAL_INSULATION_2: Technology.ROYAL_INSULATION,
         Technology.FUEL_EFFICIENCY_2: Technology.FUEL_EFFICIENCY}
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


def move_cost_in(state: GameState, kind: PieceType, weather, player: Player | None = None) -> int:
    """Coal to move a ``kind`` piece in ``weather``: the authoritative cost rule, including
    ``player``'s Fuel Efficiency when given (for estimates without a concrete move)."""
    if player is None:
        return state.config.movement_cost[kind][weather]
    return fuel_cost(state, player, kind, weather)


def typical_move_cost(state: GameState, player: Player, weather) -> float:
    """Mean coal to move one of the player's non-king pieces in ``weather``."""
    costs = [move_cost_in(state, p.kind, weather, player) for _, p in state.pieces(player) if p.kind is not PieceType.KING]
    return sum(costs) / len(costs) if costs else 0.0


def attack_info(state: GameState, player: Player) -> tuple[list[int], list[float]]:
    """Per square: how many of ``player``'s pieces attack it, and the cheapest attacker's value."""
    counts = [0] * NUM_SQUARES
    least = [math.inf] * NUM_SQUARES
    for sq, piece in state.pieces(player):
        value = KING_ATTACKER if piece.kind is PieceType.KING else PIECE_VALUES[piece.kind]
        for target in piece_attacks(state, sq):
            counts[target] += 1
            if value < least[target]:
                least[target] = value
    return counts, least


def exposure(state: GameState, player: Player, mine, theirs, least_theirs) -> list[float]:
    """Material each of ``player``'s pieces is likely to lose if the opponent captures it."""
    losses = []
    for sq, piece in state.pieces(player):
        if piece.kind is PieceType.KING or theirs[sq] == 0:
            continue
        value = PIECE_VALUES[piece.kind]
        if mine[sq] == 0:
            losses.append(value)
        elif least_theirs[sq] < value:
            losses.append(value - least_theirs[sq])
    return sorted(losses, reverse=True)


def coal_flow(state: GameState, player: Player, coal_income: int, move_fuel_share: float = 0.0) -> tuple[float, int]:
    """Expected net coal per turn (current income, next weather row) and worst-case need per turn.

    ``move_fuel_share`` adds that share of a typical piece move to the expected
    spending only: movement is optional, so it never enters the worst-case need.
    """
    running = sum(
        1 for f in state.factories if f.owner is player and f.order is not None and f.order.remaining > 0
    )
    row = state.config.weather_transitions[state.weather]
    expected_spend = sum(
        p * (king_upkeep(state, player, w) + running * production_upkeep(state, player, w)
             + (move_fuel_share * typical_move_cost(state, player, w) if move_fuel_share else 0.0))
        for w, p in row.items()
    )
    worst = max(king_upkeep(state, player, w) + running * production_upkeep(state, player, w) for w in row)
    return coal_income - expected_spend, worst


def _side_score(
    state: GameState,
    player: Player,
    mine: tuple[int, ...],
    theirs: tuple[int, ...],
    weights: EvalWeights,
    least_theirs: list[float] | None = None,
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
    score += weights.gold * math.sqrt(gold) + weights.iron * math.sqrt(iron)
    if not weights.coal_runway:
        score += weights.coal * math.sqrt(coal)

    factories = [f for f in state.factories if f.owner is player]
    score += weights.factory * math.sqrt(len(factories))
    for factory in factories:
        if factory.order is not None:
            value = weights.production * PIECE_VALUES[factory.order.kind] * weights.production_discount ** factory.order.remaining
            deploy = factory.deploy_sq
            if weights.deploy_safety and (theirs[deploy] > mine[deploy] or state.board[deploy] is not None):
                value *= 1 - weights.deploy_safety
            score += value

    coal_income = config.passive_income[Resource.COAL.value]
    for sq, tile in enumerate(state.board_map.tiles):
        if tile.deposit is not None and mine[sq] > theirs[sq]:
            yield_ = config.deposit_yield[tile.deposit]
            score += weights.deposit_control * yield_
            if tile.deposit is Resource.COAL:
                coal_income += yield_
    # The next unpaid heating freezes the king only at the last exposure level below
    # the threshold (always, under the legacy threshold of 1).
    level = state.exposure[player.value]
    p_unpaid = _heating_risk(state, player, coal_income)
    freezes = level + 1 >= config.exposure_threshold
    score -= weights.heating_risk * (p_unpaid if freezes else 0.0)
    if weights.cold_levels:
        levels = weights.cold_levels
        penalty = lambda n: levels[min(n, len(levels) - 1)]  # noqa: E731
        score -= penalty(level)
        if not freezes:
            score -= weights.cold_risk * p_unpaid * (penalty(level + 1) - penalty(level))
    score += weights.technology * sum(technology_value(state, player, t) for t in state.technologies[player.value])
    if weights.stranded:
        score -= weights.stranded * sum(
            PIECE_VALUES[p.kind] for _, p in state.pieces(player)
            if p.kind is not PieceType.KING and move_cost_in(state, p.kind, state.weather, player) > coal
        )

    if weights.coal_runway:
        net, worst = coal_flow(state, player, coal_income, weights.move_fuel_share)
        need = weights.coal_runway_turns * worst
        score += weights.coal_runway * min(coal, need) + weights.coal_surplus * max(0, coal - need)
        if net < 0:
            runway = coal / -net
            score -= weights.runway_risk * max(0.0, 1 - runway / 10)
    if least_theirs is not None:
        losses = exposure(state, player, mine, theirs, least_theirs) + [0.0, 0.0]
        first, second = weights.hang_to_move if state.active is player else weights.hang_waiting
        score -= first * losses[0] + second * losses[1]
    if weights.mobility:
        score += weights.mobility * sum(1 for n in mine if n)
    if weights.undeveloped and state.completed_rounds < 20:
        back = 0 if player is Player.WHITE else 7
        score -= weights.undeveloped * sum(
            1 for sq, p in state.pieces(player)
            if p.kind in (PieceType.KNIGHT, PieceType.BISHOP) and rank_of(sq) == back
        )
    return score


def evaluate(state: GameState, player: Player, weights: EvalWeights = DEFAULT_WEIGHTS) -> float:
    if state.result is not None:
        return terminal_value(state, player, weights)
    if weights.hang_to_move == (0.0, 0.0) and weights.hang_waiting == (0.0, 0.0):
        white = attack_map(state, Player.WHITE)
        black = attack_map(state, Player.BLACK)
        mine, theirs = (white, black) if player is Player.WHITE else (black, white)
        return _side_score(state, player, mine, theirs, weights) - _side_score(
            state, player.opponent, theirs, mine, weights
        )
    (white, least_white), (black, least_black) = attack_info(state, Player.WHITE), attack_info(state, Player.BLACK)
    if player is Player.WHITE:
        mine, theirs, least_mine, least_theirs = white, black, least_white, least_black
    else:
        mine, theirs, least_mine, least_theirs = black, white, least_black, least_white
    return _side_score(state, player, mine, theirs, weights, least_theirs) - _side_score(
        state, player.opponent, theirs, mine, weights, least_mine
    )


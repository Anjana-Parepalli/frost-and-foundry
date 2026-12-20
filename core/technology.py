"""Technology research: the research action and upkeep modifiers.

Costs are tunable in ``GameConfig.research_cost``. Movement effects are applied
where attacks are generated (``core.movement.piece_attacks``), so legal moves,
king safety and influence all see the same upgraded geometry.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from core.board import Player
from core.config import Technology, Weather
from core.economy import can_afford, spend, with_inventory
from core.state import GameState, Research


@dataclass(frozen=True, slots=True)
class TechInfo:
    name: str
    category: str
    effect: str


MILITARY = "Military Engineering"
THERMAL = "Thermal Engineering"

TECH_INFO: dict[Technology, TechInfo] = {
    Technology.MECHANIZED_ROOKS: TechInfo(
        "Mechanized Rooks", MILITARY, "Rooks also move and attack one square diagonally."
    ),
    Technology.MOBILE_CAVALRY: TechInfo(
        "Mobile Cavalry", MILITARY, "Knights also move and attack one square orthogonally."
    ),
    Technology.EFFICIENT_FURNACES: TechInfo(
        "Efficient Furnaces", THERMAL, "Each production turn costs one coal less, but never less than one."
    ),
    Technology.WINTER_LOGISTICS: TechInfo(
        "Winter Logistics",
        MILITARY,
        "In snowfall and blizzards, rooks, bishops and queens reach one square further, up to their clear-weather range.",
    ),
    Technology.ROYAL_INSULATION: TechInfo(
        "Royal Insulation", THERMAL, "King heating costs one coal less, but never less than one."
    ),
}


def research_actions(state: GameState) -> list[Research]:
    """Affordable technologies the active player does not own (king safety not checked)."""
    player = state.active
    inventory = state.inventories[player.value]
    owned = state.technologies[player.value]
    return [
        Research(tech)
        for tech, cost in state.config.research_cost.items()
        if tech not in owned and can_afford(inventory, cost)
    ]


def apply_research(state: GameState, action: Research) -> GameState:
    player = state.active
    cost = state.config.research_cost[action.tech]
    state = with_inventory(state, player, spend(state.inventories[player.value], cost))
    technologies = list(state.technologies)
    technologies[player.value] = technologies[player.value] | {action.tech}
    return replace(state, technologies=tuple(technologies))


def _reduced(base: int) -> int:
    """One less, but never below one (and never above the base)."""
    return max(min(base, 1), base - 1)


def production_upkeep(state: GameState, player: Player, weather: Weather | None = None) -> int:
    """Coal per production tick of one of ``player``'s factories."""
    base = state.config.factory_upkeep[weather or state.weather]
    return _reduced(base) if state.has_tech(player, Technology.EFFICIENT_FURNACES) else base


def king_upkeep(state: GameState, player: Player, weather: Weather | None = None) -> int:
    """Coal to heat ``player``'s king at a turn start."""
    base = state.config.king_upkeep[weather or state.weather]
    return _reduced(base) if state.has_tech(player, Technology.ROYAL_INSULATION) else base

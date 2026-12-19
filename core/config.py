"""Weather states and centralized, tunable game parameters.

Resource quantities (stocks, income, costs) are ``Inventory`` tuples indexed by
``Resource.value``: (gold, iron, coal).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Mapping

from core.board import Inventory, PieceType, Resource


class Weather(Enum):
    CLEAR = "clear"
    SNOWFALL = "snowfall"
    BLIZZARD = "blizzard"


class Technology(Enum):
    """Player-wide upgrades bought with the research action; effects live in
    ``core.movement`` (geometry) and ``core.technology`` (upkeep)."""

    MECHANIZED_ROOKS = "mechanized_rooks"
    MOBILE_CAVALRY = "mobile_cavalry"
    EFFICIENT_FURNACES = "efficient_furnaces"
    WINTER_LOGISTICS = "winter_logistics"
    ROYAL_INSULATION = "royal_insulation"


def _frozen(mapping: dict) -> Mapping:
    return MappingProxyType(mapping)


@dataclass(frozen=True, slots=True)
class ProductionSpec:
    cost: Inventory
    ticks: int


@dataclass(frozen=True)
class GameConfig:
    round_limit: int = 100
    initial_stock: Inventory = (50, 30, 30)
    passive_income: Inventory = (5, 2, 2)
    deposit_yield: Mapping[Resource, int] = field(
        default_factory=lambda: _frozen({Resource.GOLD: 3, Resource.IRON: 3, Resource.COAL: 4})
    )
    capture_reward: Mapping[PieceType, Inventory] = field(
        default_factory=lambda: _frozen(
            {
                PieceType.PAWN: (1, 0, 0),
                PieceType.KNIGHT: (3, 0, 0),
                PieceType.BISHOP: (3, 0, 0),
                PieceType.ROOK: (5, 0, 0),
                PieceType.QUEEN: (9, 0, 0),
            }
        )
    )
    factory_cost: Inventory = (25, 0, 0)
    max_factories_per_player: int | None = 2  # existing factories; None means unlimited
    production: Mapping[PieceType, ProductionSpec] = field(
        default_factory=lambda: _frozen(
            {
                PieceType.PAWN: ProductionSpec((0, 5, 0), 1),
                PieceType.KNIGHT: ProductionSpec((0, 15, 0), 2),
                PieceType.BISHOP: ProductionSpec((0, 15, 0), 2),
                PieceType.ROOK: ProductionSpec((0, 25, 0), 3),
                PieceType.QUEEN: ProductionSpec((0, 45, 0), 5),
            }
        )
    )
    max_slide_range: Mapping[Weather, int] = field(
        default_factory=lambda: _frozen(
            {Weather.CLEAR: 7, Weather.SNOWFALL: 4, Weather.BLIZZARD: 2}
        )
    )
    king_upkeep: Mapping[Weather, int] = field(
        default_factory=lambda: _frozen({Weather.CLEAR: 1, Weather.SNOWFALL: 2, Weather.BLIZZARD: 3})
    )
    factory_upkeep: Mapping[Weather, int] = field(
        default_factory=lambda: _frozen({Weather.CLEAR: 1, Weather.SNOWFALL: 2, Weather.BLIZZARD: 3})
    )
    # Research costs (provisional, not balanced). A technology missing here cannot
    # be researched, so an empty mapping disables research entirely.
    research_cost: Mapping[Technology, Inventory] = field(
        default_factory=lambda: _frozen(
            {
                Technology.MECHANIZED_ROOKS: (40, 0, 0),
                Technology.MOBILE_CAVALRY: (35, 0, 0),
                Technology.EFFICIENT_FURNACES: (30, 0, 0),
                Technology.WINTER_LOGISTICS: (45, 0, 0),
                Technology.ROYAL_INSULATION: (40, 0, 0),
            }
        )
    )
    # weather_transitions[current][next] = probability; rows sum to 1.
    weather_transitions: Mapping[Weather, Mapping[Weather, float]] = field(
        default_factory=lambda: _frozen(
            {
                Weather.CLEAR: _frozen({Weather.CLEAR: 0.75, Weather.SNOWFALL: 0.25, Weather.BLIZZARD: 0.0}),
                Weather.SNOWFALL: _frozen({Weather.CLEAR: 0.20, Weather.SNOWFALL: 0.55, Weather.BLIZZARD: 0.25}),
                Weather.BLIZZARD: _frozen({Weather.CLEAR: 0.0, Weather.SNOWFALL: 0.35, Weather.BLIZZARD: 0.65}),
            }
        )
    )

    def __post_init__(self) -> None:
        cap = self.max_factories_per_player
        if cap is not None and (isinstance(cap, bool) or not isinstance(cap, int) or cap < 0):
            raise ValueError("max_factories_per_player must be None or a nonnegative integer")
        if len(self.initial_stock) != len(Resource) or len(self.passive_income) != len(Resource):
            raise ValueError("resource quantities need one entry per resource")
        if any(len(cost) != len(Resource) for cost in self.research_cost.values()):
            raise ValueError("research costs need one entry per resource")
        if PieceType.KING in self.production:
            raise ValueError("kings cannot be manufactured")
        for current in Weather:
            row = self.weather_transitions[current]
            if any(p < 0 for p in row.values()) or abs(sum(row.values()) - 1.0) > 1e-9:
                raise ValueError(f"invalid weather transition row for {current.name}")


DEFAULT_CONFIG = GameConfig()

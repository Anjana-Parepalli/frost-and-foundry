"""Weather states and centralized, tunable game parameters."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Mapping

from core.board import Inventory, Resource


class Weather(Enum):
    CLEAR = "clear"
    SNOWFALL = "snowfall"
    BLIZZARD = "blizzard"


@dataclass(frozen=True)
class GameConfig:
    round_limit: int = 100
    initial_stock: Inventory = (50, 30, 30)  # indexed by Resource.value
    max_slide_range: Mapping[Weather, int] = field(
        default_factory=lambda: MappingProxyType(
            {Weather.CLEAR: 7, Weather.SNOWFALL: 4, Weather.BLIZZARD: 2}
        )
    )

    def __post_init__(self) -> None:
        if len(self.initial_stock) != len(Resource):
            raise ValueError("initial_stock needs one quantity per resource")


DEFAULT_CONFIG = GameConfig()

"""Named search configurations: the frozen baseline, the improved engine and benchmark variants.

``BASELINE`` reproduces the engine at revision f8cdd99 exactly (checked against
recorded decisions in ``tests/test_baseline_engine.py``). ``IMPROVED`` switches
on the milestone 6 evaluation, tactical ordering and continued deepening after
apparently forced results. The bounded capture extension (``boreas-q``) stays
optional: it scored worse than ``IMPROVED`` in the tuning check (EXPERIMENTS.md, E8). Player-facing difficulties
are defined in the API layer from these building blocks.
"""

from __future__ import annotations

from dataclasses import replace

from engine.evaluation import IMPROVED_WEIGHTS, WINTER_WEIGHTS
from engine.search import SearchConfig

BASELINE = SearchConfig()
# The improved engine as of milestone 6, kept for comparison.
IMPROVED_M6 = replace(BASELINE, weights=IMPROVED_WEIGHTS, ordering="tactical", stop_on_forced=False)
# Milestone 7: the same search with the winter economy evaluation and fuel-aware
# ordering. Under LEGACY_CONFIG its new terms are zero.
IMPROVED = replace(IMPROVED_M6, weights=WINTER_WEIGHTS, fuel_aware=True)

# Benchmark agent names -> search configuration (budgets are set per run).
VARIANTS = {
    "boreas-base": BASELINE,
    "boreas-base-persist": replace(BASELINE, weather_model="persist"),
    "boreas": IMPROVED,
    "boreas-persist": replace(IMPROVED, weather_model="persist"),
    "boreas-hybrid1": replace(IMPROVED, weather_model="hybrid", weather_horizon=1),
    "boreas-hybrid2": replace(IMPROVED, weather_model="hybrid", weather_horizon=2),
    "boreas-q": replace(IMPROVED_M6, quiescence=2),  # milestone 6 tuning check (called "boreas" there)
    "boreas-m6": IMPROVED_M6,
    "boreas-m6-persist": replace(IMPROVED_M6, weather_model="persist"),
}

# Engine behind the player-facing difficulties: the improved search assuming the
# current weather holds, chosen by the pre-declared rule in EXPERIMENTS.md (E9).
DIFFICULTY_ENGINE = VARIANTS["boreas-persist"]


def benchmark_search_config(kind: str, max_nodes: int | None = None, time_budget_s: float | None = None) -> SearchConfig:
    """Search configuration for a benchmark agent name, with a fixed-work or wall-clock budget.

    ``name@seconds`` (for example ``boreas@1``) fixes that agent's own wall-clock budget,
    so engines with different budgets can meet in one run.
    """
    if "@" in kind:
        kind, seconds = kind.split("@", 1)
        return replace(benchmark_search_config(kind), max_nodes=None, time_budget_s=float(seconds))
    if kind not in VARIANTS:
        raise ValueError(f"unknown Boreas variant {kind!r}; choose from {sorted(VARIANTS)}")
    if max_nodes is not None:
        return replace(VARIANTS[kind], max_nodes=max_nodes, time_budget_s=None)
    return replace(VARIANTS[kind], max_nodes=None, time_budget_s=time_budget_s or 0.5)

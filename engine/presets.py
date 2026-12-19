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

from engine.evaluation import IMPROVED_WEIGHTS
from engine.search import SearchConfig

BASELINE = SearchConfig()
IMPROVED = replace(BASELINE, weights=IMPROVED_WEIGHTS, ordering="tactical", stop_on_forced=False)

# Benchmark agent names -> search configuration (budgets are set per run).
VARIANTS = {
    "boreas-base": BASELINE,
    "boreas-base-persist": replace(BASELINE, weather_model="persist"),
    "boreas": IMPROVED,
    "boreas-persist": replace(IMPROVED, weather_model="persist"),
    "boreas-hybrid1": replace(IMPROVED, weather_model="hybrid", weather_horizon=1),
    "boreas-hybrid2": replace(IMPROVED, weather_model="hybrid", weather_horizon=2),
    "boreas-q": replace(IMPROVED, quiescence=2),  # called "boreas" in the tuning-check file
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

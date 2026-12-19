"""Analytic coal flow per turn from the authoritative configuration and upkeep functions.

For each weather, number of controlled coal deposits, number of factories with
running orders and heating technology, it reports the net coal change of one
automatic phase, the long-run (stationary) weather mix, and how long the
starting reserve lasts. This is arithmetic on the rules, not simulated play.

Usage: python -m benchmarks.coal_flow [--variant NAME ...]
"""

from __future__ import annotations

import argparse
from dataclasses import replace

from benchmarks.records import run_metadata, write_result
from benchmarks.trajectory import COAL_VARIANTS
from core.board import Player, Resource
from core.config import Technology, Weather
from core.rules import initial_state
from core.technology import king_upkeep, production_upkeep

COAL = Resource.COAL.value
TECHS = {
    "none": frozenset(),
    "efficient_furnaces": frozenset({Technology.EFFICIENT_FURNACES}),
    "royal_insulation": frozenset({Technology.ROYAL_INSULATION}),
    "both": frozenset({Technology.EFFICIENT_FURNACES, Technology.ROYAL_INSULATION}),
}


def stationary(transitions) -> dict:
    """Long-run share of each weather (power iteration on the transition table)."""
    dist = {w: 1 / len(Weather) for w in Weather}
    for _ in range(500):
        dist = {w: sum(dist[v] * transitions[v][w] for v in Weather) for w in Weather}
    return dist


def table(config) -> dict:
    pi = stationary(config.weather_transitions)
    passive = config.passive_income[COAL]
    yield_ = config.deposit_yield[Resource.COAL]
    reserve = config.initial_stock[COAL]
    rows = []
    for tech_name, techs in TECHS.items():
        state = replace(initial_state(config), technologies=(techs, frozenset()))
        for deposits in (0, 1, 2):
            for factories in (0, 1, 2):
                net = {}
                for w in Weather:
                    net[w.name] = passive + deposits * yield_ - king_upkeep(state, Player.WHITE, w) \
                        - factories * production_upkeep(state, Player.WHITE, w)
                expected = sum(pi[w] * net[w.name] for w in Weather)
                king_only_blizzard = passive + deposits * yield_ - king_upkeep(state, Player.WHITE, Weather.BLIZZARD)
                rows.append({
                    "technology": tech_name, "coal_deposits": deposits, "running_factories": factories,
                    "net_per_turn": net, "expected_net_per_turn": round(expected, 3),
                    # Turns of sustained blizzard before the reserve cannot pay the king (production pauses first).
                    "blizzard_turns_until_freeze": None if king_only_blizzard >= 0
                    else reserve // -king_only_blizzard,
                    "turns_until_production_stalls_expected": None if expected >= 0 else round(reserve / -expected, 1),
                })
    return {"stationary_weather": {w.name: round(p, 4) for w, p in pi.items()}, "rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", nargs="*", default=sorted(COAL_VARIANTS))
    args = parser.parse_args()
    payload = {"experiment": "coal_flow", "metadata": run_metadata(),
               "variants": {v: {"config": COAL_VARIANTS[v], **table(COAL_VARIANTS[v])} for v in args.variant}}
    for v in args.variant:
        t = payload["variants"][v]
        base = next(r for r in t["rows"] if r["technology"] == "none" and r["coal_deposits"] == 0 and r["running_factories"] == 0)
        one = next(r for r in t["rows"] if r["technology"] == "none" and r["coal_deposits"] == 0 and r["running_factories"] == 1)
        print(f"{v:16} king only, no deposits: {base['net_per_turn']} expected {base['expected_net_per_turn']}; "
              f"blizzard turns to freeze {base['blizzard_turns_until_freeze']}; one factory expected {one['expected_net_per_turn']}")
    print(payload["variants"]["baseline"]["stationary_weather"] if "baseline" in payload["variants"] else "")
    print("wrote", write_result("coal_flow", payload))


if __name__ == "__main__":
    main()

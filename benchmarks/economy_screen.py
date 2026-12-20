"""Summarize milestone 7 economy trajectory files (E11): fuel, cold exposure and endings.

Usage: python -m benchmarks.economy_screen FILE... [--save NAME] [--baseline VARIANT]

Denominators are explicit: endings per game, exposure per player-game, fuel
pressure per decision. Targets are the pre-registered ones in EXPERIMENTS.md and
are judged against the baseline variant's file for the same agents.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from benchmarks.records import RESULTS_DIR, run_metadata, write_result


def _mean(values):
    values = [v for v in values if v is not None]
    return round(statistics.mean(values), 3) if values else None


def _play(game: dict) -> dict:
    """Per-player statistics without wall-clock timings (which differ between identical games)."""
    return {c: {k: v for k, v in p.items() if not k.startswith("latency")} for c, p in game["players"].items()}


def summarize(path: Path) -> dict:
    data = json.loads(path.read_text())
    games = data["games"]
    players = [g["players"][c] for g in games for c in ("WHITE", "BLACK")]
    n_games, n_players = len(games), len(players)
    reasons = Counter(g["reason"] for g in games)
    decisions = sum(sum(p["actions"].values()) for p in players)
    reach: dict[str, dict[str, list[int]]] = {}
    for p in players:
        for weather, kinds in p.get("reach", {}).items():
            for kind, (total, lacking) in kinds.items():
                cell = reach.setdefault(weather, {}).setdefault(kind, [0, 0])
                cell[0] += total
                cell[1] += lacking
    unaffordable_share = {
        w: {k: round(v[1] / v[0], 3) if v[0] else None for k, v in sorted(kinds.items())} for w, kinds in sorted(reach.items())
    }
    fuel_by_piece = sum((Counter(p.get("movement_coal_by_piece", {})) for p in players), Counter())
    episodes = sum(p.get("cold_episodes", 0) for p in players)
    recovered = sum(p.get("cold_recoveries", 0) for p in players)
    frozen_players = [p for p in players if p["frozen"]]
    checks = sum(p.get("check_decisions", 0) for p in players)
    # Self-play: the colour-swapped game of a pair repeats the first exactly (same agent
    # kinds, agent seeds and weather). Verify that and report the distinct count.
    by_seed: dict[int, list[dict]] = {}
    for g in games:
        by_seed.setdefault(g["seed"], []).append(g)
    duplicated = data["agents"][0] == data["agents"][1] and all(
        len(pair) == 2 and pair[0]["reason"] == pair[1]["reason"] and pair[0]["rounds"] == pair[1]["rounds"]
        and _play(pair[0]) == _play(pair[1]) and pair[0]["winner"] == pair[1]["winner"]
        for pair in by_seed.values()
    )
    return {
        "file": path.name,
        "distinct_games": len(by_seed) if duplicated else n_games,
        "self_play_duplicates_verified": duplicated,
        "variant": data["variant"],
        "ruleset": games[0].get("ruleset") if games else None,
        "agents": data["agents"],
        "seeds": data["seeds"],
        "round_limit": data["round_limit"],
        "games": n_games,
        "player_games": n_players,
        "decisions": decisions,
        "endings": dict(reasons),
        "checkmate_share": round(reasons.get("CHECKMATE", 0) / n_games, 3),
        "round_limit_share": round(reasons.get("ROUND_LIMIT", 0) / n_games, 3),
        "frozen_share": round(reasons.get("KING_FROZEN", 0) / n_games, 3),
        "stalemates": reasons.get("STALEMATE", 0),
        "rounds_mean": _mean([g["rounds"] for g in games]),
        "reconciliation_failures": sum(g["reconciliation_failures"] for g in games),
        "fuel_bound_terminals": sum(g.get("fuel_bound_terminal", False) for g in games),
        # Exposure, per player-game.
        "exposed_player_share": round(sum(p.get("unpaid_heatings", 0) > 0 for p in players) / n_players, 3),
        "critical_player_share": round(sum(p.get("exposure_max", 0) >= 2 for p in players) / n_players, 3),
        "unpaid_heatings_mean": _mean([p.get("unpaid_heatings", 0) for p in players]),
        "cold_episodes": episodes,
        "cold_recoveries": recovered,
        "cold_episodes_frozen": len(frozen_players),
        "cold_episodes_open_at_end": episodes - recovered - len(frozen_players),
        "frozen_after_cold_turns": [p.get("cold_turns_before_freeze", 0) for p in frozen_players],
        "frozen_warned_legacy": [p["warned_before_freeze"] for p in frozen_players],
        "unpaid_risk_player_share": round(sum(p.get("unpaid_risk_decisions", 0) > 0 for p in players) / n_players, 3),
        # Fuel, per decision and per player-game.
        "fuel_constrained_decision_share": round(sum(p.get("fuel_constrained_decisions", 0) for p in players) / decisions, 3)
        if decisions else None,
        "fuel_constrained_player_share": round(sum(p.get("fuel_constrained_decisions", 0) > 0 for p in players) / n_players, 3),
        "unaffordable_share_by_weather_piece": unaffordable_share,
        "check_decisions": checks,
        "checks_with_unaffordable_evasion": sum(p.get("checks_with_unaffordable_evasion", 0) for p in players),
        "affordable_evasions_mean": _mean([p.get("affordable_evasions_mean") for p in players]),
        # Coal flows, means per player-game.
        "coal_opening": _mean([p["coal_mean_opening"] for p in players]),
        "coal_midgame": _mean([p["coal_mean_midgame"] for p in players]),
        "coal_endgame": _mean([p["coal_mean_endgame"] for p in players]),
        "coal_min_median": statistics.median(p["coal_min"] for p in players),
        "passive_coal": _mean([p["passive_coal"] for p in players]),
        "territorial_coal": _mean([p["territorial_coal"] for p in players]),
        "heating_coal": _mean([p["heating_coal"] for p in players]),
        "production_coal": _mean([p["production_coal"] for p in players]),
        "movement_coal": _mean([p.get("movement_coal", 0) for p in players]),
        "movement_coal_by_piece": {k: round(v / n_players, 2) for k, v in sorted(fuel_by_piece.items())},
        "coal_deposits_mean": _mean([p["coal_deposits_mean"] for p in players]),
        "production_pauses": _mean([p["production_pauses"] for p in players]),
        "held_production": _mean([p.get("held_production", 0) for p in players]),
        "actions": dict(sum((Counter(p["actions"]) for p in players), Counter())),
        "research_per_player": _mean([len(p["research"]) for p in players]),
        "latency_max_s": max((p["latency_max_s"] or 0) for p in players),
        "depth_mean": _mean([p["depth_mean"] for p in players]),
    }


def targets(row: dict, baseline: dict | None) -> dict:
    """The pre-registered screening targets (EXPERIMENTS.md, milestone 7)."""
    result = {
        "exposure_at_least_20pct_player_games": row["exposed_player_share"] >= 0.20,
        "frozen_at_most_20pct_games": row["frozen_share"] <= 0.20,
        "recovery_majority": (row["cold_recoveries"] > (row["cold_episodes"] - row["cold_episodes_frozen"]) / 2)
        if row["cold_episodes"] > row["cold_episodes_frozen"] else None,
    }
    if baseline is not None:
        result["round_limit_rise_at_most_10pp"] = row["round_limit_share"] - baseline["round_limit_share"] <= 0.10 + 1e-9
        result["checkmate_fall_at_most_15pp"] = baseline["checkmate_share"] - row["checkmate_share"] <= 0.15 + 1e-9
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    parser.add_argument("--save", default="")
    parser.add_argument("--baseline", default="m7-legacy")
    args = parser.parse_args()
    rows = [summarize(Path(f) if Path(f).exists() else RESULTS_DIR / f) for f in args.files]
    by_agents: dict[tuple, dict] = {tuple(r["agents"]): r for r in rows if r["variant"] == args.baseline}
    for r in rows:
        r["targets"] = targets(r, by_agents.get(tuple(r["agents"])))
    for r in rows:
        print(
            f"{r['variant']:14} {'-v-'.join(r['agents']):28} games {r['games']:3} distinct {r['distinct_games']:3} "
            f"CM {r['checkmate_share']:.2f} RL {r['round_limit_share']:.2f} FZ {r['frozen_share']:.2f} "
            f"exposed {r['exposed_player_share']:.2f} critical {r['critical_player_share']:.2f} "
            f"rec {r['cold_recoveries']}/{r['cold_episodes']} fuelcons {r['fuel_constrained_decision_share']} "
            f"move {r['movement_coal']} heat {r['heating_coal']} prod {r['production_coal']} "
            f"fails {r['reconciliation_failures']} targets {r['targets']}"
        )
    if args.save:
        path = write_result(f"economy_summary-{args.save}", {
            "experiment": "economy_screen", "metadata": run_metadata(), "baseline": args.baseline, "rows": rows,
        })
        print(f"wrote {path}")


if __name__ == "__main__":
    main()

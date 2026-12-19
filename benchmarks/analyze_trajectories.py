"""Aggregate saved trajectory files by variant, policy and colour.

Usage: python -m benchmarks.analyze_trajectories FILE... [--save NAME]
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from benchmarks.records import RESULTS_DIR, run_metadata, write_result


def pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))] if values else None


def aggregate(path: Path) -> dict:
    data = json.loads(path.read_text())
    games = data["games"]
    rows = {}
    for colour in ("WHITE", "BLACK", "ALL"):
        players = [g["players"][c] for g in games for c in (("WHITE", "BLACK") if colour == "ALL" else (colour,))]
        def mean(k):
            values = [p[k] for p in players if p[k] is not None]
            return statistics.mean(values) if values else None
        rows[colour] = {
            "player_games": len(players),
            "risk_share": sum(p["risk_decisions"] > 0 for p in players) / len(players),
            "risk_decisions_mean": mean("risk_decisions"),
            "risk_longest_max": max(p["risk_longest"] for p in players),
            "frozen": sum(p["frozen"] for p in players),
            "coal_min_median": pct([p["coal_min"] for p in players], 0.5),
            "coal_min_p10": pct([p["coal_min"] for p in players], 0.1),
            "coal_opening": mean("coal_mean_opening"), "coal_midgame": mean("coal_mean_midgame"),
            "coal_endgame": mean("coal_mean_endgame"),
            "gold_mean": mean("gold_mean"), "iron_mean": mean("iron_mean"),
            "gold_min_median": pct([p["gold_min"] for p in players], 0.5),
            "iron_min_median": pct([p["iron_min"] for p in players], 0.5),
            "coal_deposits_mean": mean("coal_deposits_mean"),
            "heating_coal": mean("heating_coal"), "production_coal": mean("production_coal"),
            "passive_coal": mean("passive_coal"), "territorial_coal": mean("territorial_coal"),
            "production_pauses": mean("production_pauses"), "blocked_deployments": mean("blocked_deployments"),
            "factory_utilization": mean("factory_utilization"),
            "research_per_game": statistics.mean([len(p["research"]) for p in players]),
            "actions": dict(sum((Counter(p["actions"]) for p in players), Counter())),
        }
    reasons = Counter(g["reason"] for g in games)
    return {
        "file": path.name, "agents": data["agents"], "variant": data["variant"], "games": len(games),
        "round_limit": data["round_limit"], "seeds": data["seeds"], "reasons": dict(reasons),
        "rounds_mean": statistics.mean(g["rounds"] for g in games),
        "reconciliation_failures": sum(g["reconciliation_failures"] for g in games),
        "by_colour": rows,
        # Frozen kings whose player saw >= 2 risk decisions beforehand.
        "warned_before_freeze": sum(
            1 for g in games for c in ("WHITE", "BLACK")
            if g["players"][c]["frozen"] and g["players"][c]["warned_before_freeze"] >= 2
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    parser.add_argument("--save", default=None)
    args = parser.parse_args()
    out = [aggregate(Path(f) if "/" in f else RESULTS_DIR / f) for f in args.files]
    for a in out:
        r = a["by_colour"]["ALL"]
        frozen_games = [g for g in json.loads((RESULTS_DIR / a["file"]).read_text())["games"] if g["reason"] == "KING_FROZEN"]
        print(f"{a['variant']:16} {'-'.join(a['agents']):14} games {a['games']:3} reasons {a['reasons']} "
              f"risk {r['risk_share']:.2f} frozen {r['frozen']} coalmin med/p10 {r['coal_min_median']}/{r['coal_min_p10']} "
              f"coal op/mid/end {r['coal_opening']:.0f}/{r['coal_midgame'] or 0:.0f}/{(r['coal_endgame'] or 0):.0f} "
              f"deps {r['coal_deposits_mean']:.2f} heat {r['heating_coal']:.0f} prod {r['production_coal']:.0f} "
              f"pas {r['passive_coal']:.0f} terr {r['territorial_coal']:.0f} pauses {r['production_pauses']:.1f} "
              f"util {(r['factory_utilization'] or 0):.2f} gold {r['gold_mean']:.0f} iron {r['iron_mean']:.0f} "
              f"warned-before-freeze {a['warned_before_freeze']}/{len(frozen_games)}")
    if args.save:
        print("wrote", write_result(args.save, {"experiment": "trajectory_summary", "metadata": run_metadata(), "summaries": out}))


if __name__ == "__main__":
    main()

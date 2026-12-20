"""Summarize milestone 9B resource-scarcity trajectory files (E15).

Usage: python -m benchmarks.scarcity_summary FILE... [--save NAME]

Every rate is reported with its numerator and denominator. Targets are the ones
pre-registered in EXPERIMENTS.md (E15), judged against the ``m9-baseline`` file with
the same agents. Per-agent figures separate Boreas from its greedy opponent.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from benchmarks.records import run_metadata, write_result

THERMAL_II = {"efficient_furnaces_2", "royal_insulation_2", "fuel_efficiency_2"}


def _mean(values):
    values = [v for v in values if v is not None]
    return round(statistics.mean(values), 2) if values else None


def _per_player(games: list[dict], agent: str | None = None) -> list[tuple[dict, dict, str]]:
    out = []
    for g in games:
        for colour in ("WHITE", "BLACK"):
            kind = g[colour.lower()]
            if agent is None or kind == agent:
                out.append((g, g["players"][colour], kind))
    return out


def player_stats(rows: list[tuple[dict, dict, str]]) -> dict:
    players = [p for _, p, _ in rows]
    n = len(players)
    if not n:
        return {"player_games": 0}
    decisions = sum(p["decisions"] for p in players)
    blocked = {k: [sum(p["resource_blocked"][k][0] for p in players), sum(p["resource_blocked"][k][1] for p in players)]
               for k in ("research", "factory", "manufacture")}
    actions = sum((Counter(p["actions"]) for p in players), Counter())
    spend = sum((Counter(p["spend_by_purpose"]) for p in players), Counter())
    thermal_owners = [p for p in players if p["thermal_tier2"]]
    return {
        "player_games": n,
        "decisions": decisions,
        "reserves_midgame": {r: _mean([p["reserves_by_stage"][r]["midgame"] for p in players]) for r in ("gold", "iron", "coal")},
        "reserves_opening": {r: _mean([p["reserves_by_stage"][r]["opening"] for p in players]) for r in ("gold", "iron", "coal")},
        "reserves_endgame": {r: _mean([p["reserves_by_stage"][r]["endgame"] for p in players]) for r in ("gold", "iron", "coal")},
        "blocked_decisions": [sum(p["resource_blocked_decisions"] for p in players), decisions],
        "blocked_opportunities": blocked,
        "per_player_game": {
            "factories_built": round(actions["BuildFactory"] / n, 2),
            "manufacture_orders": round(actions["Manufacture"] / n, 2),
            "research_actions": round(actions["Research"] / n, 2),
            "research_tier1": round(sum(p["research_tier1"] for p in players) / n, 2),
            "research_tier2": round(sum(p["research_tier2"] for p in players) / n, 2),
            "deployments": round(sum(p["deployments"] for p in players) / n, 2),
            "movement_coal": round(sum(p["movement_coal"] for p in players) / n, 1),
            "cold_turns": round(sum(p["cold_turns"] for p in players) / n, 2),
        },
        "spend_totals": dict(sorted(spend.items())),
        "income_totals": {
            "passive": [sum(p["passive_income_total"][i] for p in players) for i in range(3)],
            "territorial": [sum(p["territorial_income_total"][i] for p in players) for i in range(3)],
            "capture_gold": sum(p["capture_gold"] for p in players),
        },
        "deposits_mean": {r: _mean([p["deposits_mean"][r] for p in players]) for r in ("GOLD", "IRON", "COAL")},
        "frozen_players": [sum(p["frozen"] for p in players), n],
        "cold_episodes": sum(p["cold_episodes"] for p in players),
        "cold_recoveries": sum(p["cold_recoveries"] for p in players),
        "thermal_tier2_owners": [len(thermal_owners), n],
        "thermal_tier2_coal_endgame": _mean([p["reserves_by_stage"]["coal"]["endgame"] for p in thermal_owners]),
        "others_coal_endgame": _mean([p["reserves_by_stage"]["coal"]["endgame"] for p in players if not p["thermal_tier2"]]),
        "action_mix": dict(actions),
    }


def summarize(path: Path) -> dict:
    data = json.loads(path.read_text())
    games = data["games"]
    reasons = Counter(g["reason"] for g in games)
    agents = sorted(set(data["agents"]))
    row = {
        "file": path.name, "variant": data["variant"], "agents": data["agents"], "games": len(games),
        "seeds": data["seeds"], "colour_swap": data.get("colour_swap", True), "round_limit": data["round_limit"],
        "max_nodes": data.get("max_nodes"), "elapsed_s": round(data["elapsed_s"], 1),
        "endings": dict(reasons), "rounds_mean": _mean([g["rounds"] for g in games]),
        "reconciliation_failures": sum(g["reconciliation_failures"] for g in games),
        "all": player_stats(_per_player(games)),
    }
    if len(agents) > 1:
        row["by_agent"] = {a: player_stats(_per_player(games, a)) for a in agents}
        row["wins_by_agent"] = dict(Counter(g[g["winner"].lower()] for g in games if g["winner"]))
    return row


def screen_targets(row: dict, base: dict) -> dict:
    """E15 screen targets 1-4 against the baseline row (same agents and seeds)."""
    a, b = row["all"], base["all"]
    mid, bmid = a["reserves_midgame"], b["reserves_midgame"]
    share = lambda s: s["blocked_decisions"][0] / s["blocked_decisions"][1]  # noqa: E731
    per, bper = a["per_player_game"], b["per_player_game"]
    draws = lambda r: r["endings"].get("ROUND_LIMIT", 0) / r["games"]  # noqa: E731
    retain = {k: (per[k], bper[k], bper[k] == 0 or per[k] >= 0.5 * bper[k])
              for k in ("factories_built", "manufacture_orders", "research_actions")}
    t1 = all(mid[r] is not None and bmid[r] and mid[r] <= 0.8 * bmid[r] for r in ("gold", "iron"))
    return {
        "1_hoarding": {"gold": (mid["gold"], bmid["gold"]), "iron": (mid["iron"], bmid["iron"]), "pass": t1},
        "2_affordability": {"share": round(share(a), 3), "baseline": round(share(b), 3),
                            "pass": share(a) - share(b) >= 0.10},
        "3_industry": {**{k: v[:2] for k, v in retain.items()}, "pass": all(v[2] for v in retain.values())},
        "4_draws": {"share": round(draws(row), 3), "baseline": round(draws(base), 3),
                    "pass": draws(row) - draws(base) <= 0.10},
        "midgame_gold_iron_reduction": round((bmid["gold"] + bmid["iron"]) - (mid["gold"] + mid["iron"]), 1)
        if None not in (mid["gold"], mid["iron"], bmid["gold"], bmid["iron"]) else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    parser.add_argument("--save", default="")
    args = parser.parse_args()
    rows = [summarize(Path(f)) for f in args.files]
    base = {tuple(r["agents"]): r for r in rows if r["variant"] == "m9-baseline"}
    for r in rows:
        b = base.get(tuple(r["agents"]))
        if b is not None and r is not b and len(set(r["agents"])) == 1:
            r["screen_targets"] = screen_targets(r, b)
    for r in rows:
        a = r["all"]
        t = r.get("screen_targets", {})
        print(f"{r['variant']:15} {'/'.join(r['agents']):28} n={r['games']:2} endings={r['endings']} "
              f"mid g/i/c={a['reserves_midgame']['gold']}/{a['reserves_midgame']['iron']}/{a['reserves_midgame']['coal']} "
              f"blocked={a['blocked_decisions'][0]}/{a['blocked_decisions'][1]} "
              f"F/M/R={a['per_player_game']['factories_built']}/{a['per_player_game']['manufacture_orders']}/"
              f"{a['per_player_game']['research_actions']} frozen={a['frozen_players'][0]}/{a['frozen_players'][1]} "
              f"recon={r['reconciliation_failures']} "
              + (" targets=" + "".join("P" if v["pass"] else "-" for k, v in t.items() if isinstance(v, dict)) if t else ""))
    if args.save:
        print(write_result(f"scarcity_summary-{args.save}", {"experiment": "E15", "metadata": run_metadata(), "rows": rows}))


if __name__ == "__main__":
    main()

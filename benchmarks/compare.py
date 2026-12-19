"""Head-to-head summary of a saved two-agent trajectory run.

Reports wins/losses/draws from the first agent's view, its score rate with a
seed-level bootstrap interval (pairs resampled, 2000 draws, fixed RNG), and
per-agent latency and completed depth. No Elo or significance claims.

Usage: python -m benchmarks.compare FILE... [--save NAME]
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from pathlib import Path

from benchmarks.records import RESULTS_DIR, run_metadata, write_result


def _pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))] if values else None


def compare(path: Path) -> dict:
    data = json.loads(path.read_text())
    first, second = data["agents"]
    by_seed: dict[int, list[float]] = {}
    by_colour: dict[str, list[float]] = {"WHITE": [], "BLACK": []}
    wins = losses = draws = 0
    latency = {first: [], second: []}
    depth = {first: [], second: []}
    reasons: dict[str, int] = {}
    for game in data["games"]:
        colour = "WHITE" if game["white"] == first else "BLACK"
        if game["winner"] is None:
            score, draws = 0.5, draws + 1
        elif game["winner"] == colour:
            score, wins = 1.0, wins + 1
        else:
            score, losses = 0.0, losses + 1
        by_seed.setdefault(game["seed"], []).append(score)
        by_colour[colour].append(score)
        reasons[game["reason"]] = reasons.get(game["reason"], 0) + 1
        for c, agent in (("WHITE", game["white"]), ("BLACK", game["black"])):
            p = game["players"][c]
            if p.get("latency_mean_s") is not None:
                latency[agent].append((p["latency_mean_s"], p["latency_max_s"], p.get("latency_p95_s")))
            if p.get("depth_mean") is not None:
                depth[agent].append(p["depth_mean"])
    games = wins + losses + draws
    seeds = sorted(by_seed)
    rng = random.Random(0)
    boots = []
    for _ in range(2000):
        sample = [s for seed in (rng.choice(seeds) for _ in seeds) for s in by_seed[seed]]
        boots.append(statistics.mean(sample))
    agent_stats = {
        agent: {
            "latency_mean_s": statistics.mean(x[0] for x in rows) if rows else None,
            "latency_p95_of_game_p95_s": _pct([x[2] for x in rows if x[2] is not None], 0.95),
            "latency_max_s": max(x[1] for x in rows) if rows else None,
            "depth_mean": statistics.mean(depth[agent]) if depth[agent] else None,
        }
        for agent, rows in latency.items()
    }
    return {
        "file": path.name, "first": first, "second": second, "games": games, "pairs": len(seeds),
        "seeds": [seeds[0], seeds[-1]], "budget_s": data.get("budget_s"), "max_nodes": data.get("max_nodes"),
        "round_limit": data["round_limit"], "wins": wins, "losses": losses, "draws": draws,
        "score_rate": (wins + 0.5 * draws) / games, "score_ci95": [_pct(boots, 0.025), _pct(boots, 0.975)],
        "score_by_colour": {c.lower(): statistics.mean(v) if v else None for c, v in by_colour.items()},
        "reasons": reasons, "agents": agent_stats,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    parser.add_argument("--save", default=None)
    args = parser.parse_args()
    out = [compare(Path(f) if "/" in f else RESULTS_DIR / f) for f in args.files]
    for c in out:
        a, b = c["agents"][c["first"]], c["agents"][c["second"]]
        budget = f"{c['max_nodes']} nodes" if c["max_nodes"] else f"{c['budget_s']} s"
        print(f"{c['first']} vs {c['second']} [{budget}, {c['pairs']} pairs, seeds {c['seeds']}]: "
              f"W{c['wins']} L{c['losses']} D{c['draws']} score {c['score_rate']:.2f} "
              f"CI [{c['score_ci95'][0]:.2f}, {c['score_ci95'][1]:.2f}] as White {c['score_by_colour']['white']:.2f} "
              f"as Black {c['score_by_colour']['black']:.2f} reasons {c['reasons']}")
        for name, s in ((c["first"], a), (c["second"], b)):
            if s["latency_mean_s"] is not None:
                print(f"    {name}: latency mean {s['latency_mean_s']:.3f}s p95 {s['latency_p95_of_game_p95_s']} "
                      f"max {s['latency_max_s']:.3f}s depth {s['depth_mean'] or 0:.2f}")
    if args.save:
        print("wrote", write_result(args.save, {"experiment": "comparison", "metadata": run_metadata(), "comparisons": out}))


if __name__ == "__main__":
    main()

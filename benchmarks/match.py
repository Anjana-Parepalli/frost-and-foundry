"""Paired-seed match harness for random, greedy and Boreas agents.

Usage examples:
  python -m benchmarks.match greedy random --pairs 2
  python -m benchmarks.match boreas greedy --pairs 2 --budget 0.5 --round-limit 60
  python -m benchmarks.match boreas boreas-persist --pairs 2 --budget 0.5

Agents: random, greedy, boreas (stochastic weather model), boreas-persist
(ablation: search assumes the current weather persists; real games still sample
weather). Each pair plays two games from one seed with colours swapped. Weather
is sampled by the harness from Random(seed), separately from agent RNGs, so a
pair shares its weather random stream (the realized weather can still differ
once the games diverge, because transitions depend on the current weather).
"""

from __future__ import annotations

import argparse
import random
import statistics
import time
from collections import Counter

from benchmarks.records import run_metadata, write_result
from core.board import Player
from core.config import GameConfig
from core.rules import advance_turn, apply_action, initial_state, weather_outcomes
from core.state import Research
from engine.agents import BoreasAgent, GreedyAgent, RandomAgent
from engine.search import SearchConfig

AGENT_KINDS = ("random", "greedy", "boreas", "boreas-persist")


def make_agent(kind: str, seed: int, search_config: SearchConfig):
    if kind == "random":
        return RandomAgent(seed)
    if kind == "greedy":
        return GreedyAgent(seed)
    if kind == "boreas":
        return BoreasAgent(search_config)
    if kind == "boreas-persist":
        return BoreasAgent(SearchConfig(**{**vars(search_config), "weather_model": "persist"}))
    raise ValueError(f"unknown agent {kind!r}; choose from {AGENT_KINDS}")


def play_game(white_kind, black_kind, seed, config: GameConfig, search_config: SearchConfig) -> dict:
    agents = {
        Player.WHITE: make_agent(white_kind, 2 * seed, search_config),
        Player.BLACK: make_agent(black_kind, 2 * seed + 1, search_config),
    }
    weather_rng = random.Random(seed)
    stats = {
        p: {"latency_s": [], "depth": [], "nodes": [], "fallbacks": 0, "actions": Counter(), "research": []}
        for p in Player
    }
    state = initial_state(config)
    weathers = Counter()
    plies = 0
    while state.result is None:
        player = state.active
        agent = agents[player]
        t = time.perf_counter()
        action = agent.choose(state)
        stats[player]["latency_s"].append(time.perf_counter() - t)
        info = agent.last_info
        if "completed_depth" in info:
            stats[player]["depth"].append(info["completed_depth"])
            stats[player]["nodes"].append(info["nodes"])
            stats[player]["fallbacks"] += info["fallback"]
        stats[player]["actions"][type(action).__name__] += 1
        if isinstance(action, Research):
            stats[player]["research"].append({"round": state.completed_rounds + 1, "tech": action.tech.value})
        after = apply_action(state, action)  # harness validates every agent action
        outcomes = weather_outcomes(after)
        weather = weather_rng.choices([w for w, _ in outcomes], [p for _, p in outcomes])[0] if outcomes else None
        state = advance_turn(after, weather)
        weathers[state.weather.name] += 1
        plies += 1
    winner = state.result.winner
    return {
        "seed": seed,
        "white": white_kind,
        "black": black_kind,
        "winner_colour": winner.name if winner else None,
        "winner_agent": (white_kind if winner is Player.WHITE else black_kind) if winner else None,
        "reason": state.result.reason.name,
        "plies": plies,
        "completed_rounds": state.completed_rounds,
        "weather_decision_states": dict(weathers),
        "players": {
            p.name: {
                "agent": white_kind if p is Player.WHITE else black_kind,
                "decisions": len(s["latency_s"]),
                "latency_mean_s": statistics.mean(s["latency_s"]) if s["latency_s"] else None,
                "latency_max_s": max(s["latency_s"]) if s["latency_s"] else None,
                "depth_mean": statistics.mean(s["depth"]) if s["depth"] else None,
                "depth_min": min(s["depth"]) if s["depth"] else None,
                "nodes_mean": statistics.mean(s["nodes"]) if s["nodes"] else None,
                "fallbacks": s["fallbacks"],
                "actions": dict(s["actions"]),
                "research": s["research"],
            }
            for p, s in stats.items()
        },
    }


def summarize(games: list[dict], kinds: tuple[str, str]) -> dict:
    """Per-slot summary; games alternate colours, slot 0 plays White in even-indexed games."""
    summary = {}
    for slot, kind in enumerate(kinds):
        record = Counter()
        latencies, depths = [], []
        for index, g in enumerate(games):
            colour = "WHITE" if (index % 2 == 0) == (slot == 0) else "BLACK"
            p = g["players"][colour]
            if g["winner_colour"] is None:
                record["draws"] += 1
            elif g["winner_colour"] == colour:
                record["wins"] += 1
            else:
                record["losses"] += 1
            latencies.append(p["latency_mean_s"])
            if p["depth_mean"] is not None:
                depths.append(p["depth_mean"])
        summary[f"{slot}:{kind}"] = {
            "wins": record["wins"],
            "losses": record["losses"],
            "draws": record["draws"],
            "latency_mean_s": statistics.mean(latencies),
            "depth_mean": statistics.mean(depths) if depths else None,
        }
    summary["reasons"] = dict(Counter(g["reason"] for g in games))
    summary["games"] = len(games)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("first", choices=AGENT_KINDS)
    parser.add_argument("second", choices=AGENT_KINDS)
    parser.add_argument("--pairs", type=int, default=1)
    parser.add_argument("--seed", type=int, default=0, help="first pair seed")
    parser.add_argument("--round-limit", type=int, default=100)
    parser.add_argument("--budget", type=float, default=0.5, help="Boreas seconds per decision")
    parser.add_argument("--max-nodes", type=int, default=None, help="fixed-work Boreas budget (disables time budget)")
    parser.add_argument("--max-depth", type=int, default=6)
    parser.add_argument("--no-save", action="store_true")
    args = parser.parse_args()

    config = GameConfig(round_limit=args.round_limit)
    search_config = SearchConfig(
        time_budget_s=None if args.max_nodes else args.budget,
        max_nodes=args.max_nodes,
        max_depth=args.max_depth,
    )
    started = time.perf_counter()
    games = []
    for i in range(args.pairs):
        seed = args.seed + i
        for white, black in ((args.first, args.second), (args.second, args.first)):
            game = play_game(white, black, seed, config, search_config)
            games.append(game)
            print(
                f"seed {seed}: {white} (W) vs {black} (B) -> {game['winner_agent'] or 'draw'} "
                f"by {game['reason']} in {game['plies']} plies"
            )
    summary = summarize(games, (args.first, args.second))
    print(summary)
    if not args.no_save:
        path = write_result(
            f"match-{args.first}-vs-{args.second}",
            {
                "experiment": "match",
                "metadata": run_metadata(),
                "agents": [args.first, args.second],
                "pairs": args.pairs,
                "seeds": [args.seed + i for i in range(args.pairs)],
                "rng": {"weather": "Random(seed)", "agents": "white 2*seed, black 2*seed+1"},
                "game_config": config,
                "search_config": search_config,
                "elapsed_s": time.perf_counter() - started,
                "summary": summary,
                "games": games,
            },
        )
        print("wrote", path)


if __name__ == "__main__":
    main()

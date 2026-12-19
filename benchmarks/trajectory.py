"""Per-ply trajectories and resource-flow analysis from the authoritative simulator.

Every automatic phase is observed through the observe-only ``trace`` hook of
``advance_turn``/``initial_state``, so income, heating and production spending
are read phase by phase (never inferred from net inventory changes) and each
phase is reconciled against the configured amounts.

Usage:
  python -m benchmarks.trajectory greedy random --pairs 20 --variant baseline --round-limit 60
  python -m benchmarks.trajectory boreas greedy --pairs 4 --max-nodes 300 --round-limit 40

Agents: random, greedy, boreas[-persist|-hybrid1|-hybrid2], boreas-base (frozen
baseline engine). Coal variants (``--variant``) are named GameConfig changes; see
``COAL_VARIANTS``. Each pair plays both colour assignments from one seed, with
weather from Random(seed) and agent seeds 2*seed and 2*seed+1.
"""

from __future__ import annotations

import argparse
import random
import statistics
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

from benchmarks.records import run_metadata, write_result
from core.board import Player, Resource
from core.config import DEFAULT_CONFIG, GameConfig, Weather, _frozen
from core.economy import controlled_squares, territorial_income
from core.rules import advance_turn, apply_action, initial_state, is_in_check, legal_actions, weather_outcomes
from core.state import Move
from core.technology import king_upkeep, production_upkeep
from engine.evaluation import PIECE_VALUES

COAL = Resource.COAL.value


def _variant(**changes) -> GameConfig:
    return replace(DEFAULT_CONFIG, **changes)


# Minimal, single-parameter coal alternatives (plus the unchanged default).
COAL_VARIANTS = {
    "baseline": DEFAULT_CONFIG,
    "start-coal-15": _variant(initial_stock=(50, 30, 15)),
    "passive-coal-1": _variant(passive_income=(5, 2, 1)),
    "blizzard-king-4": _variant(
        king_upkeep=_frozen({Weather.CLEAR: 1, Weather.SNOWFALL: 2, Weather.BLIZZARD: 4})
    ),
    "coal-yield-3": _variant(
        deposit_yield=_frozen({Resource.GOLD: 3, Resource.IRON: 3, Resource.COAL: 3})
    ),
    # Exploratory (added after the screen; not pre-registered): two coal parameters at once.
    "lean-coal": _variant(
        passive_income=(5, 2, 1),
        deposit_yield=_frozen({Resource.GOLD: 3, Resource.IRON: 3, Resource.COAL: 2}),
    ),
}


def material(state, player) -> float:
    return sum(PIECE_VALUES[p.kind] for _, p in state.pieces(player))


def next_heating_risk(state, player) -> tuple[float, int]:
    """Probability that ``player``'s next king heating is unaffordable, and the worst-case
    margin, assuming current territorial income and no further production spending.
    Both colours' next phase follows exactly one weather transition from now."""
    available = (
        state.inventories[player.value][COAL]
        + state.config.passive_income[COAL]
        + territorial_income(state, player)[COAL]
    )
    outcomes = state.config.weather_transitions[state.weather].items()
    p_freeze = sum(p for w, p in outcomes if p > 0 and king_upkeep(state, player, w) > available)
    worst = max(king_upkeep(state, player, w) for w, p in outcomes if p > 0)
    return p_freeze, available - worst


def phase_record(trace: list) -> dict:
    """Exact flows of one automatic phase, reconciled against the configured amounts."""
    states = dict(trace)
    start = states["start"]
    player = start.active
    inv = lambda s: list(s.inventories[player.value])  # noqa: E731
    passive = list(start.config.passive_income)
    territorial = list(territorial_income(start, player))
    deposits = [
        start.board_map.tile(sq).deposit.name
        for sq in controlled_squares(start, player)
        if start.board_map.tile(sq).deposit is not None
    ]
    record = {
        "player": player.name,
        "round": start.completed_rounds + 1,
        "weather": start.weather.name,
        "inventory_start": inv(start),
        "income_passive": passive,
        "income_territorial": territorial,
        "controlled_deposits": deposits,
    }
    ok = [a - b for a, b in zip(inv(states["income"]), inv(start))] == [p + t for p, t in zip(passive, territorial)]
    heating_state = states["heating"]
    record["frozen"] = heating_state.result is not None
    if record["frozen"]:
        record["heating_coal"] = 0
        record["heating_due"] = king_upkeep(start, player)
        record["reconciled"] = ok
        record["inventory_end"] = inv(heating_state)
        return record
    record["heating_coal"] = inv(states["income"])[COAL] - inv(heating_state)[COAL]
    ok = ok and record["heating_coal"] == king_upkeep(start, player)
    produced = states["production"]
    before = {f.square: f for f in heating_state.factories if f.owner is player}
    after = {f.square: f for f in produced.factories if f.owner is player}
    advanced = paused = waiting = idle = 0
    for sq, f in before.items():
        if f.order is None:
            idle += 1
        elif f.order.remaining == 0:
            waiting += 1
        elif after[sq].order.remaining < f.order.remaining:
            advanced += 1
        else:
            paused += 1
    record["production_coal"] = inv(heating_state)[COAL] - inv(produced)[COAL]
    ok = ok and record["production_coal"] == advanced * production_upkeep(start, player)
    deployed_state = states["deployment"]
    deployed = sum(
        1 for sq, f in after.items()
        if f.order is not None and f.order.remaining == 0
        and next(g for g in deployed_state.factories if g.square == sq).order is None
    )
    record.update({
        "factories": len(before), "advanced": advanced, "paused": paused, "idle": idle,
        "waiting": waiting, "deployed": deployed, "blocked": sum(
            1 for g in deployed_state.factories if g.owner is player and g.order is not None and g.order.remaining == 0
        ),
        "inventory_end": inv(deployed_state),
        "reconciled": ok and inv(deployed_state) == inv(produced),
    })
    return record


def make_agent(kind: str, seed: int, max_nodes: int | None, budget: float | None):
    from engine.agents import BoreasAgent, GreedyAgent, RandomAgent
    from engine.presets import benchmark_search_config

    if kind == "random":
        return RandomAgent(seed)
    if kind == "greedy":
        return GreedyAgent(seed)
    return BoreasAgent(benchmark_search_config(kind, max_nodes=max_nodes, time_budget_s=budget))


def play(args: tuple) -> dict:
    white, black, seed, variant, round_limit, max_nodes, budget, keep = args
    config = replace(COAL_VARIANTS[variant], round_limit=round_limit)
    agents = {Player.WHITE: make_agent(white, 2 * seed, max_nodes, budget),
              Player.BLACK: make_agent(black, 2 * seed + 1, max_nodes, budget)}
    weather_rng = random.Random(seed)
    trace: list = []
    state = initial_state(config, trace=trace)
    phases = [phase_record(trace)]
    decisions = []
    while state.result is None:
        player = state.active
        legal = len(legal_actions(state))
        t = time.perf_counter()
        action = agents[player].choose(state)
        elapsed = time.perf_counter() - t
        after = apply_action(state, action)
        delta = [a - b for a, b in zip(after.inventories[player.value], state.inventories[player.value])]
        capture = isinstance(action, Move) and state.board[action.to_sq] is not None
        p_freeze, margin = next_heating_risk(state, player)
        info = agents[player].last_info
        decisions.append({
            "round": state.completed_rounds + 1, "player": player.name, "weather": state.weather.name,
            "action": type(action).__name__, "branching": legal, "in_check": is_in_check(state, player),
            "inventory": list(state.inventories[player.value]), "action_delta": delta,
            "capture_reward": delta if capture else [0, 0, 0],
            "p_freeze_next": p_freeze, "heating_margin": margin,
            "material": [material(state, Player.WHITE), material(state, Player.BLACK)],
            "latency_s": round(elapsed, 4),
            **({"depth": info["completed_depth"], "nodes": info["nodes"], "fallback": info["fallback"]}
               if "completed_depth" in info else {}),
            **({"tech": action.tech.value} if type(action).__name__ == "Research" else {}),
        })
        outcomes = weather_outcomes(after)
        weather = weather_rng.choices([w for w, _ in outcomes], [p for _, p in outcomes])[0] if outcomes else None
        trace = []
        state = advance_turn(after, weather, trace=trace)
        phases.append(phase_record(trace))
    result = state.result
    game = {
        "seed": seed, "white": white, "black": black, "variant": variant,
        "winner": result.winner.name if result.winner else None, "reason": result.reason.name,
        "rounds": state.completed_rounds, "plies": len(decisions),
        "reconciliation_failures": sum(not p["reconciled"] for p in phases),
        "players": {p.name: summarize_player(p.name, decisions, phases) for p in Player},
    }
    if keep:
        game["trajectory"] = {"decisions": decisions, "phases": phases}
    return game


def _episodes(flags: list[bool]) -> list[int]:
    runs, n = [], 0
    for f in flags:
        if f:
            n += 1
        elif n:
            runs.append(n)
            n = 0
    return runs + ([n] if n else [])


def summarize_player(colour: str, decisions: list[dict], phases: list[dict]) -> dict:
    mine = [d for d in decisions if d["player"] == colour]
    auto = [p for p in phases if p["player"] == colour]
    coal = [d["inventory"][COAL] for d in mine] or [0]
    stage = lambda lo, hi: [d["inventory"][COAL] for d in mine if lo <= d["round"] <= hi]  # noqa: E731
    risk = [d["p_freeze_next"] > 0 for d in mine]
    frozen = any(p["frozen"] for p in auto)
    warned = 0
    if frozen:  # consecutive warned decisions immediately before the freeze
        for flag in reversed(risk):
            if not flag:
                break
            warned += 1
    factory_turns = sum(p.get("factories", 0) for p in auto)
    return {
        "coal_min": min(coal), "coal_final": coal[-1],
        "coal_mean_opening": _mean(stage(1, 15)), "coal_mean_midgame": _mean(stage(16, 40)),
        "coal_mean_endgame": _mean(stage(41, 10_000)),
        "gold_mean": _mean([d["inventory"][0] for d in mine]), "iron_mean": _mean([d["inventory"][1] for d in mine]),
        "gold_min": min((d["inventory"][0] for d in mine), default=0),
        "iron_min": min((d["inventory"][1] for d in mine), default=0),
        "risk_decisions": sum(risk), "risk_episodes": len(_episodes(risk)),
        "risk_longest": max(_episodes(risk), default=0), "frozen": frozen, "warned_before_freeze": warned,
        "heating_coal": sum(p.get("heating_coal", 0) for p in auto),
        "production_coal": sum(p.get("production_coal", 0) for p in auto),
        "passive_coal": sum(p["income_passive"][COAL] for p in auto),
        "territorial_coal": sum(p["income_territorial"][COAL] for p in auto),
        "territorial_gold": sum(p["income_territorial"][0] for p in auto),
        "territorial_iron": sum(p["income_territorial"][1] for p in auto),
        "capture_gold": sum(d["capture_reward"][0] for d in mine),
        "coal_deposits_mean": _mean([p["controlled_deposits"].count("COAL") for p in auto]),
        "production_pauses": sum(p.get("paused", 0) for p in auto),
        "blocked_deployments": sum(p.get("blocked", 0) for p in auto),
        "deployments": sum(p.get("deployed", 0) for p in auto),
        "factory_utilization": (sum(p.get("advanced", 0) for p in auto) / factory_turns) if factory_turns else None,
        "actions": dict(Counter(d["action"] for d in mine)),
        "research": [(d["round"], d["tech"]) for d in mine if "tech" in d],
        "branching_mean": _mean([d["branching"] for d in mine]),
        "latency_mean_s": _mean([d["latency_s"] for d in mine]),
        "latency_max_s": max((d["latency_s"] for d in mine), default=None),
        "latency_p95_s": sorted(d["latency_s"] for d in mine)[int(0.95 * (len(mine) - 1))] if mine else None,
        "depth_mean": _mean([d["depth"] for d in mine if "depth" in d]),
        "fallbacks": sum(d.get("fallback", False) for d in mine),
    }


def _mean(values):
    return statistics.mean(values) if values else None


def _engine_configs(kinds, max_nodes, budget) -> dict:
    from dataclasses import asdict

    from engine.presets import benchmark_search_config

    return {k: asdict(benchmark_search_config(k, max_nodes=max_nodes, time_budget_s=budget))
            for k in kinds if k.startswith("boreas")}


def run(first, second, pairs, seed0, variant, round_limit, max_nodes, budget, keep, workers):
    jobs = []
    for seed in range(seed0, seed0 + pairs):
        for white, black in ((first, second), (second, first)):
            jobs.append((white, black, seed, variant, round_limit, max_nodes, budget, len(jobs) < keep))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(play, jobs))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("first")
    parser.add_argument("second")
    parser.add_argument("--pairs", type=int, default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--variant", choices=sorted(COAL_VARIANTS), default="baseline")
    parser.add_argument("--round-limit", type=int, default=60)
    parser.add_argument("--max-nodes", type=int, default=None)
    parser.add_argument("--budget", type=float, default=None, help="seconds per Boreas decision")
    parser.add_argument("--keep", type=int, default=2, help="games whose full trajectory is saved")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    start = time.perf_counter()
    games = run(args.first, args.second, args.pairs, args.seed, args.variant, args.round_limit,
                args.max_nodes, args.budget, args.keep, args.workers)
    elapsed = time.perf_counter() - start
    payload = {
        "experiment": "trajectory", "metadata": run_metadata(), "agents": [args.first, args.second],
        "engine_configs": _engine_configs((args.first, args.second), args.max_nodes, args.budget),
        "variant": args.variant, "game_config": COAL_VARIANTS[args.variant], "pairs": args.pairs,
        "seeds": list(range(args.seed, args.seed + args.pairs)), "round_limit": args.round_limit,
        "max_nodes": args.max_nodes, "budget_s": args.budget, "workers": args.workers,
        "elapsed_s": elapsed, "games": games,
    }
    name = f"trajectory-{args.variant}-{args.first}-vs-{args.second}" + (f"-{args.label}" if args.label else "")
    path = write_result(name, payload)
    failures = sum(g["reconciliation_failures"] for g in games)
    reasons = Counter(g["reason"] for g in games)
    print(f"{len(games)} games in {elapsed:.0f}s; reasons {dict(reasons)}; reconciliation failures {failures}")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()

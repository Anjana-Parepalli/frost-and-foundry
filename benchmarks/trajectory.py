"""Per-ply trajectories and resource-flow analysis from the authoritative simulator.

Every automatic phase is observed through the observe-only ``trace`` hook of
``advance_turn``/``initial_state``, so income, heating and production spending
are read phase by phase (never inferred from net inventory changes) and each
phase is reconciled against the configured amounts.

Usage:
  python -m benchmarks.trajectory greedy random --pairs 20 --variant baseline --round-limit 60
  python -m benchmarks.trajectory boreas greedy --pairs 4 --max-nodes 300 --round-limit 40

Agents: random, greedy, greedy-winter (greedy with the winter evaluation),
boreas[-persist|-hybrid1|-hybrid2], boreas-base (frozen baseline engine). Rule
variants (``--variant``) are named GameConfig values: ``COAL_VARIANTS`` (milestone
6, relative to the legacy rules) and ``ECONOMIES`` (milestone 7). Each pair plays
both colour assignments from one seed, with weather from Random(seed) and agent
seeds 2*seed and 2*seed+1.

Milestone 7 accounting: every automatic phase reconciles heating paid or unpaid
against cold exposure, held production and income; every move reconciles its coal
against ``economy.movement_cost``.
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
from core.config import (
    DEFAULT_CONFIG, FREE_MOVEMENT, LEGACY_CONFIG, WINTER_ECONOMY_1, WINTER_MOVEMENT_COST, GameConfig, Weather, _frozen, _movement_table,
)
from core.economy import can_afford_move, controlled_squares, movement_cost, territorial_income
from core.movement import pseudo_legal_moves
from core.rules import (
    advance_turn, apply_action, initial_state, is_in_check, legal_actions, unaffordable_moves, weather_outcomes,
)
from core.state import Move
from core.technology import king_upkeep, production_upkeep
from engine.evaluation import PIECE_VALUES

COAL = Resource.COAL.value


def _variant(**changes) -> GameConfig:
    return replace(LEGACY_CONFIG, **changes)


# Milestone 6 (E7): minimal, single-parameter coal alternatives to the rules of that
# time, which are now LEGACY_CONFIG ("baseline" here).
COAL_VARIANTS = {
    "baseline": LEGACY_CONFIG,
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


# Milestone 7 (E11): the winter economy screen. "candidate" was the default (winter-economy-1).
ECONOMIES = {
    "m7-legacy": LEGACY_CONFIG,
    # Reduced coal income, higher king heating and cold exposure, but free movement.
    "m7-cold": replace(WINTER_ECONOMY_1, ruleset="m7-cold", movement_cost=_movement_table(FREE_MOVEMENT)),
    "m7-candidate": WINTER_ECONOMY_1,
    # The candidate with every positive movement cost one lower (zero costs stay zero).
    "m7-cheap-move": replace(WINTER_ECONOMY_1, ruleset="m7-cheap-move", movement_cost=_movement_table(
        {k: tuple(max(0, c - 1) for c in v) for k, v in WINTER_MOVEMENT_COST.items()})),
    # Configuration 5 (justified in EXPERIMENTS.md before it ran): 35 starting coal.
    "m7-start-35": replace(WINTER_ECONOMY_1, ruleset="m7-start-35", initial_stock=(50, 30, 35)),
}
# Milestone 9B (E15): resource scarcity under the technology tree (tech-tree-1).
# Gold/iron/coal vectors from the milestone prompt; everything else as the baseline.
def _scarce(name, stock, passive, yields=(3, 3, 4)) -> GameConfig:
    return replace(DEFAULT_CONFIG, ruleset=name, initial_stock=stock, passive_income=passive,
                   deposit_yield=_frozen(dict(zip((Resource.GOLD, Resource.IRON, Resource.COAL), yields))))


SCARCITY = {
    "m9-baseline": DEFAULT_CONFIG,
    "m9-lean": _scarce("m9-lean", (35, 20, 25), (3, 1, 1)),
    "m9-territorial": _scarce("m9-territorial", (35, 20, 25), (2, 0, 1), (4, 4, 4)),
    "m9-severe": _scarce("m9-severe", (35, 20, 20), (3, 1, 1)),
    "m9-industrial": _scarce("m9-industrial", (40, 15, 25), (3, 1, 1), (3, 2, 4)),
}
VARIANTS = {**COAL_VARIANTS, **ECONOMIES, **SCARCITY}


def resource_blocked(state) -> dict:
    """Economic opportunities open by every rule except cost, and how many lack resources.

    Research: technologies not owned whose prerequisite is owned. Factory: one opportunity
    while under the factory cap. Manufacture: each producible kind at each idle factory.
    King safety and site availability are not checked (an upper bound on opportunities).
    """
    player = state.active
    inv = state.inventories[player.value]
    short = lambda cost: any(have < need for have, need in zip(inv, cost))  # noqa: E731
    c = state.config
    owned = state.technologies[player.value]
    techs = [t for t in c.research_cost if t not in owned
             and (t not in c.research_prerequisites or c.research_prerequisites[t] in owned)]
    mine = [f for f in state.factories if f.owner is player]
    cap = c.max_factories_per_player
    idle = [f for f in mine if f.order is None]
    kinds = list(c.production.values())
    return {
        "research": [len(techs), sum(short(c.research_cost[t]) for t in techs)],
        "factory": [int(cap is None or len(mine) < cap), int((cap is None or len(mine) < cap) and short(c.factory_cost))],
        "manufacture": [len(idle) * len(kinds), len(idle) * sum(short(s.cost) for s in kinds)],
    }


def material(state, player) -> float:
    return sum(PIECE_VALUES[p.kind] for _, p in state.pieces(player))


def next_heating_risk(state, player) -> tuple[float, int, float]:
    """For ``player``'s next king heating: probability it freezes the king, worst-case
    coal margin, and probability it goes unpaid, assuming current territorial income
    and no further spending. The acting player's next phase follows exactly one
    weather transition from now. Under the legacy threshold of 1 an unpaid heating
    always freezes, so the first and third values agree."""
    available = (
        state.inventories[player.value][COAL]
        + state.config.passive_income[COAL]
        + territorial_income(state, player)[COAL]
    )
    outcomes = state.config.weather_transitions[state.weather].items()
    p_unpaid = sum(p for w, p in outcomes if p > 0 and king_upkeep(state, player, w) > available)
    worst = max(king_upkeep(state, player, w) for w, p in outcomes if p > 0)
    freezes = state.exposure[player.value] + 1 >= state.config.exposure_threshold
    return (p_unpaid if freezes else 0.0), available - worst, p_unpaid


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
    due = king_upkeep(start, player)
    before_exposure = start.exposure[player.value]
    after_exposure = heating_state.exposure[player.value]
    paid = after_exposure == max(0, before_exposure - 1) and heating_state.result is None
    record["heating_due"] = due
    record["heating_coal"] = inv(states["income"])[COAL] - inv(heating_state)[COAL]
    record["heating_paid"] = paid
    record["exposure_before"], record["exposure_after"] = before_exposure, after_exposure
    if paid:
        ok = ok and record["heating_coal"] == due
    else:  # unpaid: nothing spent, exposure up by one, and heating really was unaffordable
        ok = (ok and record["heating_coal"] == 0 and after_exposure == before_exposure + 1
              and inv(states["income"])[COAL] < due)
    record["frozen"] = heating_state.result is not None
    if record["frozen"]:
        record["reconciled"] = ok and after_exposure >= start.config.exposure_threshold
        record["inventory_end"] = inv(heating_state)
        return record
    produced = states["production"]
    before = {f.square: f for f in heating_state.factories if f.owner is player}
    after = {f.square: f for f in produced.factories if f.owner is player}
    advanced = paused = held = waiting = idle = 0
    for sq, f in before.items():
        if f.order is None:
            idle += 1
        elif f.order.remaining == 0:
            waiting += 1
        elif after[sq].order.remaining < f.order.remaining:
            advanced += 1
        elif not paid:
            held += 1  # unpaid heating: coal kept for the king
        else:
            paused += 1
    record["production_coal"] = inv(heating_state)[COAL] - inv(produced)[COAL]
    ok = ok and record["production_coal"] == advanced * production_upkeep(start, player)
    ok = ok and (paid or advanced == 0)
    deployed_state = states["deployment"]
    deployed = sum(
        1 for sq, f in after.items()
        if f.order is not None and f.order.remaining == 0
        and next(g for g in deployed_state.factories if g.square == sq).order is None
    )
    record.update({
        "factories": len(before), "advanced": advanced, "paused": paused, "held": held, "idle": idle,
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
    if kind == "greedy-winter":
        from engine.evaluation import WINTER_WEIGHTS

        return GreedyAgent(seed, weights=WINTER_WEIGHTS)
    return BoreasAgent(benchmark_search_config(kind, max_nodes=max_nodes, time_budget_s=budget))


def play(args: tuple) -> dict:
    white, black, seed, variant, round_limit, max_nodes, budget, keep = args
    config = replace(VARIANTS[variant], round_limit=round_limit)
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
        p_freeze, margin, p_unpaid = next_heating_risk(state, player)
        info = agents[player].last_info
        in_check = is_in_check(state, player)
        # Geometric (pseudo-legal) moves by piece, and how many lack fuel; king safety
        # is not checked here, so this measures fuel pressure rather than legality.
        reach: dict[str, list[int]] = {}
        for move in pseudo_legal_moves(state, player):
            counts = reach.setdefault(state.board[move.from_sq].kind.name, [0, 0])
            counts[0] += 1
            counts[1] += not can_afford_move(state, move)
        fuel = movement_cost(state, action)[COAL] if isinstance(action, Move) else 0
        fuel_ok = not isinstance(action, Move) or delta[COAL] == -fuel
        evasions = None
        if in_check:  # affordable (legal) and unaffordable king-safe evasions
            evasions = [sum(isinstance(a, Move) for a in legal_actions(state)), len(unaffordable_moves(state))]
        decisions.append({
            "round": state.completed_rounds + 1, "player": player.name, "weather": state.weather.name,
            "action": type(action).__name__, "branching": legal, "in_check": in_check,
            "piece": state.board[action.from_sq].kind.name if isinstance(action, Move) else None,
            "fuel": fuel, "fuel_reconciled": fuel_ok, "reach": reach, "evasions": evasions,
            "blocked": resource_blocked(state),
            "exposure": state.exposure[player.value], "p_unpaid_next": p_unpaid,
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
        "seed": seed, "white": white, "black": black, "variant": variant, "ruleset": config.ruleset,
        "winner": result.winner.name if result.winner else None, "reason": result.reason.name,
        "rounds": state.completed_rounds, "plies": len(decisions),
        "reconciliation_failures": sum(not p["reconciled"] for p in phases)
        + sum(not d["fuel_reconciled"] for d in decisions),
        # Checkmate or stalemate while some king-safe move lacked only fuel.
        "fuel_bound_terminal": result.reason.name in ("CHECKMATE", "STALEMATE") and bool(unaffordable_moves(
            replace(state, result=None))),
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
    cold = [p["exposure_after"] > 0 for p in auto]  # turn starts that ended cold or worse
    cold_runs = _episodes(cold)
    recovered = sum(1 for i, p in enumerate(auto)
                    if p["exposure_after"] == 0 and p["exposure_before"] > 0)
    fuel_by_piece = Counter()
    for d in mine:
        if d["fuel"]:
            fuel_by_piece[d["piece"]] += d["fuel"]
    reach: dict[str, dict[str, list[int]]] = {}
    for d in mine:
        for kind, (total, lacking) in d["reach"].items():
            cell = reach.setdefault(d["weather"], {}).setdefault(kind, [0, 0])
            cell[0] += total
            cell[1] += lacking
    checks = [d for d in mine if d["in_check"]]
    factory_turns = sum(p.get("factories", 0) for p in auto)
    spend = Counter()  # resources spent by the player's own actions, by purpose
    for d in mine:
        for i, res in enumerate(("gold", "iron", "coal")):
            if d["action_delta"][i] < 0:
                spend[f"{d['action']}:{res}"] += -d["action_delta"][i]
    blocked = {k: [0, 0] for k in ("research", "factory", "manufacture")}
    blocked_decisions = 0
    for d in mine:
        any_blocked = False
        for k, (n, b) in d.get("blocked", {}).items():
            blocked[k][0] += n
            blocked[k][1] += b
            any_blocked = any_blocked or b > 0
        blocked_decisions += any_blocked
    res_stage = lambda i, lo, hi: _mean([d["inventory"][i] for d in mine if lo <= d["round"] <= hi])  # noqa: E731
    techs = [d["tech"] for d in mine if "tech" in d]
    return {
        "decisions": len(mine),
        "reserves_by_stage": {res: {"opening": res_stage(i, 1, 15), "midgame": res_stage(i, 16, 40),
                                    "endgame": res_stage(i, 41, 10_000)}
                              for i, res in enumerate(("gold", "iron", "coal"))},
        "final_inventory": mine[-1]["inventory"] if mine else None,
        "spend_by_purpose": dict(spend),
        "resource_blocked": blocked, "resource_blocked_decisions": blocked_decisions,
        "deposits_mean": {r: _mean([p["controlled_deposits"].count(r) for p in auto]) for r in ("GOLD", "IRON", "COAL")},
        "research_tier1": sum(1 for t in techs if not t.endswith("_2")),
        "research_tier2": sum(1 for t in techs if t.endswith("_2")),
        "thermal_tier2": sorted(t for t in techs if t in ("efficient_furnaces_2", "royal_insulation_2", "fuel_efficiency_2")),
        "passive_income_total": [sum(p["income_passive"][i] for p in auto) for i in range(3)],
        "territorial_income_total": [sum(p["income_territorial"][i] for p in auto) for i in range(3)],
        "coal_min": min(coal), "coal_final": coal[-1],
        "coal_mean_opening": _mean(stage(1, 15)), "coal_mean_midgame": _mean(stage(16, 40)),
        "coal_mean_endgame": _mean(stage(41, 10_000)),
        "gold_mean": _mean([d["inventory"][0] for d in mine]), "iron_mean": _mean([d["inventory"][1] for d in mine]),
        "gold_min": min((d["inventory"][0] for d in mine), default=0),
        "iron_min": min((d["inventory"][1] for d in mine), default=0),
        "risk_decisions": sum(risk), "risk_episodes": len(_episodes(risk)),
        "risk_longest": max(_episodes(risk), default=0), "frozen": frozen, "warned_before_freeze": warned,
        "unpaid_heatings": sum(not p["heating_paid"] for p in auto),
        "exposure_max": max((p["exposure_after"] for p in auto), default=0),
        "cold_turns": sum(cold), "cold_episodes": len(cold_runs), "cold_recoveries": recovered,
        # Visible warning before a freeze: turn starts already cold (exposure >= 1) just before it.
        "cold_turns_before_freeze": (cold_runs[-1] - 1) if frozen and cold_runs else 0,
        "held_production": sum(p.get("held", 0) for p in auto),
        "movement_coal": sum(d["fuel"] for d in mine), "movement_coal_by_piece": dict(fuel_by_piece),
        "moves_paid": sum(1 for d in mine if d["fuel"]),
        "fuel_constrained_decisions": sum(1 for d in mine if any(c[1] for c in d["reach"].values())),
        "reach": reach,
        "check_decisions": len(checks),
        "checks_with_unaffordable_evasion": sum(1 for d in checks if d["evasions"] and d["evasions"][1]),
        "affordable_evasions_mean": _mean([d["evasions"][0] for d in checks if d["evasions"]]),
        "unpaid_risk_decisions": sum(1 for d in mine if d["p_unpaid_next"] > 0),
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


def run(first, second, pairs, seed0, variant, round_limit, max_nodes, budget, keep, workers, swap=True):
    """``swap``: also play each seed with colours exchanged. Self-play with identical agents
    must not swap: the swapped game repeats the first exactly (E7/E11 correction)."""
    jobs = []
    for seed in range(seed0, seed0 + pairs):
        for white, black in ((first, second), (second, first))[: 2 if swap else 1]:
            jobs.append((white, black, seed, variant, round_limit, max_nodes, budget, len(jobs) < keep))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(play, jobs))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("first")
    parser.add_argument("second")
    parser.add_argument("--pairs", type=int, default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--variant", choices=sorted(VARIANTS), default="baseline")
    parser.add_argument("--round-limit", type=int, default=60)
    parser.add_argument("--max-nodes", type=int, default=None)
    parser.add_argument("--budget", type=float, default=None, help="seconds per Boreas decision")
    parser.add_argument("--keep", type=int, default=2, help="games whose full trajectory is saved")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--label", default="")
    parser.add_argument("--no-swap", action="store_true", help="one game per seed (self-play: distinct games only)")
    args = parser.parse_args()
    start = time.perf_counter()
    games = run(args.first, args.second, args.pairs, args.seed, args.variant, args.round_limit,
                args.max_nodes, args.budget, args.keep, args.workers, swap=not args.no_swap)
    elapsed = time.perf_counter() - start
    payload = {
        "experiment": "trajectory", "metadata": run_metadata(), "agents": [args.first, args.second],
        "engine_configs": _engine_configs((args.first, args.second), args.max_nodes, args.budget),
        "variant": args.variant, "game_config": VARIANTS[args.variant], "pairs": args.pairs,
        "seeds": list(range(args.seed, args.seed + args.pairs)), "round_limit": args.round_limit,
        "max_nodes": args.max_nodes, "budget_s": args.budget, "workers": args.workers, "colour_swap": not args.no_swap,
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

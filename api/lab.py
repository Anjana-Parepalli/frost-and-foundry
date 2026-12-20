"""Engine Laboratory: measured results, read from the saved benchmark files.

Every number served here is computed from a JSON file in ``benchmarks/results``
at request time; nothing is transcribed by hand. Interpretation and limitations
live in ``EXPERIMENTS.md``. Only the files named below can be read, so the raw
evidence endpoint cannot be used to read anything else on the server.
"""

import json
from pathlib import Path
from statistics import mean

from benchmarks.analyze_trajectories import aggregate
from benchmarks.compare import compare

RESULTS = Path(__file__).resolve().parent.parent / "benchmarks" / "results"

# Runs taken before research existed: the rules then had no technology actions.
PRE_TECH = "pre-technology"
WITH_TECH = "technology-enabled"

FACTORY_CAP = "factory_cap-20261219T110044Z.json"
TRANSITIONS = ("transitions-before-20261219T110133Z.json", "transitions-after-20261219T110214Z.json")
SEARCH_BUDGET = "search_budget-20261219T110631Z.json"
ABLATION = "match-boreas-vs-boreas-persist-20261219T111525Z.json"
MATCHES = (
    ("match-greedy-vs-random-20261219T111121Z.json", PRE_TECH, "E4"),
    ("match-boreas-vs-random-20261219T111141Z.json", PRE_TECH, "E4"),
    ("match-boreas-vs-greedy-20261219T111230Z.json", PRE_TECH, "E4"),
    (ABLATION, PRE_TECH, "E4"),
    ("match-greedy-vs-random-20261219T140447Z.json", WITH_TECH, "E5"),
    ("match-boreas-vs-greedy-20261219T140532Z.json", WITH_TECH, "E5"),
)
# Milestone 6 (current rules). File names are filled in from the saved runs.
COAL_SCREEN = tuple(
    f"trajectory-{v}-{a}-screen-{t}.json"
    for v, a, t in (
        ("baseline", "greedy-vs-greedy", "20261219T151222Z"), ("baseline", "random-vs-random", "20261219T151228Z"),
        ("start-coal-15", "greedy-vs-greedy", "20261219T151308Z"), ("start-coal-15", "random-vs-random", "20261219T151314Z"),
        ("passive-coal-1", "greedy-vs-greedy", "20261219T151353Z"), ("passive-coal-1", "random-vs-random", "20261219T151359Z"),
        ("blizzard-king-4", "greedy-vs-greedy", "20261219T151447Z"), ("blizzard-king-4", "random-vs-random", "20261219T151454Z"),
        ("coal-yield-3", "greedy-vs-greedy", "20261219T151545Z"), ("coal-yield-3", "random-vs-random", "20261219T151553Z"),
        ("lean-coal", "greedy-vs-greedy", "20261219T151747Z"), ("lean-coal", "random-vs-random", "20261219T151754Z"),
    )
)
COAL_HELDOUT = (
    "trajectory-baseline-greedy-vs-greedy-heldout-20261219T151844Z.json",
    "trajectory-lean-coal-greedy-vs-greedy-heldout-20261219T151948Z.json",
    "trajectory-baseline-boreas-base-vs-greedy-heldout-20261219T151858Z.json",
    "trajectory-lean-coal-boreas-base-vs-greedy-heldout-20261219T151959Z.json",
)
# (file, experiment, what it compares)
ENGINE_RUNS: tuple[tuple[str, str, str], ...] = (
    ("trajectory-baseline-boreas-vs-boreas-base-e8-fixed-20261219T152951Z.json", "E8", "Equal work"),
    ("trajectory-baseline-boreas-vs-boreas-base-e8-clock-20261219T153149Z.json", "E8", "Equal thinking time"),
    ("trajectory-baseline-boreas-persist-vs-boreas-e9-20261219T153336Z.json", "E9", "Weather assumed to hold v every outcome"),
    ("trajectory-baseline-boreas-hybrid1-vs-boreas-e9-20261219T153519Z.json", "E9", "First weather change modelled v every outcome"),
    ("trajectory-baseline-boreas-hybrid2-vs-boreas-e9-20261219T153702Z.json", "E9", "First two weather changes modelled v every outcome"),
    ("trajectory-baseline-boreas-persist@1-vs-boreas-persist@0.5-e10-ladder-20261219T154155Z.json", "E10",
     "Adjacent difficulties"),
)
# Milestone 7 (E11): the winter economy screen and its held-out Boreas confirmation.
WINTER_SCREEN = tuple(
    f"trajectory-m7-{v}-{a}-m7-screen-{t}.json"
    for v, a, t in (
        ("legacy", "greedy-winter-vs-greedy-winter", "20261219T164053Z"),
        ("legacy", "random-vs-random", "20261219T164106Z"),
        ("cold", "greedy-winter-vs-greedy-winter", "20261219T164316Z"),
        ("cold", "random-vs-random", "20261219T164326Z"),
        ("candidate", "greedy-winter-vs-greedy-winter", "20261219T164545Z"),
        ("candidate", "random-vs-random", "20261219T164555Z"),
        ("cheap-move", "greedy-winter-vs-greedy-winter", "20261219T164828Z"),
        ("cheap-move", "random-vs-random", "20261219T164841Z"),
        ("start-35", "greedy-winter-vs-greedy-winter", "20261219T165237Z"),
        ("start-35", "random-vs-random", "20261219T165246Z"),
    )
)
WINTER_HELDOUT = tuple(
    f"trajectory-m7-{v}-boreas-persist-vs-greedy-winter-m7-heldout-{t}.json"
    for v, t in (("legacy", "20261219T165942Z"), ("candidate", "20261219T165441Z"),
                 ("cheap-move", "20261219T165758Z"), ("start-35", "20261219T165622Z"))
)
DIFFICULTY_DEPTH = "difficulty_depth-20261219T153921Z.json"
WEATHER_POSITIONS = "weather_models-20261219T154011Z.json"

# Console output kept as evidence for a run whose JSON was never written.
EXTRA_EVIDENCE = ("match-smoke-unsaved-json-20261219.log",)

EVIDENCE = frozenset(
    (FACTORY_CAP, *TRANSITIONS, SEARCH_BUDGET, *(f for f, _, _ in MATCHES), *EXTRA_EVIDENCE,
     *COAL_SCREEN, *COAL_HELDOUT, *(f for f, _, _ in ENGINE_RUNS), DIFFICULTY_DEPTH, WEATHER_POSITIONS,
     *WINTER_SCREEN, *WINTER_HELDOUT)
)


def _load(name: str) -> dict:
    return json.loads((RESULTS / name).read_text())


def _meta(name: str, data: dict) -> dict:
    m = data["metadata"]
    return {"file": name, "timestamp_utc": m["timestamp_utc"], "revision": m["git_revision"][:7], "dirty": m["git_dirty"]}


def _factory_cap() -> dict:
    data = _load(FACTORY_CAP)
    rows = []
    for cap in data["caps"]:
        s = data["runs"][str(cap)]["summary"]
        rows.append({
            "cap": None if cap in (None, "None") else int(cap),  # None: unlimited
            "games": s["games"],
            "branching_mean": s["branching_mean"],
            "branching_max": s["branching_max"],
            "action_share": s["action_share"],
            "max_factories_mean": s["max_factories_one_player_mean"],
            "results": s["results"],
        })
    return {"source": _meta(FACTORY_CAP, data), "era": PRE_TECH, "seeds": len(data["seeds"]),
            "round_limit": data["round_limit"], "policy": data["policy"], "rows": rows}


def _transitions() -> dict:
    before, after = (_load(f) for f in TRANSITIONS)
    metrics = (
        ("random_ply_ms_mean", "Random-game ply, mean"),
        ("random_ply_ms_p95", "Random-game ply, 95th percentile"),
        ("greedy_decision_ms_mean", "Greedy decision, mean"),
        ("greedy_decision_ms_max", "Greedy decision, slowest"),
    )
    return {
        "sources": [_meta(f, d) for f, d in zip(TRANSITIONS, (before, after))],
        "era": PRE_TECH,
        "samples": {"random_plies": after["summary"]["random_plies"], "greedy_decisions": after["summary"]["greedy_decisions"]},
        "rows": [{"metric": key, "label": label, "before_ms": before["summary"][key], "after_ms": after["summary"][key]}
                 for key, label in metrics],
    }


def _search_budget() -> dict:
    data = _load(SEARCH_BUDGET)
    cfg = data["search_config"]
    return {
        "source": _meta(SEARCH_BUDGET, data),
        "era": PRE_TECH,
        "config": {k: cfg[k] for k in ("root_width", "inner_width", "max_depth", "weather_model")},
        "rows": [{k: r[k] for k in ("ply", "budget_s", "legal_actions", "weather", "completed_depth", "nodes",
                                    "chance_outcomes", "elapsed_s", "fallback")} for r in data["rows"]],
    }


def _depth_by_colour(data: dict, agent: str) -> dict:
    """Mean completed search depth of ``agent`` when it played White and Black."""
    by = {"WHITE": [], "BLACK": []}
    for g in data["games"]:
        for colour, p in g["players"].items():
            if p["agent"] == agent and p.get("depth_mean") is not None:
                by[colour].append(p["depth_mean"])
    return {c.lower(): (mean(v) if v else None) for c, v in by.items()}


def _match(name: str, era: str, experiment: str) -> dict:
    data = _load(name)
    first, second = data["agents"]
    s = data["summary"]
    a, b = s[f"0:{first}"], s[f"1:{second}"]
    cfg = data.get("search_config") or {}
    return {
        "source": _meta(name, data),
        "era": era,
        "experiment": experiment,
        "agents": [first, second],
        "games": s["games"],
        "seeds": data["seeds"],
        "record": {"wins": a["wins"], "losses": a["losses"], "draws": a["draws"]},
        "reasons": s["reasons"],
        "latency_mean_s": [a["latency_mean_s"], b["latency_mean_s"]],
        "depth_mean": [a["depth_mean"], b["depth_mean"]],
        "depth_by_colour": {agent: _depth_by_colour(data, agent) for agent in (first, second) if agent.startswith("boreas")},
        "budget": {"time_s": cfg.get("time_budget_s"), "max_nodes": cfg.get("max_nodes")},
        "round_limit": data["game_config"]["round_limit"],
        "research": sum(len(p.get("research", [])) for g in data["games"] for p in g["players"].values()),
    }


def _coal() -> dict:
    rows = []
    for name, stage in [(f, "screen") for f in COAL_SCREEN] + [(f, "held-out") for f in COAL_HELDOUT]:
        a = aggregate(RESULTS / name)
        r = a["by_colour"]["ALL"]
        frozen = r["frozen"]
        rows.append({
            "source": _meta(name, _load(name)), "stage": stage, "variant": a["variant"], "agents": a["agents"],
            "games": a["games"], "seeds": [a["seeds"][0], a["seeds"][-1]], "reasons": a["reasons"],
            "risk_share": r["risk_share"], "frozen_kings": frozen, "warned_freezes": a["warned_before_freeze"],
            "coal_min_median": r["coal_min_median"], "coal_min_p10": r["coal_min_p10"],
            "coal_deposits_mean": r["coal_deposits_mean"], "round_limit": a["round_limit"],
        })
    return {"rows": rows}


def _winter() -> dict:
    """E11: each economy's endings, cold exposure and coal flows, computed from the raw files."""
    from benchmarks.economy_screen import summarize, targets

    rows = [dict(summarize(RESULTS / name), stage=stage)
            for name, stage in [(f, "screen") for f in WINTER_SCREEN] + [(f, "held-out") for f in WINTER_HELDOUT]]
    legacy = {(tuple(r["agents"]), r["stage"]): r for r in rows if r["variant"] == "m7-legacy"}
    keep = ("variant", "ruleset", "agents", "stage", "games", "distinct_games", "seeds", "round_limit", "endings",
            "checkmate_share", "round_limit_share", "frozen_share", "exposed_player_share", "critical_player_share",
            "cold_episodes", "cold_recoveries", "cold_episodes_frozen", "movement_coal", "heating_coal",
            "production_coal", "fuel_constrained_decision_share", "reconciliation_failures", "player_games")
    out = []
    for r in rows:
        row = {k: r[k] for k in keep}
        row["seeds"] = [r["seeds"][0], r["seeds"][-1]]
        row["targets"] = targets(r, legacy.get((tuple(r["agents"]), r["stage"])))
        row["source"] = _meta(r["file"], _load(r["file"]))
        out.append(row)
    return {"rows": out}


def _engine() -> dict:
    runs = []
    for name, experiment, question in ENGINE_RUNS:
        c = compare(RESULTS / name)
        runs.append({"source": _meta(name, _load(name)), "experiment": experiment, "question": question, **c})
    data = _load(DIFFICULTY_DEPTH)
    depth = {"source": _meta(DIFFICULTY_DEPTH, data), "rows": [],
             "weather_positions": _meta(WEATHER_POSITIONS, _load(WEATHER_POSITIONS))}
    for preset, spec in data["difficulties"].items():
        mine = [r for r in data["rows"] if r["preset"] == preset]
        depth["rows"].append({
            "preset": preset, "name": spec["name"], "time_budget_s": spec["time_budget_s"],
            "positions": len(mine),
            "depth_mean": mean(r["completed_depth"] for r in mine),
            "depth_min": min(r["completed_depth"] for r in mine),
            "depth_max": max(r["completed_depth"] for r in mine),
            "nodes_mean": mean(r["nodes"] for r in mine),
            "latency_max_s": max(r["elapsed_s"] for r in mine),
        })
    return {"runs": runs, "difficulty_depth": depth}


def lab_data() -> dict:
    return {
        "coal": _coal(),
        "winter": _winter(),
        "engine": _engine(),
        "factory_cap": _factory_cap(),
        "transitions": _transitions(),
        "search_budget": _search_budget(),
        "matches": [_match(*m) for m in MATCHES],
        "ablation_file": ABLATION,
        "evidence": sorted(EVIDENCE),
    }


def evidence_path(name: str) -> Path | None:
    """Path of an allowed raw evidence file, or None for any other name."""
    return RESULTS / name if name in EVIDENCE else None

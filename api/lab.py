"""Engine Laboratory: measured results, read from the saved benchmark files.

Every number served here is computed from a JSON file in ``benchmarks/results``
at request time; nothing is transcribed by hand. Interpretation and limitations
live in ``EXPERIMENTS.md``. Only the files named below can be read, so the raw
evidence endpoint cannot be used to read anything else on the server.
"""

import json
from pathlib import Path
from statistics import mean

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
# Console output kept as evidence for a run whose JSON was never written.
EXTRA_EVIDENCE = ("match-smoke-unsaved-json-20261219.log",)

EVIDENCE = frozenset(
    (FACTORY_CAP, *TRANSITIONS, SEARCH_BUDGET, *(f for f, _, _ in MATCHES), *EXTRA_EVIDENCE)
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


def lab_data() -> dict:
    return {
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

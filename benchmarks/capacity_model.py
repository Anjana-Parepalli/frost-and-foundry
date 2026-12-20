"""Capacity model for hypothetical cloud scenarios (milestone 8A, experiment E12).

Usage: python -m benchmarks.capacity_model [--save]

Pure arithmetic over measured inputs from the E12 result files plus the explicit
planning assumptions below. The scenario counts are assumptions, not forecasts.
Every output names its units. No prices: costs depend on a service choice that
has not been made.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import statistics
from pathlib import Path

from benchmarks.records import RESULTS_DIR, run_metadata, write_result

# --- measured inputs (E12 files) -----------------------------------------------------------

SIZES_FILE = "cloud_capacity-m8a-sizes-20261220T070536Z.json"
COMPUTE_FILE = "cloud_capacity-m8a-compute-20261220T070820Z.json"
ASSETS_FILE = "cloud_capacity-m8a-sizes-20261220T070459Z.json"  # its sizes phase failed; its assets phase is valid
LENGTH_FILES = ("trajectory-m7-candidate-boreas-persist-vs-greedy-winter-m7-heldout-*.json",
                "trajectory-m7-candidate-greedy-winter-vs-greedy-winter-m7-screen-*.json")

BUDGETS = {"recruit": 0.5, "commander": 1.0, "general": 2.0, "marshal": 3.0}

# --- planning assumptions (hypothetical; see docs/cloud/CAPACITY.md) ------------------------

ASSUME = {
    "difficulty_mix": {"recruit": 0.2, "commander": 0.5, "general": 0.2, "marshal": 0.1},  # per AI decision
    "think_s": 15.0,  # mean human thinking time per human action
    "spectate_delay_s": 0.9,  # client default pause between spectated actions
    "client_overhead_s": 0.1,  # network round trip + client handling per request (unknown; placeholder)
    "completed_plies": 70,  # mean length of a completed game (agent games measured 61-82)
    "completion_rate": 0.5,  # share of started games played to a result
    "abandoned_plies": 20,  # mean length of an abandoned game
    "export_rate": 0.2,  # completed games whose record is downloaded once
    "utilization_target": 0.6,  # planned busy fraction of a core (headroom for bursts and ordinary requests)
    "log_bytes_per_request": 300,  # one structured access-log line (estimate)
    "log_bytes_per_search": 500,  # one structured search telemetry line (estimate)
    "abandoned_retention_days": 7,  # proposed retention for abandoned active sessions (FR-55)
    "requests_per_session_start": 3,  # GET /api/presets, POST /api/games, one GET snapshot on reload
}

SCENARIOS = {
    "judging": {"active_games": 20, "mix": {"versus": 0.6, "local": 0.1, "spectate": 0.3},
                "duty_factor": 0.1, "lab_visit_rate": 0.5, "burst_factor": 2.0,
                "note": "judges arrive in clusters, try the lab, often spectate"},
    "small_launch": {"active_games": 100, "mix": {"versus": 0.7, "local": 0.1, "spectate": 0.2},
                     "duty_factor": 0.25, "lab_visit_rate": 0.1, "burst_factor": 1.5, "note": ""},
    "growth": {"active_games": 1000, "mix": {"versus": 0.7, "local": 0.1, "spectate": 0.2},
               "duty_factor": 0.25, "lab_visit_rate": 0.05, "burst_factor": 1.5, "note": ""},
    "spectator_peak": {"active_games": 200, "mix": {"versus": 0.35, "local": 0.05, "spectate": 0.6},
                       "duty_factor": 0.1, "lab_visit_rate": 0.1, "burst_factor": 1.5,
                       "note": "e.g. a stream or showcase sends viewers to AI-vs-AI games"},
}


def load(name: str) -> dict:
    return json.loads((RESULTS_DIR / name).read_text())


def measured() -> dict:
    sizes = load(SIZES_FILE)["phases"]["sizes"]
    compute = load(COMPUTE_FILE)["phases"]
    assets = load(ASSETS_FILE)["phases"]["assets"]
    cps = sizes["checkpoints"]
    first, last = cps[0], cps[-1]

    def per_ply(key):
        return (last[key] - first[key]) / (last["plies"] - first["plies"])

    search = compute["search"]["rows"]
    cpu = {p: statistics.median(r["thread_cpu_s"] for r in search if r["preset"] == p) for p in BUDGETS}
    wall = {p: statistics.median(r["wall_s"] for r in search if r["preset"] == p) for p in BUDGETS}
    api = {r["endpoint"]: r for r in compute["load"]["latency_idle"]}
    mem = sizes["memory"]["by_plies"]
    lengths = []
    for pattern in LENGTH_FILES:
        path = sorted(glob.glob(str(RESULTS_DIR / pattern)))[0]
        lengths.append({"file": Path(path).name,
                        "plies_mean": statistics.mean(g["plies"] for g in json.loads(Path(path).read_text())["games"])})
    return {
        "search_cpu_s": cpu, "search_wall_s": wall,
        "cpu_action_s": api["POST /api/games/{id}/actions"]["server_cpu_s_per_request"],
        "cpu_snapshot_s": api["GET /api/games/{id}"]["server_cpu_s_per_request"],
        "cpu_create_s": api["POST /api/games (local)"]["server_cpu_s_per_request"],
        "cpu_record_s": api["GET /api/games/{id}/record"]["server_cpu_s_per_request"],
        "cpu_lab_s": api["GET /api/lab"]["server_cpu_s_per_request"],
        "cpu_presets_s": api["GET /api/presets"]["server_cpu_s_per_request"],
        "snapshot_bytes": (first["snapshot_bytes"], per_ply("snapshot_bytes")),
        "snapshot_gzip": (first["snapshot_gzip"], per_ply("snapshot_gzip")),
        "record_bytes": (first["record_json_bytes"], per_ply("record_json_bytes")),
        "record_gzip": (first["record_json_gzip"], per_ply("record_json_gzip")),
        "history_bytes_per_ply": per_ply("history_bytes"),
        "state_bytes": max(c["scratch_state_bytes"] for c in cps) + max(c["scratch_meta_bytes"] for c in cps),
        "rng_bytes": max(c["scratch_rng_bytes"] for c in cps),
        "config_bytes": first["scratch_config_bytes"],
        "memory_game_bytes": (sizes["memory"]["fresh_game_bytes"], mem[-1]["traced_bytes"] / mem[-1]["plies"]),
        "rss_baseline_kb": compute["load"]["rss_kb_idle"],
        "frontend_gzip": assets["frontend_total"]["gzip"], "frontend_bytes": assets["frontend_total"]["bytes"],
        "lab_gzip": assets["lab_payload"]["gzip"], "lab_bytes": assets["lab_payload"]["bytes"],
        "agent_game_lengths": lengths,
    }


def poisson_quantile(mean: float, q: float) -> int:
    """Smallest k with P(Poisson(mean) <= k) >= q."""
    k, term = 0, math.exp(-mean)
    total = term
    while total < q:
        k += 1
        term *= mean / k
        total += term
    return k


def scenario(name: str, spec: dict, m: dict, a: dict) -> dict:
    n = spec["active_games"]
    mix = spec["mix"]
    dmix = a["difficulty_mix"]
    s_wall = sum(dmix[d] * m["search_wall_s"][d] for d in dmix)  # mean search wall time per decision (s)
    s_cpu = sum(dmix[d] * m["search_cpu_s"][d] for d in dmix)  # mean search CPU per decision (core-s)
    o = a["client_overhead_s"]
    n_v, n_l, n_s = n * mix["versus"], n * mix["local"], n * mix["spectate"]
    # Rates (per second). Versus: one human action and one AI decision per cycle.
    cycle_v = a["think_s"] + s_wall + o
    cycle_s = a["spectate_delay_s"] + s_wall + o
    human_rate = n_v / cycle_v + n_l / a["think_s"]
    ai_v, ai_s = n_v / cycle_v, n_s / cycle_s
    ai_rate = ai_v + ai_s
    # Game durations (s) and starts per second at the scenario's average concurrency.
    plies = a["completed_plies"]
    dur = {"versus": plies / 2 * cycle_v, "local": plies * a["think_s"], "spectate": plies * cycle_s}
    mean_duration = sum(mix[k] * dur[k] for k in mix)
    avg_active = n * spec["duty_factor"]
    starts_per_s_peak = n / mean_duration
    starts_per_day = avg_active * 86400 / mean_duration
    completed_per_day = starts_per_day * a["completion_rate"]
    abandoned_per_day = starts_per_day - completed_per_day
    # Ordinary (non-search) requests per second at peak.
    lab_rate = starts_per_s_peak * spec["lab_visit_rate"]
    export_rate = starts_per_s_peak * a["completion_rate"] * a["export_rate"]
    session_rate = starts_per_s_peak * a["requests_per_session_start"]
    ordinary_rate = human_rate + session_rate + lab_rate + export_rate
    # CPU demand (cores = core-seconds per second).
    cpu = {
        "search": ai_rate * s_cpu,
        "ai_commit": ai_rate * m["cpu_action_s"],  # assumption: an AI move's commit costs about a human action's
        "human_actions": human_rate * m["cpu_action_s"],
        "session_starts": starts_per_s_peak * (m["cpu_create_s"] + m["cpu_presets_s"] + m["cpu_snapshot_s"]),
        "lab": lab_rate * m["cpu_lab_s"],
        "exports": export_rate * m["cpu_record_s"],
    }
    cpu_total = sum(cpu.values())
    # Searches in flight: Little's law, then a Poisson tail (independent sessions) and a burst factor.
    in_flight_mean = ai_rate * s_wall
    in_flight_p99 = poisson_quantile(in_flight_mean, 0.99)
    in_flight_burst = math.ceil(in_flight_p99 * spec["burst_factor"])
    # Memory: resident sessions at half their final length on average.
    mid_plies = plies / 2
    game_mem = m["memory_game_bytes"][0] + m["memory_game_bytes"][1] * mid_plies
    # Storage (architecture-neutral): per committed ply, one conditional state write plus one history append.
    action_rate = human_rate + ai_rate
    state_write = m["state_bytes"]  # config referenced by ruleset id; RNG restorable from seed + draws
    hist = m["history_bytes_per_ply"]
    record_completed = m["record_bytes"][0] + m["record_bytes"][1] * plies
    record_completed_gz = m["record_gzip"][0] + m["record_gzip"][1] * plies
    archive_day = completed_per_day * record_completed
    abandoned_store = abandoned_per_day * a["abandoned_retention_days"] * (state_write + hist * a["abandoned_plies"])
    # Network: snapshot responses at the mean in-flight length, plus loads, lab and exports.
    snap = m["snapshot_bytes"][0] + m["snapshot_bytes"][1] * mid_plies
    snap_gz = m["snapshot_gzip"][0] + m["snapshot_gzip"][1] * mid_plies
    egress = {
        "actions_uncompressed": action_rate * snap,
        "actions_gzip": action_rate * snap_gz,
        "initial_loads_gzip": starts_per_s_peak * m["frontend_gzip"],
        "lab_gzip": lab_rate * m["lab_gzip"],
        "exports": export_rate * record_completed,
    }
    log_rate = (ordinary_rate + ai_rate) * a["log_bytes_per_request"] + ai_rate * a["log_bytes_per_search"]
    return {
        "scenario": name, **spec,
        "mean_search_wall_s": s_wall, "mean_search_cpu_s": s_cpu,
        "cycle_versus_s": cycle_v, "cycle_spectate_s": cycle_s,
        "human_actions_per_s": human_rate,
        "ai_decisions_per_s": ai_rate, "ai_decisions_per_s_versus": ai_v, "ai_decisions_per_s_spectate": ai_s,
        "ai_decisions_per_s_by_difficulty": {d: ai_rate * dmix[d] for d in dmix},
        "ordinary_requests_per_s": ordinary_rate, "lab_requests_per_s": lab_rate,
        "cpu_cores_by_part": cpu, "cpu_cores_total": cpu_total,
        "cores_at_target_utilization": math.ceil(cpu_total / a["utilization_target"]),
        "searches_in_flight_mean": in_flight_mean, "searches_in_flight_p99": in_flight_p99,
        "searches_in_flight_burst": in_flight_burst,
        "resident_session_mb": n * game_mem / 1e6,
        "game_duration_s": dur, "mean_game_duration_s": mean_duration,
        "starts_per_day": starts_per_day, "completed_per_day": completed_per_day,
        "storage_writes_per_s": 2 * action_rate,
        "storage_write_bytes_per_s": action_rate * (state_write + hist),
        "active_state_mb": n * (state_write + hist * mid_plies) / 1e6,
        "abandoned_retained_mb": abandoned_store / 1e6,
        "record_bytes_completed": record_completed, "record_gzip_completed": record_completed_gz,
        "archive_mb_per_day": archive_day / 1e6,
        "archive_gb_after_1_month": archive_day * 30 / 1e9,
        "archive_gb_after_12_months": archive_day * 365 / 1e9,
        "archive_gb_after_12_months_gzip": completed_per_day * record_completed_gz * 365 / 1e9,
        "egress_bytes_per_s": egress,
        "log_bytes_per_day": log_rate * 86400 * spec["duty_factor"],
    }


def sensitivity(m: dict, a: dict) -> list[dict]:
    rows = []
    for think in (5.0, 15.0, 30.0, 60.0):
        for spectate in (0.1, 0.2, 0.4, 0.6):
            mix = {"versus": 0.9 - spectate, "local": 0.1, "spectate": spectate}
            spec = {**SCENARIOS["small_launch"], "mix": mix}
            r = scenario("small_launch", spec, m, {**a, "think_s": think})
            rows.append({"think_s": think, "spectate_share": spectate, "ai_decisions_per_s": r["ai_decisions_per_s"],
                         "searches_in_flight_mean": r["searches_in_flight_mean"],
                         "searches_in_flight_p99": r["searches_in_flight_p99"],
                         "cpu_cores_total": r["cpu_cores_total"]})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    m = measured()
    results = {name: scenario(name, spec, m, ASSUME) for name, spec in SCENARIOS.items()}
    sens = sensitivity(m, ASSUME)
    for name, r in results.items():
        print(f"{name:15} games {r['active_games']:5} | AI/s {r['ai_decisions_per_s']:7.2f} (versus {r['ai_decisions_per_s_versus']:.2f}, "
              f"spectate {r['ai_decisions_per_s_spectate']:.2f}) | human/s {r['human_actions_per_s']:6.2f} | ordinary req/s "
              f"{r['ordinary_requests_per_s']:6.2f} | cores {r['cpu_cores_total']:6.1f} -> {r['cores_at_target_utilization']} at "
              f"{ASSUME['utilization_target']:.0%} | searches mean {r['searches_in_flight_mean']:.1f} p99 "
              f"{r['searches_in_flight_p99']} burst {r['searches_in_flight_burst']}")
    if args.save:
        print("wrote", write_result("capacity_model-m8a", {
            "experiment": "E12", "metadata": run_metadata(), "inputs": {"sizes": SIZES_FILE, "compute": COMPUTE_FILE,
                                                                        "assets": ASSETS_FILE},
            "measured": m, "assumptions": ASSUME, "scenarios": results, "sensitivity_small_launch": sens}))


if __name__ == "__main__":
    main()

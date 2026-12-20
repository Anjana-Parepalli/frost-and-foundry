"""Workload measurements for cloud capacity planning (milestone 8A, experiment E12).

Usage: python -m benchmarks.cloud_capacity [--phases sizes,assets,search,concurrency,load] [--label NAME]

Scratch measurements only. Nothing here is production persistence or a production
worker model: the "durable state" sizes come from a scratch JSON representation,
and the process pool exists only in this script. Phases run in order and stop
early once the wall-clock budget (default 8 minutes) is spent; skipped phases
are recorded in the output.
"""

from __future__ import annotations

import argparse
import gc
import gzip
import json
import os
import random
import resource
import statistics
import subprocess
import sys
import threading
import time
import tracemalloc
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from api.controller import (
    DIFFICULTIES, ENGINE_VERSION, GameRegistry, action_to_dict, play_ai_turn, submit_human_action,
)
from api.lab import EVIDENCE, RESULTS, lab_data
from api.record import game_record, record_text
from api.serialize import snapshot
from benchmarks.records import run_metadata, to_jsonable, write_result
from core.config import DEFAULT_CONFIG, Weather
from core.rules import advance_turn, apply_action, initial_state, is_round_boundary, weather_outcomes
from engine.agents import GreedyAgent, RandomAgent
from engine.evaluation import WINTER_WEIGHTS
from engine.presets import DIFFICULTY_ENGINE
from engine.search import search

ROOT = Path(__file__).resolve().parent.parent
CHECKPOINTS = (0, 20, 60, 120, 200)
POSITION_SEEDS = (3, 11)
POSITION_PLIES = (0, 7, 24, 45)
COMMANDER = DIFFICULTIES["commander"]["time_budget_s"]
MARSHAL = DIFFICULTIES["marshal"]["time_budget_s"]
PORT = 8011


def _default(value):
    """Sets (e.g. researched technologies) as sorted lists, for the scratch representation."""
    if isinstance(value, (set, frozenset)):
        return sorted(getattr(v, "name", v) for v in value)
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def dumps(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=_default)


def jbytes(obj) -> int:
    """UTF-8 bytes of compact JSON (FastAPI/Starlette responses are compact)."""
    return len(dumps(obj).encode())


def gz(data: bytes) -> int:
    return len(gzip.compress(data, compresslevel=6))


def jgz(obj) -> int:
    return gz(dumps(obj).encode())


def pct(values, q):
    values = sorted(values)
    if not values:
        return None
    k = (len(values) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def dist(values) -> dict:
    return {"n": len(values), "median": pct(values, 0.5), "p95": pct(values, 0.95), "max": max(values) if values else None,
            "mean": statistics.mean(values) if values else None}


def timed(fn, repeat=5) -> float:
    """Median wall seconds of ``fn()``."""
    out = []
    for _ in range(repeat):
        t = time.perf_counter()
        fn()
        out.append(time.perf_counter() - t)
    return statistics.median(out)


# --- positions -----------------------------------------------------------------------------


def winter_positions():
    """Current-rule decision states from two seeded greedy(winter)-vs-random games."""
    positions = []
    for game_seed in POSITION_SEEDS:
        weather_rng = random.Random(1000 + game_seed)
        agents = (GreedyAgent(seed=2 * game_seed, weights=WINTER_WEIGHTS), RandomAgent(seed=2 * game_seed + 1))
        state, ply = initial_state(DEFAULT_CONFIG), 0
        while state.result is None and ply <= max(POSITION_PLIES):
            if ply in POSITION_PLIES:
                positions.append((f"g{game_seed}p{ply}", state))
            after = apply_action(state, agents[state.active.value].choose(state))
            weather = None
            if is_round_boundary(after):
                outcomes = weather_outcomes(after)
                weather = weather_rng.choices([w for w, _ in outcomes], [p for _, p in outcomes])[0]
            state = advance_turn(after, weather)
            ply += 1
    return positions


def describe(name, state) -> dict:
    return {"position": name, "active": state.active.name, "weather": state.weather.name,
            "round": state.completed_rounds + 1, "coal": [inv[2] for inv in state.inventories]}


# --- phase: sizes ------------------------------------------------------------------------


def _scratch_state(game) -> dict:
    """Scratch durable representation (not a codec): everything needed to continue the game."""
    state = to_jsonable(game.state)
    config = state.pop("config")
    return {"state": state, "config": config, "rng": game.weather_rng.getstate(),
            "meta": {"id": game.id, "seed": game.seed, "seats": {p.name: s for p, s in game.seats.items()},
                     "revision": game.revision, "created": game.created, "resigned": None, "last_ai": game.last_ai}}


def _play_local(seed: int, max_plies: int):
    """A local (two-human) game driven by seeded random agents through the controller."""
    registry = GameRegistry()
    game = registry.create(seed=seed, mode="local")
    agents = (RandomAgent(seed=2 * seed), RandomAgent(seed=2 * seed + 1))
    commits = []
    while game.result is None and len(game.history) < max_plies:
        action = agents[game.state.active.value].choose(game.state)
        t = time.perf_counter()
        submit_human_action(game, game.revision, action_to_dict(action))
        commits.append(time.perf_counter() - t)
        yield game, commits


def _replay(game) -> tuple[float, bool]:
    """Rebuild the final state from the action log and realized weather; time it and check equality."""
    from api.controller import action_from_dict
    t = time.perf_counter()
    state = initial_state(game.state.config)
    for entry in game.history:
        after = apply_action(state, action_from_dict(entry["action"]))
        # A weather event is recorded for every draw, including unchanged weather.
        weather = next((e["to"] for e in entry["events"] if e["type"] == "weather"), None)
        state = advance_turn(after, Weather(weather) if weather is not None else None)
    elapsed = time.perf_counter() - t
    return elapsed, to_jsonable(state) == to_jsonable(game.state)


def _rng_restorable(game) -> bool:
    """Is the weather RNG recoverable from the seed and the number of draws (one random() per draw)?"""
    draws = sum(1 for e in game.history for x in e["events"] if x["type"] == "weather")
    rng = random.Random(game.seed)
    for _ in range(draws):
        rng.random()
    return rng.getstate() == game.weather_rng.getstate()


def phase_sizes() -> dict:
    # The first seed whose random game reaches the last checkpoint (else the longest game).
    lengths = {}
    for seed in range(40):
        plies = 0
        for game, _ in _play_local(seed, max(CHECKPOINTS)):
            plies = len(game.history)
        lengths[seed] = plies
        if plies >= max(CHECKPOINTS):
            break
    long_seed = max(lengths, key=lambda k: (lengths[k], -k))
    rows = [_measure(GameRegistry().create(seed=long_seed, mode="local"))]  # 0 plies
    commit_times: list[float] = []
    final = None
    for game, commits in _play_local(long_seed, max(CHECKPOINTS)):
        final, commit_times = game, commits
        if len(game.history) in CHECKPOINTS:
            rows.append(_measure(game))
    if final is not None and len(final.history) not in CHECKPOINTS:
        rows.append(_measure(final))  # the game ended between checkpoints
    # One real engine ply, to size the engine statistics carried in history and records.
    versus = GameRegistry().create(seed=1, mode="versus", human="black", ai_preset="recruit")
    play_ai_turn(versus, 0)
    engine_entry = versus.history[-1]
    human_like = {k: v for k, v in engine_entry.items() if k != "engine"}
    # Resident Python heap per game, by plies (tracemalloc; slows execution, so timings come from above).
    memory = []
    gc.collect()
    tracemalloc.start()
    base = tracemalloc.get_traced_memory()[0]
    fresh = [GameRegistry().create(seed=s, mode="local") for s in range(50)]
    gc.collect()
    fresh_bytes = (tracemalloc.get_traced_memory()[0] - base) / len(fresh)
    del fresh
    gc.collect()
    base = tracemalloc.get_traced_memory()[0]
    for game, _ in _play_local(long_seed, max(CHECKPOINTS)):
        if len(game.history) in CHECKPOINTS[1:]:
            gc.collect()
            memory.append({"plies": len(game.history), "traced_bytes": tracemalloc.get_traced_memory()[0] - base})
    tracemalloc.stop()
    return {
        "game": {"mode": "local", "agents": "random v random (seeded)", "seed": long_seed,
                 "seed_lengths_tried": lengths,
                 "note": "first seed from 0 whose random game reached 200 plies (else the longest)"},
        "checkpoints": rows,
        "commit_s": dist(commit_times),
        "engine_history_entry_bytes": jbytes(engine_entry),
        "engine_fields_bytes": jbytes(engine_entry) - jbytes(human_like),
        "memory": {"method": "tracemalloc traced Python allocations (not RSS)",
                   "fresh_game_bytes": fresh_bytes, "by_plies": memory},
    }


def _measure(game) -> dict:
    snap = snapshot(game)
    record = game_record(game)
    text = record_text(record).encode()
    scratch = _scratch_state(game)
    actions_only = [{"a": e["action"], "w": next((x["to"] for x in e["events"] if x["type"] == "weather"), None)}
                    for e in game.history]
    replay_s, replay_ok = _replay(game)
    return {
        "plies": len(game.history),
        "rounds": game.state.completed_rounds,
        "result": game.result,
        "snapshot_bytes": jbytes(snap), "snapshot_gzip": jgz(snap),
        "snapshot_s": timed(lambda: json.dumps(snapshot(game))),
        "record_json_bytes": jbytes(record), "record_json_gzip": jgz(record),
        "record_s": timed(lambda: json.dumps(game_record(game))),
        "record_text_bytes": len(text), "record_text_gzip": gz(text),
        "history_bytes": jbytes(game.history), "history_gzip": jgz(game.history),
        "scratch_state_bytes": jbytes(scratch["state"]), "scratch_config_bytes": jbytes(scratch["config"]),
        "scratch_rng_bytes": jbytes(scratch["rng"]), "scratch_meta_bytes": jbytes(scratch["meta"]),
        "scratch_total_bytes": jbytes(scratch) + jbytes(game.history),
        "scratch_total_gzip": jgz({"s": scratch, "h": game.history}),
        "action_log_bytes": jbytes(actions_only),
        "replay_s": replay_s, "replay_matches": replay_ok,
        "rng_restorable_from_seed_and_draws": _rng_restorable(game),
    }


# --- phase: assets ------------------------------------------------------------------------


def phase_assets() -> dict:
    dist_dir = ROOT / "frontend" / "dist"
    files = []
    for path in sorted(p for p in dist_dir.rglob("*") if p.is_file()):
        data = path.read_bytes()
        files.append({"file": str(path.relative_to(dist_dir)), "bytes": len(data), "gzip": gz(data)})
    t = time.perf_counter()
    lab = lab_data()
    lab_s = time.perf_counter() - t
    evidence = sorted((RESULTS / name).stat().st_size for name in EVIDENCE)
    results_all = [p.stat().st_size for p in RESULTS.iterdir() if p.is_file()]
    return {
        "frontend": files,
        "frontend_total": {"bytes": sum(f["bytes"] for f in files), "gzip": sum(f["gzip"] for f in files)},
        "brotli": "not measured (no brotli module installed)",
        "lab_payload": {"bytes": jbytes(lab), "gzip": jgz(lab), "compute_s_in_process": lab_s},
        "lab_evidence_files": {"count": len(evidence), "bytes_total": sum(evidence), "bytes_max": max(evidence)},
        "benchmark_results_dir": {"files": len(results_all), "bytes_total": sum(results_all)},
    }


# --- phase: isolated search ----------------------------------------------------------------


def _one_search(state, budget: float) -> dict:
    config = replace(DIFFICULTY_ENGINE, time_budget_s=budget, max_nodes=None)
    c0, w0 = time.thread_time(), time.perf_counter()
    r = search(state, config)
    wall, cpu = time.perf_counter() - w0, time.thread_time() - c0
    return {"wall_s": wall, "thread_cpu_s": cpu, "completed_depth": r.completed_depth, "nodes": r.nodes,
            "nodes_per_s": r.nodes / wall, "timed_out": r.timed_out, "fallback": r.fallback,
            "overrun_s": wall - budget}


def phase_search(positions) -> dict:
    rows = []
    for preset, spec in DIFFICULTIES.items():
        for name, state in positions:
            rows.append({"preset": preset, "budget_s": spec["time_budget_s"], **describe(name, state),
                         **_one_search(state, spec["time_budget_s"])})
    gc.collect()
    tracemalloc.start()
    peaks = []
    for name, state in (positions[0], positions[3]):
        tracemalloc.reset_peak()
        before = tracemalloc.get_traced_memory()[0]
        r = _one_search(state, COMMANDER)
        peaks.append({"position": name, "peak_bytes_above_baseline": tracemalloc.get_traced_memory()[1] - before,
                      "nodes_under_tracing": r["nodes"], "completed_depth": r["completed_depth"]})
    tracemalloc.stop()
    return {"rows": rows, "search_peak_memory": {
        "method": "tracemalloc peak during a Commander search; tracing slows search, so fewer nodes are visited",
        "rows": peaks}}


# --- phase: concurrency (scratch: threads as in the API, and a bounded process pool) -----------

_POOL_POSITIONS = None


def _pool_init():
    global _POOL_POSITIONS
    _POOL_POSITIONS = winter_positions()


def _pool_search(index: int, budget: float) -> dict:
    name, state = _POOL_POSITIONS[index]
    return {"position": name, **_one_search(state, budget)}


def _pool_noop() -> int:
    return os.getpid()


def _cpu_self() -> float:
    u = resource.getrusage(resource.RUSAGE_SELF)
    return u.ru_utime + u.ru_stime


def _thread_round(positions, n: int, budget: float, offset: int) -> dict:
    results: list[dict | None] = [None] * n
    barrier = threading.Barrier(n)

    def work(i):
        name, state = positions[(offset + i) % len(positions)]
        barrier.wait()
        results[i] = {"position": name, **_one_search(state, budget)}

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    c0, w0 = _cpu_self(), time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - w0
    return {"wall_s": wall, "process_cpu_s": _cpu_self() - c0, "searches": results}


def _pool_round(pool, positions, n: int, budget: float, offset: int) -> dict:
    w0 = time.perf_counter()
    done: dict[int, float] = {}
    futures = []
    for i in range(n):
        f = pool.submit(_pool_search, (offset + i) % len(positions), budget)
        submitted = time.perf_counter()
        f.add_done_callback(lambda _f, i=i: done.__setitem__(i, time.perf_counter()))
        futures.append((submitted, f))
    searches = []
    for i, (submitted, f) in enumerate(futures):
        r = f.result()
        while i not in done:  # the callback may run just after result() returns
            time.sleep(0.001)
        r["client_latency_s"] = done[i] - submitted  # submit to result, including IPC
        searches.append(r)
    return {"wall_s": time.perf_counter() - w0, "searches": searches}


def phase_concurrency(positions, levels=(1, 2, 4, 8), rounds=2, marshal_levels=(1, 4)) -> dict:
    import pickle
    try:
        pickle.dumps(positions[0][1])
        picklable = True
        pickle_error = None
    except Exception as exc:  # GameConfig holds MappingProxyType
        picklable, pickle_error = False, f"{type(exc).__name__}: {exc}"
    state_json = dumps(to_jsonable(positions[3][1]))
    encode_s = timed(lambda: dumps(to_jsonable(positions[3][1])), repeat=20)
    runs = []
    plans = [(COMMANDER, levels, rounds), (MARSHAL, marshal_levels, 1)]
    for budget, lvls, rnds in plans:
        for n in lvls:
            for r in range(rnds):
                runs.append({"model": "threads", "budget_s": budget, "concurrency": n, "round": r,
                             **_thread_round(positions, n, budget, offset=r * n)})
    for budget, lvls, rnds in plans:
        for n in lvls:
            t = time.perf_counter()
            with ProcessPoolExecutor(max_workers=n, initializer=_pool_init) as pool:
                warm = [pool.submit(_pool_noop) for _ in range(n)]
                pids = {f.result() for f in warm}
                startup = time.perf_counter() - t
                for r in range(rnds):
                    runs.append({"model": "processes", "budget_s": budget, "concurrency": n, "round": r,
                                 "pool_startup_s": startup, "workers_seen_at_warmup": len(pids),
                                 **_pool_round(pool, positions, n, budget, offset=r * n)})
    return {"state_picklable": picklable, "pickle_error": pickle_error,
            "state_json_bytes": len(state_json.encode()), "state_json_encode_s": encode_s,
            "start_method": __import__("multiprocessing").get_start_method(), "runs": runs}


# --- phase: live API over loopback HTTP ------------------------------------------------------


def _rss_kb(pid: int) -> int:
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout.strip())


def _cpu_s(pid: int) -> float:
    out = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    parts = out.split(":")  # [[hh:]mm:]ss.cc
    seconds = 0.0
    for p in parts:
        seconds = seconds * 60 + float(p)
    return seconds


def phase_load() -> dict:
    import httpx
    env = dict(os.environ)
    server = subprocess.Popen([str(ROOT / ".venv/bin/uvicorn"), "api.app:app", "--port", str(PORT), "--log-level", "warning"],
                              cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{PORT}"
    out: dict = {"server": "uvicorn, 1 process, default threadpool; loopback HTTP from the same machine"}
    try:
        client = httpx.Client(base_url=base, timeout=30)
        for _ in range(100):
            try:
                client.get("/api/presets")
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        pid = server.pid
        out["rss_kb_idle"] = _rss_kb(pid)

        def sample(label, fn, n):
            c0 = _cpu_s(pid)
            lat = []
            r = None
            for _ in range(n):
                t = time.perf_counter()
                r = fn()
                lat.append(time.perf_counter() - t)
                assert r.status_code == 200, (label, r.status_code, r.text[:200])
            return {"endpoint": label, **dist(lat), "server_cpu_s_per_request": (_cpu_s(pid) - c0) / n,
                    "response_bytes": len(r.content) if r is not None else None}

        latency = [sample("GET /api/presets", lambda: client.get("/api/presets"), 50)]
        created = []
        latency.append(sample("POST /api/games (local)", lambda: created.append(
            client.post("/api/games", json={"mode": "local", "seed": len(created)})) or created[-1], 50))
        game_id = created[0].json()["id"]
        latency.append(sample("GET /api/games/{id}", lambda: client.get(f"/api/games/{game_id}"), 50))
        rng = random.Random(5)
        current = {"snap": client.get(f"/api/games/{game_id}").json()}

        def act():
            snap = current["snap"]
            if snap["result"] is not None:
                snap = current["snap"] = client.post("/api/games", json={"mode": "local", "seed": 77}).json()
            action = dict(rng.choice(snap["legal_actions"]))
            action.pop("coal", None)
            r = client.post(f"/api/games/{snap['id']}/actions", json={"revision": snap["revision"], "action": action})
            current["snap"] = r.json()
            return r

        latency.append(sample("POST /api/games/{id}/actions", act, 60))
        played = current["snap"]["id"]
        latency.append(sample("GET /api/games/{id}/record", lambda: client.get(f"/api/games/{played}/record"), 30))
        latency.append(sample("GET /api/games/{id}/record.txt", lambda: client.get(f"/api/games/{played}/record.txt"), 30))
        latency.append(sample("GET /api/lab", lambda: client.get("/api/lab"), 10))
        out["latency_idle"] = latency
        out["record_game_plies"] = len(client.get(f"/api/games/{played}/record").json()["plies"])
        rss_before = _rss_kb(pid)
        for i in range(100):
            client.post("/api/games", json={"mode": "local", "seed": 1000 + i})
        out["rss_kb_after_100_more_local_games"] = _rss_kb(pid)
        out["rss_kb_per_fresh_game"] = (out["rss_kb_after_100_more_local_games"] - rss_before) / 100

        # Load: 4 concurrent AI loops (the admission limit) while probing cheap endpoints.
        def spectate():
            return client.post("/api/games", json={"mode": "spectate", "ai": "commander"}).json()

        stop = threading.Event()
        probes = {"idle": [], "load": []}
        phase = {"name": "idle"}

        def probe():
            pc = httpx.Client(base_url=base, timeout=30)
            while not stop.is_set():
                t = time.perf_counter()
                pc.get(f"/api/games/{game_id}")
                probes[phase["name"]].append(time.perf_counter() - t)
                time.sleep(0.1)

        decisions = []

        def ai_loop():
            wc = httpx.Client(base_url=base, timeout=60)
            snap = spectate()
            while not stop.is_set():
                t = time.perf_counter()
                r = wc.post(f"/api/games/{snap['id']}/ai-move", json={"revision": snap["revision"]})
                latency_s = time.perf_counter() - t
                if r.status_code != 200:
                    decisions.append({"status": r.status_code, "latency_s": latency_s, "detail": r.json().get("detail")})
                    snap = spectate()
                    continue
                snap = r.json()
                ai = snap["last_ai"]
                decisions.append({"status": 200, "latency_s": latency_s, "elapsed_s": ai["elapsed_s"],
                                  "completed_depth": ai["completed_depth"], "nodes": ai["nodes"],
                                  "fallback": ai.get("fallback", False)})
                if snap["result"] is not None:
                    snap = spectate()

        prober = threading.Thread(target=probe)
        prober.start()
        time.sleep(3)
        c0, w0 = _cpu_s(pid), time.perf_counter()
        phase["name"] = "load"
        loops = [threading.Thread(target=ai_loop) for _ in range(4)]
        for t in loops:
            t.start()
        time.sleep(8)
        stop.set()
        for t in loops + [prober]:
            t.join()
        out["load"] = {
            "description": "4 spectate games (Commander), each requesting its next AI move as soon as the last returns",
            "duration_s": time.perf_counter() - w0,
            "server_cpu_cores": (_cpu_s(pid) - c0) / (time.perf_counter() - w0),
            "probe_idle": dist(probes["idle"]), "probe_load": dist(probes["load"]),
            "decisions": decisions,
            "rss_kb_after": _rss_kb(pid),
        }

        # Admission: 8 simultaneous AI requests against 4 search slots.
        games = [spectate() for _ in range(8)]
        barrier = threading.Barrier(8)
        burst: list[dict] = [{} for _ in range(8)]

        def one(i):
            wc = httpx.Client(base_url=base, timeout=60)
            barrier.wait()
            t = time.perf_counter()
            r = wc.post(f"/api/games/{games[i]['id']}/ai-move", json={"revision": games[i]["revision"]})
            lat = time.perf_counter() - t
            body = r.json()
            burst[i] = {"status": r.status_code, "latency_s": lat,
                        "elapsed_s": body["last_ai"]["elapsed_s"] if r.status_code == 200 else None,
                        "completed_depth": body["last_ai"]["completed_depth"] if r.status_code == 200 else None}

        threads = [threading.Thread(target=one, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        out["admission_burst"] = {"requests": 8, "slots": 4, "results": burst}
        out["rss_kb_final"] = _rss_kb(pid)
    finally:
        server.terminate()
        server.wait(timeout=10)
    return out


# --- main ----------------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phases", default="sizes,assets,search,concurrency,load")
    parser.add_argument("--label", default="m8a")
    parser.add_argument("--budget-s", type=float, default=480.0)
    args = parser.parse_args()
    start = time.perf_counter()
    payload = {"experiment": "E12", "metadata": run_metadata(), "command": " ".join(sys.argv),
               "hardware": _hardware(), "engine_version": ENGINE_VERSION, "ruleset": DEFAULT_CONFIG.ruleset,
               "engine": to_jsonable(replace(DIFFICULTY_ENGINE, time_budget_s=None)),
               "difficulties": DIFFICULTIES, "position_seeds": POSITION_SEEDS, "position_plies": POSITION_PLIES,
               "phases": {}, "phase_seconds": {}, "skipped": []}
    positions = winter_positions()
    payload["positions"] = [describe(n, s) for n, s in positions]
    for phase in args.phases.split(","):
        if time.perf_counter() - start > args.budget_s:
            payload["skipped"].append(phase)
            print("skipped", phase, "(budget spent)")
            continue
        t = time.perf_counter()
        runner = {"sizes": phase_sizes, "assets": phase_assets, "search": lambda: phase_search(positions),
                  "concurrency": lambda: phase_concurrency(positions), "load": phase_load}[phase]
        try:
            payload["phases"][phase] = runner()
        except Exception as exc:  # keep the other phases' results; record the failure
            payload["phases"][phase] = {"error": f"{type(exc).__name__}: {exc}"}
            print("phase failed:", phase, exc, flush=True)
        payload["phase_seconds"][phase] = time.perf_counter() - t
        print(f"{phase}: {payload['phase_seconds'][phase]:.1f}s", flush=True)
    payload["total_seconds"] = time.perf_counter() - start
    print("wrote", write_result(f"cloud_capacity-{args.label}", payload))


def _hardware() -> dict:
    def sysctl(key):
        try:
            return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True).stdout.strip()
        except OSError:
            return "unknown"
    return {"cpu": sysctl("machdep.cpu.brand_string"), "logical_cpus": os.cpu_count(),
            "physical_cpus": sysctl("hw.physicalcpu"), "memory_bytes": sysctl("hw.memsize")}


if __name__ == "__main__":
    main()

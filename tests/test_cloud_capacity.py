"""Milestone 8A benchmark helpers: the capacity model's arithmetic and the durability checks behind E12."""

import math

import pytest

from benchmarks.capacity_model import ASSUME, poisson_quantile, scenario
from benchmarks.cloud_capacity import _play_local, _replay, _rng_restorable, dist, pct


def test_percentiles_interpolate():
    assert pct([1, 2, 3, 4, 5], 0.5) == 3
    assert pct([0, 10], 0.95) == pytest.approx(9.5)
    d = dist([0.1, 0.2, 0.3])
    assert d["n"] == 3 and d["max"] == 0.3 and d["median"] == pytest.approx(0.2)


def test_poisson_quantile_matches_the_cumulative_distribution():
    assert poisson_quantile(0.0, 0.99) == 0
    k = poisson_quantile(4.3, 0.99)
    cdf = lambda n: sum(math.exp(-4.3) * 4.3**i / math.factorial(i) for i in range(n + 1))  # noqa: E731
    assert cdf(k) >= 0.99 > cdf(k - 1)


def _measured(budget_cpu=1.0):
    return {
        "search_cpu_s": {d: budget_cpu for d in ("recruit", "commander", "general", "marshal")},
        "search_wall_s": {d: 1.0 for d in ("recruit", "commander", "general", "marshal")},
        "cpu_action_s": 0.0, "cpu_snapshot_s": 0.0, "cpu_create_s": 0.0, "cpu_record_s": 0.0, "cpu_lab_s": 0.0,
        "cpu_presets_s": 0.0, "snapshot_bytes": (1000, 10), "snapshot_gzip": (100, 1), "record_bytes": (500, 10),
        "record_gzip": (50, 1), "history_bytes_per_ply": 10, "state_bytes": 100, "rng_bytes": 0, "config_bytes": 0,
        "memory_game_bytes": (1000, 10), "rss_baseline_kb": 0, "frontend_gzip": 0, "frontend_bytes": 0,
        "lab_gzip": 0, "lab_bytes": 0,
    }


def test_scenario_rates_follow_the_documented_equations():
    a = {**ASSUME, "think_s": 9.0, "spectate_delay_s": 1.0, "client_overhead_s": 0.0}
    spec = {"active_games": 10, "mix": {"versus": 0.5, "local": 0.0, "spectate": 0.5}, "duty_factor": 1.0,
            "lab_visit_rate": 0.0, "burst_factor": 1.0}
    r = scenario("t", spec, _measured(), a)
    # Versus cycle 9 + 1 = 10 s; spectate cycle 1 + 1 = 2 s.
    assert r["ai_decisions_per_s_versus"] == pytest.approx(5 / 10)
    assert r["ai_decisions_per_s_spectate"] == pytest.approx(5 / 2)
    assert r["human_actions_per_s"] == pytest.approx(5 / 10)
    # One core-second per search: CPU demand equals AI decisions/s; Little's law L = lambda * W.
    assert r["cpu_cores_total"] == pytest.approx(3.0)
    assert r["searches_in_flight_mean"] == pytest.approx(3.0)
    assert r["storage_writes_per_s"] == pytest.approx(2 * (0.5 + 3.0))


def test_spectating_costs_more_cpu_than_playing():
    spec = {"active_games": 10, "duty_factor": 1.0, "lab_visit_rate": 0.0, "burst_factor": 1.0}
    versus = scenario("v", {**spec, "mix": {"versus": 1.0, "local": 0.0, "spectate": 0.0}}, _measured(), ASSUME)
    watch = scenario("s", {**spec, "mix": {"versus": 0.0, "local": 0.0, "spectate": 1.0}}, _measured(), ASSUME)
    assert watch["cpu_cores_total"] > 5 * versus["cpu_cores_total"]


def test_action_log_replay_and_rng_restore_reproduce_a_session():
    game = None
    for game, _ in _play_local(seed=4, max_plies=24):
        pass
    assert game is not None and len(game.history) > 0
    elapsed, matches = _replay(game)
    assert matches and elapsed >= 0
    assert _rng_restorable(game)

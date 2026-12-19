"""The frozen baseline configuration reproduces the engine at f8cdd99 exactly."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from api.controller import action_to_dict
from engine.presets import BASELINE
from engine.search import search
from tests.baseline_positions import baseline_positions

GOLDEN = json.loads((Path(__file__).parent / "data" / "boreas_baseline_f8cdd99.json").read_text())
POSITIONS = dict(baseline_positions())


@pytest.mark.parametrize("case", GOLDEN["cases"], ids=lambda c: f"{c['position']}-{c['weather_model']}")
def test_baseline_reproduces_recorded_decisions(case):
    config = replace(BASELINE, time_budget_s=None, max_nodes=GOLDEN["max_nodes"], weather_model=case["weather_model"])
    result = search(POSITIONS[case["position"]], config)
    assert action_to_dict(result.action) == case["action"]
    assert result.value == pytest.approx(case["value"])
    assert (result.nodes, result.completed_depth, result.evaluations, result.chance_outcomes) == (
        case["nodes"], case["completed_depth"], case["evaluations"], case["chance_outcomes"])

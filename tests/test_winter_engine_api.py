"""Boreas, the API and game records under the winter economy (milestone 7)."""

import os
from dataclasses import replace

import pytest

os.environ.setdefault("FROST_FOUNDRY_NO_FRONTEND", "1")

from fastapi.testclient import TestClient  # noqa: E402

from api.app import app, registry  # noqa: E402
from core.board import Player, parse_square  # noqa: E402
from core.config import LEGACY_CONFIG, Weather  # noqa: E402
from core.rules import advance_turn, apply_action, is_in_check, legal_actions  # noqa: E402
from core.state import Move  # noqa: E402
from engine.evaluation import IMPROVED_WEIGHTS, WINTER_WEIGHTS, evaluate  # noqa: E402
from engine.presets import IMPROVED, VARIANTS  # noqa: E402
from engine.search import _order_tactical, search  # noqa: E402
from tests.baseline_positions import baseline_positions  # noqa: E402
from tests.helpers import make_state  # noqa: E402

W, B = Player.WHITE, Player.BLACK
client = TestClient(app)
FAST = pytest.mark.usefixtures("fast_ai")
mv = Move.from_uci


def stock(coal, gold=50, iron=30):
    return (gold, iron, coal)


# --- evaluation ------------------------------------------------------------------------

FRAME = {"a1": "K", "d4": "R", "h8": "k", "a7": "p"}


def test_cold_exposure_is_penalized_nonlinearly_but_never_like_a_loss():
    base = make_state(FRAME, inventories=(stock(20), stock(20)))
    values = [evaluate(replace(base, exposure=(level, 0)), W, WINTER_WEIGHTS) for level in range(3)]
    assert values[0] > values[1] > values[2]
    assert values[1] - values[2] > 2 * (values[0] - values[1])  # critical is much worse than cold
    critical_broke = replace(base, exposure=(2, 0), inventories=(stock(0), stock(20)), weather=Weather.BLIZZARD)
    value = evaluate(critical_broke, W, WINTER_WEIGHTS)
    assert values[0] - value > 20  # freezing next turn is a serious threat ...
    assert abs(value) < WINTER_WEIGHTS.win / 2  # ... but not a terminal result


def test_stranded_pieces_lower_the_evaluation():
    fuelled = make_state(FRAME, weather=Weather.BLIZZARD, inventories=(stock(3), stock(20)))
    stranded = replace(fuelled, inventories=(stock(2), stock(20)))  # a Blizzard rook move costs 3
    gap = evaluate(fuelled, W, WINTER_WEIGHTS) - evaluate(stranded, W, WINTER_WEIGHTS)
    without = evaluate(fuelled, W, replace(WINTER_WEIGHTS, stranded=0.0)) - evaluate(
        stranded, W, replace(WINTER_WEIGHTS, stranded=0.0))
    assert gap - without == pytest.approx(WINTER_WEIGHTS.stranded * 5)


def test_winter_terms_vanish_under_legacy_rules():
    for _, state in baseline_positions()[:6]:
        assert state.config is LEGACY_CONFIG
        for player in Player:
            assert evaluate(state, player, WINTER_WEIGHTS) == pytest.approx(evaluate(state, player, IMPROVED_WEIGHTS))


# --- search ----------------------------------------------------------------------------


def low_coal():
    return make_state({"a1": "K", "d4": "Q", "c3": "N", "h8": "k", "a7": "p", "e5": "p"}, weather=Weather.BLIZZARD,
                      inventories=(stock(2), stock(20)))


@pytest.mark.parametrize("model", ["stochastic", "persist", "hybrid"])
def test_search_returns_legal_actions_without_mutating_the_root(model):
    state = low_coal()
    config = replace(IMPROVED, weather_model=model, time_budget_s=None, max_nodes=300)
    result = search(state, config)
    assert result.action in legal_actions(state)
    assert state == low_coal()
    tiny = search(state, replace(config, max_nodes=1))  # no iteration completes: legal fallback
    assert tiny.action in legal_actions(state)


def test_fuel_aware_ordering_keeps_captures_and_every_check_evasion():
    # 2 coal in a Blizzard: the knight's capture costs everything that is left.
    target = make_state({"a1": "K", "c3": "N", "h8": "k", "d5": "p"}, weather=Weather.BLIZZARD,
                        inventories=(stock(2), stock(20)))
    take = mv("c3d5")
    ordered = _order_tactical(target, legal_actions(target), IMPROVED, 3, lambda: None)
    assert take in ordered and ordered[0] == take
    checked = make_state({"a1": "K", "b3": "N", "d4": "R", "h1": "r", "h8": "k"}, inventories=(stock(2), stock(20)))
    assert is_in_check(checked, W)
    evasions = legal_actions(checked)
    ordered = _order_tactical(checked, evasions, IMPROVED, 1, lambda: None)
    assert set(ordered) == set(evasions)


def test_versioned_presets():
    assert VARIANTS["boreas"] is IMPROVED and IMPROVED.fuel_aware and IMPROVED.weights is WINTER_WEIGHTS
    assert VARIANTS["boreas-m6"].weights is IMPROVED_WEIGHTS and not VARIANTS["boreas-m6"].fuel_aware


# --- API -------------------------------------------------------------------------------


def new_game(**kw):
    r = client.post("/api/games", json={"seed": 7, "ai": "recruit", **kw})
    assert r.status_code == 200
    return r.json()


def fetch(game):
    return client.get(f"/api/games/{game['id']}").json()


@FAST
def test_snapshot_exposes_fuel_exposure_and_heating_outlook():
    g = new_game()
    # No White piece attacks a deposit, so White's next income is the 1 passive coal.
    registry.get(g["id"]).state = make_state(
        {"a1": "K", "h1": "Q", "e2": "P", "h8": "k"}, weather=Weather.SNOWFALL, inventories=(stock(2), stock(20)))
    g = fetch(g)
    assert g["movement_cost"] == {"pawn": 1, "knight": 1, "bishop": 1, "rook": 2, "queen": 3, "king": 0}
    moves = {(a["from"], a["to"]): a["coal"] for a in g["legal_actions"] if a["type"] == "move"}
    assert moves[("e2", "e3")] == 1 and moves[("a1", "b1")] == 0
    assert all(src != "h1" for src, _ in moves)  # a Snowfall queen move costs 3
    lacking = {(a["from"], a["to"]): a["coal"] for a in g["unaffordable_moves"]}
    assert lacking[("h1", "h5")] == 3 and all(src == "h1" for src, _ in lacking)
    white = g["players"]["white"]
    assert white["exposure"] == {"level": 0, "threshold": 3, "name": "warm"}
    assert white["heating_now"] == 3
    outlook = white["heating_outlook"]
    assert outlook["available"] == 2 + 1 and outlook["freezes_if_unpaid"] is False
    assert outlook["unheated_turns_to_freeze"] == 3
    # From Snowfall: Clear (2 coal), Snowfall (3) or Blizzard (4, p = 0.25) heating against 3 coal.
    assert outlook["p_unpaid"] == pytest.approx(0.25)
    assert [c["heating"] for c in outlook["costs"]] == [2, 3, 4]
    assert g["config"]["exposure_threshold"] == 3 and g["config"]["ruleset"] == "winter-economy-1"


@FAST
def test_unaffordable_move_is_rejected_by_the_api_without_side_effects():
    g = new_game()
    session = registry.get(g["id"])
    session.state = make_state({"a1": "K", "d4": "Q", "h8": "k"}, weather=Weather.BLIZZARD, inventories=(stock(3), stock(20)))
    before = fetch(g)
    r = client.post(f"/api/games/{g['id']}/actions",
                    json={"revision": before["revision"], "action": {"type": "move", "from": "d4", "to": "d5"}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "illegal"
    after = fetch(g)
    assert after["revision"] == before["revision"] and after["history"] == before["history"]
    assert after["players"] == before["players"]


@FAST
def test_history_and_record_carry_fuel_and_exposure_events():
    g = new_game(mode="local")
    session = registry.get(g["id"])
    session.state = make_state({"a1": "K", "d4": "R", "h8": "k"}, active=B, weather=Weather.SNOWFALL,
                               inventories=(stock(1), stock(20)))
    g = fetch(g)
    g = client.post(f"/api/games/{g['id']}/actions",
                    json={"revision": g["revision"], "action": {"type": "move", "from": "h8", "to": "g8"}}).json()
    events = g["history"][-1]["events"]
    cold = next(e for e in events if e["type"] == "exposure")
    assert cold["token"] == "K@a1 cold" and cold["to"] == 1 and cold["threshold"] == 3
    g = client.post(f"/api/games/{g['id']}/actions",
                    json={"revision": g["revision"], "action": {"type": "move", "from": "d4", "to": "d5"}}).json()
    fuel = next(e for e in g["history"][-1]["events"] if e["type"] == "fuel")
    assert fuel["coal"] == 2 and fuel["token"] is None
    record = client.get(f"/api/games/{g['id']}/record").json()
    assert record["final"]["exposure"] == {"white": 1, "black": 0}
    assert any(e["type"] == "exposure" for p in record["plies"] for e in p["events"])
    text = client.get(f"/api/games/{g['id']}/record.txt").text
    assert "[K@a1 cold]" in text and "winter-economy-1" in text


def test_legacy_states_still_play_through_the_rules():
    state = make_state({"a1": "K", "d4": "Q", "h8": "k"}, weather=Weather.BLIZZARD, inventories=(stock(0), stock(20)),
                       config=LEGACY_CONFIG)
    nxt = advance_turn(apply_action(state, mv("d4d5")))
    assert nxt.inventories[W.value][2] == 0 and nxt.piece_at(parse_square("d5")) is not None

"""Game modes: human v Boreas (default), two humans on one device, Boreas v Boreas.

All modes share one controller, one authoritative simulation and the same
revision, seat and concurrency checks.
"""

import warnings
from dataclasses import replace

warnings.filterwarnings("ignore", category=DeprecationWarning)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.app import app, registry  # noqa: E402
from core.board import Player  # noqa: E402
from core.state import GameResult, TerminalReason  # noqa: E402

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("fast_ai")  # greedy moves behind the real preset ids


def create(**kw):
    r = client.post("/api/games", json={"seed": 5, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def act(g, action, revision=None):
    return client.post(f"/api/games/{g['id']}/actions",
                       json={"revision": g["revision"] if revision is None else revision, "action": action})


def ai(g):
    route = "spectate-move" if g["mode"] == "spectate" else "ai-move"
    return client.post(f"/api/games/{g['id']}/{route}", json={"revision": g["revision"]})


def resign(g):
    return client.post(f"/api/games/{g['id']}/resign", json={"revision": g["revision"]})


def move(a, b):
    return {"type": "move", "from": a, "to": b}


def code(r):
    return r.status_code, r.json()["detail"]["code"]


def test_human_versus_boreas_is_the_default():
    g = create()
    assert g["mode"] == "versus" and g["human"] == "white"
    assert g["seats"] == {"white": {"type": "human"},
                          "black": {"type": "ai", "preset": "commander", "label": g["ai"]["label"]}}
    assert g["awaiting"] == "human" and g["legal_actions"]
    assert code(ai(g)) == (409, "not_your_turn")


def test_local_players_alternate_through_the_same_validation():
    g = create(mode="local")
    assert g["mode"] == "local" and g["ai"] is None and g["awaiting"] == "human"
    assert code(ai(g)) == (409, "wrong_mode")  # no engine seat: the AI route serves versus games only
    g = act(g, move("e2", "e4")).json()
    assert g["active"] == "black" and g["awaiting"] == "human"
    assert all(a["from"][1] in "78" for a in g["legal_actions"] if a["type"] == "move")
    assert code(act(g, move("e4", "e5"))) == (422, "illegal")  # White's piece on Black's turn
    assert code(act(g, move("e7", "e5"), revision=g["revision"] - 1)) == (409, "stale")
    g = act(g, move("e7", "e5")).json()
    assert [h["actor"] for h in g["history"]] == ["human", "human"] and g["completed_rounds"] == 1
    # Between two humans the side to move resigns.
    g = resign(g).json()
    assert g["result"] == {"winner": "black", "reason": "resignation"} and g["awaiting"] is None


def test_spectated_engines_alternate_and_humans_cannot_act():
    g = create(mode="spectate", ai="general", black_ai="recruit")
    assert g["mode"] == "spectate" and g["awaiting"] == "ai" and g["legal_actions"] == []
    assert g["seats"]["white"]["preset"] == "general" and g["seats"]["black"]["preset"] == "recruit"
    assert code(act(g, move("e2", "e4"))) == (409, "not_your_turn")
    assert code(resign(g)) == (409, "not_your_turn")
    for _ in range(3):
        r = ai(g)
        assert r.status_code == 200
        g = r.json()
    assert [h["player"] for h in g["history"]] == ["white", "black", "white"]
    assert [h["engine"]["preset"] for h in g["history"]] == ["general", "recruit", "general"]
    assert g["last_ai"]["player"] == "white" and g["last_ai"]["agent"] == "general"
    record = client.get(f"/api/games/{g['id']}/record").json()
    assert record["mode"] == "spectate" and {p["type"] for p in record["players"].values()} == {"engine"}
    assert '[Mode "spectate"]' in client.get(f"/api/games/{g['id']}/record.txt").text


def test_automatic_play_cannot_continue_after_the_game_ends():
    g = create(mode="spectate", ai="recruit")
    game = registry.get(g["id"])
    game.state = replace(game.state, result=GameResult(Player.WHITE, TerminalReason.CHECKMATE))
    g = client.get(f"/api/games/{g['id']}").json()
    assert g["awaiting"] is None
    assert code(ai(g)) == (409, "game_over")


def test_overlapping_engine_requests_are_refused():
    g = create(mode="spectate", ai="recruit")
    game = registry.get(g["id"])
    assert game.lock.acquire(blocking=False)  # a search already in progress
    try:
        assert code(ai(g)) == (409, "busy")
    finally:
        game.lock.release()
    assert ai(g).status_code == 200


def test_invalid_game_requests_are_rejected():
    for body in ({"mode": "online"}, {"mode": "spectate", "black_ai": "deep-blue"}, {"human": "red"}):
        assert client.post("/api/games", json=body).status_code == 422
    g = create(mode="local")
    bad = client.post(f"/api/games/{g['id']}/actions", json={"revision": 0, "action": {"type": "teleport"}})
    assert bad.status_code == 422


def test_each_ai_route_serves_only_its_own_mode():
    versus = create(ai="recruit")
    watch = create(mode="spectate", ai="recruit")
    wrong = client.post(f"/api/games/{versus['id']}/spectate-move", json={"revision": 0})
    assert code(wrong) == (409, "wrong_mode")
    wrong = client.post(f"/api/games/{watch['id']}/ai-move", json={"revision": 0})
    assert code(wrong) == (409, "wrong_mode")
    assert client.get(f"/api/games/{watch['id']}").json()["revision"] == 0

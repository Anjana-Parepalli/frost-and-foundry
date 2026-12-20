import random
import warnings

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)
from fastapi.testclient import TestClient  # noqa: E402

from api.app import app, registry  # noqa: E402
from core.board import PieceType, Player, parse_square  # noqa: E402
from core.config import Weather  # noqa: E402
from core.state import Factory, ProductionOrder  # noqa: E402
from tests.helpers import make_state  # noqa: E402

client = TestClient(app)
FAST = pytest.mark.usefixtures("fast_ai")  # greedy moves behind the real preset ids


def new_game(**kw):
    r = client.post("/api/games", json={"seed": 7, "ai": "recruit", **kw})
    assert r.status_code == 200
    return r.json()


def act(game, action, revision=None):
    return client.post(f"/api/games/{game['id']}/actions",
                       json={"revision": game["revision"] if revision is None else revision, "action": action})


def ai(game, revision=None):
    return client.post(f"/api/games/{game['id']}/ai-move",
                       json={"revision": game["revision"] if revision is None else revision})


def session(game):
    return registry.get(game["id"])


@FAST
def test_create_game_snapshot_contents_and_no_rng_leak():
    g = new_game()
    assert g["human"] == "white" and g["active"] == "white" and g["awaiting"] == "human"
    # 20 moves, 58 factory builds and one research action per technology.
    # Tier II technologies need their tier I first, so only the roots are researchable.
    roots = [t for t in g["config"]["research"] if "requires" not in t]
    assert len(g["legal_actions"]) == 78 + len(roots) and g["revision"] == 0
    # Starting stock 50/30/25, passive income 5/2/1, c3 iron and g3 coal, then 2 coal heating.
    assert g["players"]["white"]["inventory"] == {"gold": 55, "iron": 35, "coal": 28}
    assert g["config"]["max_factories_per_player"] == 2 and len(g["deposits"]) == 6
    assert {f["weather"] for f in g["forecast"]} == {"clear", "snowfall"}
    assert len(g["influence"]["white"]) == 64
    text = repr(g).lower()
    assert "rng" not in text and "getstate" not in text
    black = new_game(human="black")
    assert black["awaiting"] == "ai" and black["legal_actions"] == []


@FAST
def test_move_build_and_manufacture_through_api():
    g = new_game()
    g = act(g, {"type": "build", "square": "e3", "deploy": "e4"}).json()
    assert g["factories"][0] == {"square": "e3", "owner": "white", "deploy": "e4", "order": None}
    g = ai(g).json()
    assert g["last_ai"]["agent"] == "recruit" and g["awaiting"] == "human"
    g = act(g, {"type": "manufacture", "factory": "e3", "piece": "pawn"}).json()
    assert g["factories"][0]["order"]["piece"] == "pawn"
    g = ai(g).json()
    # Automatic deployment at White's next turn start (unless e4 is occupied).
    assert any(p == {"square": "e4", "owner": "white", "kind": "pawn"} for p in g["pieces"]) or any(
        e["type"] == "deployment_blocked" for e in g["history"][-1]["events"])
    g = act(g, {"type": "move", "from": "d2", "to": "d4"}).json()
    last = g["history"][-1]
    assert last["description"] == "Pawn d2–d4" and last["notation"] == "d4"
    assert last["action"] == {"type": "move", "from": "d2", "to": "d4", "promotion": None}


@FAST
def test_promotion_through_api():
    g = new_game()
    session(g).state = make_state({"a7": "P", "e1": "K", "h3": "k"})
    g = client.get(f"/api/games/{g['id']}").json()
    r = act(g, {"type": "move", "from": "a7", "to": "a8"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "illegal"
    g = act(g, {"type": "move", "from": "a7", "to": "a8", "promotion": "knight"}).json()
    assert {"square": "a8", "owner": "white", "kind": "knight"} in g["pieces"]


@pytest.mark.parametrize("action", [
    {"type": "move", "from": "e2", "to": "e5"},  # illegal
    {"type": "move", "from": "z9", "to": "e4"},  # malformed square
    {"type": "teleport", "from": "e2"},  # unknown type
    {"type": "build", "square": "e3"},  # missing deploy
    {"type": "manufacture", "factory": "e3", "piece": "king"},  # no king production
    {"type": "move", "from": "e7", "to": "e5"},  # opponent's piece
])
def test_rejected_actions_do_not_mutate_or_consume_rng(action):
    g = new_game()
    game = session(g)
    before = (game.state, game.revision, game.weather_rng.getstate(), len(game.history))
    r = act(g, action)
    assert r.status_code == 422
    assert (game.state, game.revision, game.weather_rng.getstate(), len(game.history)) == before


@FAST
def test_stale_out_of_turn_and_busy_requests_rejected():
    g = new_game()
    assert ai(g).status_code == 409  # AI cannot move on the human's turn
    g1 = act(g, {"type": "move", "from": "e2", "to": "e4"}).json()
    dup = act(g, {"type": "move", "from": "d2", "to": "d4"})  # stale revision 0
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "stale"
    out = act(g1, {"type": "move", "from": "e7", "to": "e5"})
    assert out.status_code == 409 and out.json()["detail"]["code"] == "not_your_turn"
    game = session(g1)
    game.lock.acquire()
    try:
        assert ai(g1).json()["detail"]["code"] == "busy"
    finally:
        game.lock.release()
    assert client.get("/api/games/nope").status_code == 404


@FAST
def test_weather_sampled_only_at_round_boundary_from_controller_rng():
    g = new_game(seed=123)
    game = session(g)
    rng_state = game.weather_rng.getstate()
    g = act(g, {"type": "move", "from": "e2", "to": "e4"}).json()
    assert game.weather_rng.getstate() == rng_state  # White's action: no round boundary
    expected_rng = random.Random(123)
    g = ai(g).json()  # Black's action ends the round
    expected = expected_rng.choices([Weather.CLEAR, Weather.SNOWFALL], [0.75, 0.25])[0]
    assert g["weather"] == expected.value and g["completed_rounds"] == 1
    assert game.weather_rng.getstate() == expected_rng.getstate()


def test_boreas_response_reports_search_statistics():
    # Real Boreas through the API; the legacy id maps to its successor difficulty.
    g = client.post("/api/games", json={"seed": 1, "ai": "boreas-0.5s"}).json()
    assert g["ai"]["preset"] == "recruit"
    g = act(g, {"type": "move", "from": "e2", "to": "e4"}).json()
    g = ai(g).json()
    stats = g["last_ai"]
    assert stats["agent"] == "recruit" and stats["completed_depth"] >= 1 and stats["nodes"] > 0
    assert stats["elapsed_s"] < 1.5
    last = g["history"][-1]  # the reported action was applied and recorded with its search statistics
    assert last["description"] == stats["description"] and last["action"] == stats["action"]
    assert last["engine"]["completed_depth"] == stats["completed_depth"] and last["engine"]["nodes"] == stats["nodes"]


@FAST
def test_terminal_outcome_stops_further_actions():
    g = new_game()
    session(g).state = make_state({"a1": "R", "e1": "K", "g8": "k", "f7": "p", "g7": "p", "h7": "p"})
    g = client.get(f"/api/games/{g['id']}").json()
    g = act(g, {"type": "move", "from": "a1", "to": "a8"}).json()
    assert g["result"] == {"winner": "white", "reason": "checkmate"} and g["awaiting"] is None
    assert g["legal_actions"] == []
    assert ai(g).json()["detail"]["code"] == "game_over"


@FAST
def test_resignation_and_restart():
    g = new_game()
    g = client.post(f"/api/games/{g['id']}/resign", json={"revision": 0}).json()
    assert g["result"] == {"winner": "black", "reason": "resignation"}
    assert act(g, {"type": "move", "from": "e2", "to": "e4"}).json()["detail"]["code"] == "game_over"
    again = new_game()
    assert again["id"] != g["id"] and again["revision"] == 0 and again["result"] is None


@FAST
def test_history_reports_production_pause_from_actual_state():
    g = new_game()
    game = session(g)
    game.state = make_state(
        {"a1": "K", "h8": "k"}, active=Player.BLACK, weather=Weather.SNOWFALL,
        inventories=((50, 30, 0), (50, 30, 30)),
        factories=(Factory(parse_square("e3"), Player.WHITE, parse_square("e4"), ProductionOrder(PieceType.KNIGHT, 1)),),
    )
    game.seats = {Player.WHITE: "recruit", Player.BLACK: None}  # the human plays Black
    g = client.get(f"/api/games/{g['id']}").json()
    g = act(g, {"type": "move", "from": "h8", "to": "g8"}).json()
    paused = [e for e in g["history"][-1]["events"] if e["type"] == "production_paused"]
    assert paused and paused[0]["token"] == "F@e3 paused" and paused[0]["factory"] == "e3"


@FAST
def test_difficulties_are_ordered_and_legacy_ids_map_to_them():
    data = client.get("/api/presets").json()
    assert data["default"] == "commander"
    ladder = data["difficulties"]
    assert [d["id"] for d in ladder] == ["recruit", "commander", "general", "marshal"]
    assert [d["time_budget_s"] for d in ladder] == [0.5, 1.0, 2.0, 3.0]
    assert all(d["description"] and d["name"] for d in ladder)
    assert list(data["presets"]) == [d["id"] for d in ladder]
    for legacy, current in (("boreas-0.5s", "recruit"), ("boreas-1s", "commander"), ("boreas-2s", "general")):
        assert new_game(ai=legacy)["ai"]["preset"] == current
    for internal in ("greedy", "random", "boreas-base", "boreas-persist"):
        assert client.post("/api/games", json={"seed": 1, "ai": internal}).status_code == 422
    spectate = new_game(mode="spectate", ai="marshal", black_ai="boreas-1s")
    assert spectate["seats"]["white"]["preset"] == "marshal" and spectate["seats"]["black"]["preset"] == "commander"


def test_difficulty_engines_use_the_improved_search_with_their_budgets():
    from dataclasses import replace

    from api.controller import make_agent
    from engine.presets import DIFFICULTY_ENGINE, IMPROVED

    assert DIFFICULTY_ENGINE == replace(IMPROVED, weather_model="persist")
    for preset, budget in (("recruit", 0.5), ("commander", 1.0), ("general", 2.0), ("marshal", 3.0)):
        config = make_agent(preset, 0).config
        assert config == replace(DIFFICULTY_ENGINE, time_budget_s=budget, max_nodes=None)


@FAST
def test_searches_beyond_the_server_limit_are_refused_as_busy(monkeypatch):
    import threading

    from api import controller

    monkeypatch.setattr(controller, "SEARCH_SLOTS", threading.BoundedSemaphore(1))
    monkeypatch.setattr(controller, "SEARCH_QUEUE_TIMEOUT_S", 0.01)
    g = new_game(human="black")
    controller.SEARCH_SLOTS.acquire()  # another game's search holds the only slot
    try:
        r = ai(g)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "busy"
    finally:
        controller.SEARCH_SLOTS.release()
    assert ai(g).status_code == 200


def test_positions_replay_every_ply_and_end_at_the_live_board():
    game = client.post("/api/games", json={"mode": "local", "seed": 5}).json()
    gid = game["id"]
    for _ in range(6):
        snap = client.get(f"/api/games/{gid}").json()
        action = snap["legal_actions"][0]
        snap = client.post(f"/api/games/{gid}/actions", json={"action": action, "revision": snap["revision"]}).json()
    views = client.get(f"/api/games/{gid}/positions").json()
    assert [v["ply"] for v in views] == list(range(7))
    assert views[0]["last_move"] is None and views[0]["pieces"] == game["pieces"]
    key = lambda ps: sorted((p["square"], p["owner"], p["kind"]) for p in ps)  # noqa: E731
    assert key(views[-1]["pieces"]) == key(snap["pieces"])
    assert views[-1]["factories"] == snap["factories"]
    assert views[-1]["weather"] == snap["weather"]
    assert client.get("/api/games/nope/positions").status_code == 404

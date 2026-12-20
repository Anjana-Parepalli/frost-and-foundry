"""Game records: JSON and FFN text built from the session's actual plies."""

import json

import pytest
from fastapi.testclient import TestClient

from api.app import app, registry

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("fast_ai")  # greedy moves behind the real preset ids


def new_game(**kw):
    return client.post("/api/games", json={"seed": 7, "ai": "recruit", **kw}).json()


def play(g, *actions):
    for action in actions:
        g = client.post(f"/api/games/{g['id']}/actions", json={"revision": g["revision"], "action": action}).json()
        g = client.post(f"/api/games/{g['id']}/ai-move", json={"revision": g["revision"]}).json()
    return g


E4 = {"type": "move", "from": "e2", "to": "e4"}
BUILD = {"type": "build", "square": "e3", "deploy": "d4"}
ORDER = {"type": "manufacture", "factory": "e3", "piece": "pawn"}


def test_record_metadata_while_in_progress():
    g = play(new_game(), E4, BUILD)
    record = client.get(f"/api/games/{g['id']}/record").json()
    assert (record["format"], record["version"], record["notation"]) == ("frost-and-foundry/game-record", 3, "FFN-3")
    assert record["game_id"] == g["id"] and record["created"]
    assert record["mode"] == "versus" and record["players"]["white"] == {"type": "human"}
    black = record["players"]["black"]
    assert black["type"] == "engine" and black["preset"] == "recruit" and black["engine"] == "boreas"
    assert black["version"] == "boreas-m7" and black["time_budget_s"] == 0.5 and black["label"].startswith("Recruit")
    assert black["weather_model"] == "persist"
    assert record["rules"]["fingerprint"].startswith("sha256:") and record["rules"]["config"]["round_limit"] == 100
    # The actual configuration, including the winter economy, is recorded.
    rules = record["rules"]["config"]
    assert rules["ruleset"] == "winter-economy-1" and rules["exposure_threshold"] == 3
    assert rules["initial_stock"] == {"gold": 50, "iron": 30, "coal": 25}
    assert rules["movement_cost"]["queen"] == {"clear": 2, "snowfall": 3, "blizzard": 4}
    assert record["start"]["exposure"] == {"white": 0, "black": 0}
    assert record["start"]["position"] == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"
    assert record["start"]["deposits"] and record["start"]["weather"] == "clear"
    assert [p["notation"] for p in record["plies"]][0::2] == ["e4", "F@e3>d4"]
    assert record["plies"] == registry.get(g["id"]).history
    assert record["weather"][0] == {"round": 1, "weather": "clear"} and len(record["weather"]) == 3
    assert record["seed"] is None and record["result"] is None and g["seed"] is None

    text = client.get(f"/api/games/{g['id']}/record.txt").text
    assert '[Notation "FFN-3"]' in text and '[Seed "hidden until the game ends"]' in text
    assert '[White "Human"]' in text and '[Black "Boreas Recruit"]' in text
    assert '[Engine "black: recruit (Recruit, about 0.5 s per move; engine boreas-m7, persist weather)"]' in text
    assert "\n1. e4 " in text and "\n2. F@e3>d4 " in text and text.endswith("\n*\n")


def test_seed_and_result_revealed_after_the_game_ends():
    g = play(new_game(), E4)
    g = client.post(f"/api/games/{g['id']}/resign", json={"revision": g["revision"]}).json()
    assert g["seed"] == 7
    record = client.get(f"/api/games/{g['id']}/record").json()
    assert record["seed"] == 7
    assert record["result"] == {"winner": "black", "reason": "resignation", "score": "0-1"}
    text = client.get(f"/api/games/{g['id']}/record.txt").text
    assert '[Seed "7"]' in text and '[Termination "White resigned"]' in text
    assert text.endswith("0-1 {White resigned}\n")


def test_record_never_contains_rng_state():
    g = play(new_game(), E4, BUILD)
    dumped = json.dumps(client.get(f"/api/games/{g['id']}/record").json()) + json.dumps(g)
    assert "rng" not in dumped.lower()
    state = registry.get(g["id"]).weather_rng.getstate()
    assert not any(str(word) in dumped for word in state[1][1:8])


def test_records_reproduce_for_same_seed_and_actions():
    texts = []
    for _ in range(2):
        g = play(new_game(), E4, BUILD, ORDER)
        text = client.get(f"/api/games/{g['id']}/record.txt").text
        texts.append([line for line in text.splitlines() if not line.startswith(("[Game ", "[Date "))])
    assert texts[0] == texts[1]


def test_human_as_black_record_starts_with_engine_white_move():
    g = new_game(human="black")
    g = client.post(f"/api/games/{g['id']}/ai-move", json={"revision": g["revision"]}).json()
    record = client.get(f"/api/games/{g['id']}/record").json()
    assert record["players"]["white"]["type"] == "engine" and record["plies"][0]["actor"] == "ai"
    assert "engine" in record["plies"][0]
    text = client.get(f"/api/games/{g['id']}/record.txt").text
    assert f"\n1. {record['plies'][0]['notation']}" in text

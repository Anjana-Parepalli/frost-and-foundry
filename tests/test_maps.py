"""Milestone 9B: premade and custom deposit maps."""

import json
import secrets

import pytest
from fastapi.testclient import TestClient

from api.app import app
from cloud.archive import MemoryArchive
from cloud.codec import decode_game, encode_game
from cloud.service import GameService, ServiceError, Settings
from cloud.store import MemoryStore
from core.board import Resource, parse_square, square_name, standard_map
from core.maps import DEPOSIT_RANKS, PRESETS, choose_map, deposits_of, describe, is_symmetric, parse_custom, preset_map, rotated
from core.rules import initial_state
from engine.evaluation import evaluate
from core.board import Player


def svc():
    return GameService(MemoryStore(), MemoryArchive(), Settings(), log=lambda line: None)


def test_the_foundry_is_exactly_the_original_map():
    assert preset_map("foundry") == standard_map()
    assert describe(standard_map())["name"] == "The Foundry"


@pytest.mark.parametrize("preset", list(PRESETS))
def test_presets_are_symmetric_and_stay_on_ranks_three_to_six(preset):
    deposits = deposits_of(preset_map(preset))
    assert deposits and is_symmetric(deposits)
    assert all(sq // 8 in DEPOSIT_RANKS for sq in deposits)
    assert describe(preset_map(preset))["id"] == preset


def test_presets_are_distinct():
    layouts = [frozenset(p.deposits.items()) for p in PRESETS.values()]
    assert len(set(layouts)) == len(layouts) == 5


def test_custom_maps_are_validated_on_the_server():
    ok = parse_custom([{"square": "c3", "resource": "gold"}, {"square": "f6", "resource": "gold"}])
    assert ok == {parse_square("c3"): Resource.GOLD, parse_square("f6"): Resource.GOLD}
    assert parse_custom([]) == {}  # an empty map is allowed (with a warning in the client)
    bad = [
        "c3",
        [{"square": "c2", "resource": "gold"}],  # rank 2
        [{"square": "e7", "resource": "gold"}],  # rank 7
        [{"square": "z9", "resource": "gold"}],
        [{"square": "c3", "resource": "water"}],
        [{"square": "c3", "resource": "gold"}, {"square": "c3", "resource": "iron"}],  # one per square
        [{"square": "c3", "resource": "gold", "extra": 1}],
        [{"square": 3, "resource": "gold"}],
        [{"square": "c3", "resource": "gold"}] * 33,
    ]
    for entries in bad:
        with pytest.raises(ValueError):
            parse_custom(entries)
    with pytest.raises(ValueError):
        choose_map("nowhere", None)
    with pytest.raises(ValueError):
        choose_map("goldfields", [{"square": "c3", "resource": "gold"}])


def test_asymmetric_custom_map_is_accepted_and_named_custom():
    m = choose_map(None, [{"square": "d4", "resource": "coal"}])
    info = describe(m)
    assert info["id"] == "custom" and info["symmetric"] is False and info["counts"]["coal"] == 1


def test_map_round_trips_and_the_engine_sees_it():
    from api.controller import GameRegistry

    reg = GameRegistry()
    game = reg.create(seed=3, mode="local", board_map=preset_map("goldfields"))
    back = decode_game(encode_game(game), game.history)
    assert back.state.board_map == preset_map("goldfields") and back.start.board_map == preset_map("goldfields")
    # Evaluation depends on the map: the same position scores differently on another map.
    a = initial_state(board_map=preset_map("goldfields"))
    b = initial_state(board_map=preset_map("iron-basin"))
    assert evaluate(a, Player.WHITE) != evaluate(b, Player.WHITE)


def test_local_api_creates_preset_and_custom_maps_and_records_them():
    client = TestClient(app)
    presets = client.get("/api/presets").json()
    assert [m["id"] for m in presets["maps"]][0] == "foundry" and len(presets["maps"]) == 5
    g = client.post("/api/games", json={"mode": "local", "map": "no-mans-land"}).json()
    assert g["map"]["name"] == "No Man's Land" and {d["square"] for d in g["deposits"]} == set(PRESETS["no-mans-land"].deposits)
    text = client.get(f"/api/games/{g['id']}/record.txt").text
    assert '[Map "No Man\'s Land"]' in text
    custom = client.post("/api/games", json={"mode": "versus", "deposits": [{"square": "e4", "resource": "iron"}]}).json()
    assert custom["map"]["id"] == "custom" and [d["square"] for d in custom["deposits"]] == ["e4"]
    bad = client.post("/api/games", json={"mode": "local", "deposits": [{"square": "e8", "resource": "iron"}]})
    assert bad.status_code == 422
    plain = client.post("/api/games", json={"mode": "local"}).json()
    assert plain["map"]["id"] == "foundry"


def test_cloud_maps_persist_and_online_guests_can_preview_before_joining():
    s = svc()
    snap = s.create({"mode": "online", "human": "white", "map": "iron-basin"}, viewer=None, now=1000.0)
    gid, host_key, invite = snap["id"], snap["token"], snap["invite"]
    assert snap["map"]["name"] == "Iron Basin"
    preview = s.join(gid, {"invite": invite, "preview": True}, now=1001.0)
    assert preview["map"]["name"] == "Iron Basin" and preview["your_seat"] == "black" and preview["joined"] is False
    assert {d["square"] for d in preview["map"]["deposits"]} == set(PRESETS["iron-basin"].deposits)
    assert s.store.peek(gid).guest_digest is None  # previewing redeems nothing
    with pytest.raises(ServiceError) as exc:
        s.join(gid, {"invite": secrets.token_urlsafe(32), "preview": True}, now=1001.0)
    assert exc.value.code == "invite_invalid"
    guest = s.join(gid, {"invite": invite, "seat_key": secrets.token_urlsafe(32)}, now=1002.0)
    assert guest["map"]["name"] == "Iron Basin"
    # Stored map survives reload (decode from the store) and reaches the record.
    assert s.get(gid, host_key, now=1003.0)["map"]["id"] == "iron-basin"
    assert "Iron Basin" in s.record(gid, host_key, text=True)
    with pytest.raises(ServiceError):
        s.create({"mode": "local", "deposits": [{"square": "a1", "resource": "gold"}]}, viewer=None)
    custom = s.create({"mode": "spectate", "deposits": [{"square": "c4", "resource": "coal"}, {"square": "f5", "resource": "coal"}]},
                      viewer=None)
    assert custom["map"] == {"id": "custom", "name": "Custom map", "symmetric": True,
                             "counts": {"gold": 0, "iron": 0, "coal": 2}}

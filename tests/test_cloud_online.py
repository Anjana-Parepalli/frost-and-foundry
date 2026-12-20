"""Milestone 9A: private online duels through the cloud service (in-memory store and archive,
which implement the same conditions as DynamoDB)."""

import json
import secrets
import threading

import pytest

from cloud import handlers
from cloud.archive import MemoryArchive
from cloud.service import GameService, ServiceError, Settings, digest
from cloud.store import MemoryStore


def service(**kw):
    return GameService(MemoryStore(), MemoryArchive(), Settings(**kw), log=lambda line: None)


def key():
    return secrets.token_urlsafe(32)


def host(svc, colour="white", now=1000.0):
    snap = svc.create({"mode": "online", "human": colour}, viewer=None, now=now)
    return snap, snap.pop("token"), snap.pop("invite")


def joined(svc, colour="white"):
    snap, host_key, invite = host(svc, colour)
    guest_key = key()
    guest = svc.join(snap["id"], {"invite": invite, "seat_key": guest_key}, now=1001.0)
    return snap["id"], host_key, guest_key, guest


def move(snap):
    return next(a for a in snap["legal_actions"] if a["type"] == "move")


def secret_free(value, *secrets_):
    text = json.dumps(value)
    return all(s not in text and digest(s) not in text for s in secrets_)


@pytest.mark.parametrize("colour", ["white", "black"])
def test_host_takes_either_colour_and_nobody_moves_before_the_guest_joins(colour):
    svc = service()
    snap, host_key, invite = host(svc, colour)
    assert snap["mode"] == "online" and {k: snap["online"][k] for k in ("seat", "joined", "host", "invite_expires")} == \
        {"seat": colour, "joined": False, "host": colour, "invite_expires": 1000.0 + 24 * 3600}
    assert snap["online"]["claimable"] is False
    assert snap["awaiting"] == "opponent" and snap["legal_actions"] == []
    with pytest.raises(ServiceError) as exc:
        svc.act(snap["id"], host_key, {"revision": 0, "action": {"type": "move", "from": "e2", "to": "e4"}})
    assert exc.value.code in ("not_joined", "not_your_turn")
    stored = svc.store.peek(snap["id"])
    rng_before = stored.doc["rng"]
    guest = svc.join(snap["id"], {"invite": invite, "seat_key": key()}, now=1001.0)
    other = "black" if colour == "white" else "white"
    assert guest["online"]["seat"] == other and guest["online"]["joined"] and guest["human"] == other
    after = svc.store.peek(snap["id"])
    assert after.revision == 0 and after.doc["rng"] == rng_before  # joining neither moves nor draws weather


def test_seats_alternate_and_only_the_side_to_move_may_act():
    svc = service()
    gid, white_key, black_key, guest = joined(svc, "white")
    assert guest["awaiting"] == "opponent" and guest["legal_actions"] == []
    white = svc.get(gid, white_key)
    assert white["awaiting"] == "human"
    with pytest.raises(ServiceError) as exc:  # Black cannot play White's move, even with the right revision
        svc.act(gid, black_key, {"revision": 0, "action": move(white)})
    assert exc.value.code == "not_your_turn"
    after_white = svc.act(gid, white_key, {"revision": 0, "action": move(white)})
    assert after_white["revision"] == 1 and after_white["awaiting"] == "opponent"
    black = svc.get(gid, black_key)
    assert black["awaiting"] == "human"
    with pytest.raises(ServiceError) as exc:
        svc.act(gid, white_key, {"revision": 1, "action": move(black)})
    assert exc.value.code == "not_your_turn"
    after_black = svc.act(gid, black_key, {"revision": 1, "action": move(black)})
    assert after_black["revision"] == 2 and svc.status(gid, white_key)["revision"] == 2


def test_credentials_are_required_and_never_leave_the_server():
    svc = service()
    gid, white_key, black_key, _ = joined(svc)
    for bad in (None, "", key()):
        with pytest.raises(ServiceError) as exc:
            svc.get(gid, bad)
        assert exc.value.code == "unauthorized"
        with pytest.raises(ServiceError):
            svc.status(gid, bad)
    for k in (white_key, black_key):
        assert secret_free(svc.get(gid, k), white_key, black_key)
        assert secret_free(svc.record(gid, k), white_key, black_key)
        assert secret_free(svc.status(gid, k), white_key, black_key)
        assert secret_free(svc.positions(gid, k), white_key, black_key)
    assert "online" in svc.store.peek(gid).doc and secret_free(svc.store.peek(gid).doc, white_key, black_key)


def test_each_seat_resigns_only_for_itself_and_both_keep_the_record():
    svc = service()
    gid, white_key, black_key, _ = joined(svc)
    done = svc.resign(gid, black_key, {"revision": 0})  # not Black's turn: still resigns its own side
    assert done["result"] == {"winner": "white", "reason": "resignation"}
    assert svc.store.peek(gid).archive == "archived"
    for k in (white_key, black_key):
        assert svc.record(gid, k)["result"]["winner"] == "white"
    archived = json.loads(next(iter(svc.archive.objects.values())))
    assert secret_free(archived, white_key, black_key)
    with pytest.raises(ServiceError) as exc:
        svc.resign(gid, white_key, {"revision": 1})
    assert exc.value.code == "game_over"


def test_invitation_is_single_use_expires_and_rejects_wrong_games():
    svc = service()
    snap, host_key, invite = host(svc)
    gid = snap["id"]
    with pytest.raises(ServiceError) as exc:
        svc.join(gid, {"invite": key(), "seat_key": key()}, now=1001.0)
    assert exc.value.code == "invite_invalid"
    with pytest.raises(ServiceError) as exc:
        svc.join(gid, {"invite": invite, "seat_key": key()}, now=1000.0 + 24 * 3600 + 1)
    assert exc.value.code == "invite_expired"
    with pytest.raises(ServiceError) as exc:
        svc.join(gid, {"invite": invite, "seat_key": "short"}, now=1001.0)
    assert exc.value.code == "malformed"
    first = key()
    svc.join(gid, {"invite": invite, "seat_key": first}, now=1001.0)
    with pytest.raises(ServiceError) as exc:  # consumed: a second guest cannot mint another seat
        svc.join(gid, {"invite": invite, "seat_key": key()}, now=1002.0)
    assert exc.value.code == "invite_used"
    local = svc.create({"mode": "local"}, viewer=None)
    with pytest.raises(ServiceError) as exc:
        svc.join(local["id"], {"invite": invite, "seat_key": key()}, now=1001.0)
    assert exc.value.code == "wrong_mode"


def test_a_lost_join_response_is_retried_with_the_same_key_only():
    svc = service()
    snap, _, invite = host(svc)
    mine = key()
    first = svc.join(snap["id"], {"invite": invite, "seat_key": mine}, now=1001.0)
    again = svc.join(snap["id"], {"invite": invite, "seat_key": mine}, now=1003.0)
    assert again["online"] == first["online"] and svc.store.peek(snap["id"]).seats_v == 1


def test_concurrent_redemptions_have_exactly_one_winner():
    svc = service()
    snap, _, invite = host(svc)
    outcomes = []

    def attempt():
        try:
            svc.join(snap["id"], {"invite": invite, "seat_key": key()}, now=1001.0)
            outcomes.append("joined")
        except ServiceError as exc:
            outcomes.append(exc.code)

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert outcomes.count("joined") == 1 and set(outcomes) <= {"joined", "invite_used"}


def test_a_join_cannot_be_overwritten_by_a_commit_loaded_before_it():
    """The host resigns from a state loaded before the guest joined: the seat version
    makes that commit stale instead of erasing the guest's seat."""
    svc = service()
    snap, host_key, invite = host(svc)
    gid = snap["id"]
    loaded = svc.store.load
    calls = {"n": 0}

    def load_then_join(game_id):
        result = loaded(game_id)
        if calls["n"] == 0:
            calls["n"] += 1
            svc.store.join(game_id, svc.store.peek(game_id).invite_digest, digest(key()), 1001.0)
        return result

    svc.store.load = load_then_join
    with pytest.raises(ServiceError) as exc:
        svc.resign(gid, host_key, {"revision": 0})
    assert exc.value.code == "stale"
    svc.store.load = loaded
    assert svc.store.peek(gid).guest_digest is not None and svc.store.peek(gid).status == "active"


def test_resigning_before_anyone_joins_closes_the_invitation():
    svc = service()
    snap, host_key, invite = host(svc)
    svc.resign(snap["id"], host_key, {"revision": 0})
    with pytest.raises(ServiceError) as exc:
        svc.join(snap["id"], {"invite": invite, "seat_key": key()}, now=1001.0)
    assert exc.value.code == "game_over"


def test_duplicate_stale_and_illegal_online_actions_change_nothing():
    svc = service()
    gid, white_key, black_key, _ = joined(svc)
    white = svc.get(gid, white_key)
    body = {"revision": 0, "action": move(white), "request_id": "online-dup-1"}
    first = svc.act(gid, white_key, body)
    assert svc.act(gid, white_key, body) == first  # lost response retried
    before = svc.store.peek(gid)
    for k, b in ((white_key, {"revision": 0, "action": move(white)}),
                 (black_key, {"revision": 1, "action": {"type": "move", "from": "a8", "to": "a1"}})):
        with pytest.raises(ServiceError):
            svc.act(gid, k, b)
    after = svc.store.peek(gid)
    assert (after.revision, after.doc["rng"], after.doc["state"]) == (before.revision, before.doc["rng"], before.doc["state"])
    assert len(svc.store.history[gid]) == 1


def test_online_games_never_reach_the_engine_routes_and_polling_is_not_activity():
    svc = service()
    gid, white_key, _, _ = joined(svc)
    for mode in ("versus", "spectate"):
        with pytest.raises(ServiceError) as exc:
            svc.ai_turn(gid, white_key, {"revision": 0}, mode)
        assert exc.value.code == "wrong_mode"
    updated = svc.store.peek(gid).updated
    for _ in range(3):
        svc.status(gid, white_key)
        svc.get(gid, white_key)
    assert svc.store.peek(gid).updated == updated
    # A week later without moves, the sweep expires it as usual.
    svc.sweep(now=updated + svc.settings.inactivity_s + 1)
    assert svc.store.peek(gid) is None


def test_existing_single_key_sessions_are_unchanged():
    svc = service()
    snap = svc.create({"mode": "local"}, viewer=None)
    token = snap.pop("token")
    assert "online" not in snap and "invite" not in snap
    assert svc.act(snap["id"], token, {"revision": 0, "action": move(snap)})["revision"] == 1
    assert "online" not in svc.store.peek(snap["id"]).doc


def test_join_and_status_routes(monkeypatch):
    svc = service()
    monkeypatch.setattr(handlers, "_service", svc)
    monkeypatch.delenv("ORIGIN_SECRET", raising=False)
    snap = svc.create({"mode": "online", "human": "white"}, viewer=None)  # real clock: the handler joins now
    host_key, invite = snap.pop("token"), snap.pop("invite")
    ev = {"routeKey": "POST /api/games/{id}/join", "pathParameters": {"id": snap["id"]},
          "headers": {}, "body": json.dumps({"invite": invite, "seat_key": key()}),
          "requestContext": {"http": {"sourceIp": "203.0.113.9"}}}
    res = handlers.gameplay(ev, None)
    assert res["statusCode"] == 200 and json.loads(res["body"])["online"]["joined"]
    st = handlers.gameplay({"routeKey": "GET /api/games/{id}/status", "pathParameters": {"id": snap["id"]},
                            "headers": {"authorization": f"Bearer {host_key}"},
                            "requestContext": {"http": {"sourceIp": "203.0.113.9"}}}, None)
    body = json.loads(st["body"])
    assert st["statusCode"] == 200 and {k: body[k] for k in ("revision", "over", "joined", "seats_v")} == \
        {"revision": 0, "over": False, "joined": True, "seats_v": 1}
    assert body["claimable"] is False and "token" not in st["body"]
    assert json.loads(handlers.gameplay({"routeKey": "GET /api/presets", "headers": {},
                                         "requestContext": {"http": {"sourceIp": "1"}}}, None)["body"])["online"] is True


def test_a_silent_opponent_can_be_claimed_only_on_their_turn_after_the_timeout():
    from cloud.service import ABANDON_AFTER_S
    svc = service()
    gid, white_key, black_key, _ = joined(svc)  # joined at t=1001; White (host) to move
    t = 1001.0
    # Black waits while White is silent: not claimable before the timeout.
    assert svc.status(gid, black_key, now=t + ABANDON_AFTER_S - 5)["claimable"] is False
    with pytest.raises(ServiceError) as exc:
        svc.act(gid, black_key, {"revision": 0, "action": {"type": "claim_abandonment"}}, now=t + ABANDON_AFTER_S - 5)
    assert exc.value.code == "not_your_turn"
    # White keeps polling (an open tab): still present, so still not claimable.
    svc.status(gid, white_key, now=t + ABANDON_AFTER_S - 1)
    assert svc.status(gid, black_key, now=t + ABANDON_AFTER_S + 30)["claimable"] is False
    # White goes quiet; after the timeout Black may claim.
    late = t + 2 * ABANDON_AFTER_S + 5
    st = svc.status(gid, black_key, now=late)
    assert st["claimable"] is True and st["opponent_idle"] >= ABANDON_AFTER_S
    # White, whose turn it is, can never claim the game against a waiting opponent.
    with pytest.raises(ServiceError):
        svc.act(gid, white_key, {"revision": 0, "action": {"type": "claim_abandonment"}}, now=late + 500)
    done = svc.act(gid, black_key, {"revision": 0, "action": {"type": "claim_abandonment"}, "request_id": "claim-0001"},
                   now=late)
    assert done["result"] == {"winner": "black", "reason": "abandonment"}
    # Both seats see it; the record names it; the archive stores it.
    assert svc.get(gid, white_key)["result"]["reason"] == "abandonment"
    assert "White left the game" in svc.record(gid, white_key, text=True)
    assert svc.store.peek(gid).archive == "archived" and svc.store.peek(gid).doc["abandoned"] == "WHITE"


def test_polling_records_presence_without_counting_as_activity():
    svc = service()
    gid, white_key, black_key, _ = joined(svc)
    before = svc.store.peek(gid)
    svc.status(gid, white_key, now=2000.0)
    svc.status(gid, white_key, now=2005.0)  # within the write interval: no second write
    after = svc.store.peek(gid)
    assert after.seen_white == 2000.0 and after.updated == before.updated and after.revision == before.revision
    # A later commit carries presence forward rather than resetting it.
    white = svc.get(gid, white_key, now=2010.0)
    svc.act(gid, white_key, {"revision": 0, "action": move(white)}, now=2011.0)
    assert svc.store.peek(gid).seen_white == 2000.0

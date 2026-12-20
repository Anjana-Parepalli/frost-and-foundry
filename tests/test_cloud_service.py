"""Cloud persistence and service: codec round trips, conditional commits, admission
leases, idempotent retries, authorization, archival recovery and expiry.

Uses the in-memory store, which implements the same conditions as the DynamoDB adapter."""

import json
import random

import pytest

from api.controller import GameRegistry, play_ai_turn, submit_human_action
from api.serialize import snapshot
from cloud import handlers
from cloud.archive import MemoryArchive
from cloud.codec import CodecError, decode_game, decode_rng, decode_state, encode_game, encode_rng, encode_state
from cloud.service import GameService, ServiceError, Settings
from cloud.store import Conflict, MemoryStore
from core.config import DEFAULT_CONFIG, LEGACY_CONFIG
from core.rules import legal_actions
from engine.agents import RandomAgent

pytestmark = pytest.mark.usefixtures("fast_ai")


def service(**kw):
    return GameService(MemoryStore(), MemoryArchive(), Settings(**kw), log=lambda line: None)


def first_move(snap):
    return next(a for a in snap["legal_actions"] if a["type"] == "move")


# --- codec -------------------------------------------------------------------------------


def _played_game(plies=60, seed=3):
    registry = GameRegistry()
    game = registry.create(seed=seed, mode="local")
    rng = random.Random(seed)
    agent = RandomAgent(seed)
    for _ in range(plies):
        if game.result is not None:
            break
        action = agent.choose(game.state)
        from api.controller import action_to_dict
        submit_human_action(game, game.revision, action_to_dict(action))
        rng.random()
    return game


def test_codec_round_trips_every_state_field_and_the_rng():
    game = _played_game()
    doc = json.loads(json.dumps(encode_game(game)))  # stored as JSON
    back = decode_game(doc, game.history)
    assert back.state == game.state and back.start == game.start
    assert back.weather_rng.getstate() == game.weather_rng.getstate()
    assert (back.id, back.seed, back.seats, back.revision, back.created) == (game.id, game.seed, game.seats, game.revision, game.created)
    assert snapshot(back) == snapshot(game)
    # Same future: the next weather draws agree.
    assert [back.weather_rng.random() for _ in range(5)] == [game.weather_rng.random() for _ in range(5)]


def test_codec_keeps_the_ruleset_and_refuses_changed_rules():
    game = _played_game(plies=4)
    state = game.state
    legacy = decode_state(json.loads(json.dumps(encode_state(state))), DEFAULT_CONFIG)
    assert legacy.config is DEFAULT_CONFIG
    doc = encode_game(game)
    with pytest.raises(CodecError):
        decode_game({**doc, "fingerprint": "sha256:0000"}, game.history)
    with pytest.raises(CodecError):
        decode_game({**doc, "ruleset": "no-such-rules"}, game.history)
    with pytest.raises(CodecError):
        decode_game(doc, game.history[:-1])  # history and session disagree
    with pytest.raises(CodecError):
        decode_state(encode_state(state), LEGACY_CONFIG)


def test_rng_codec_is_exact():
    rng = random.Random(12345)
    for _ in range(100):
        rng.random()
    assert decode_rng(encode_rng(rng)).getstate() == rng.getstate()


# --- sessions, authorization, commits ---------------------------------------------------------


def test_create_returns_a_session_key_and_never_the_seed():
    svc = service()
    snap = svc.create({"mode": "local"}, viewer="1.2.3.4")
    assert len(snap["token"]) >= 40 and snap["seed"] is None
    item = svc.store.states[snap["id"]]
    assert snap["token"] not in json.dumps(item.doc) and item.token_digest != snap["token"]
    with pytest.raises(ServiceError) as err:
        svc.get(snap["id"], None)
    assert err.value.status == 401
    with pytest.raises(ServiceError) as err:
        svc.get(snap["id"], "wrong-token")
    assert err.value.status == 401
    assert svc.get(snap["id"], snap["token"])["revision"] == 0


def test_human_action_commits_state_and_one_history_entry():
    svc = service()
    snap = svc.create({"mode": "local"}, viewer=None)
    token = snap.pop("token")
    after = svc.act(snap["id"], token, {"revision": 0, "action": first_move(snap)})
    assert after["revision"] == 1
    item, history = svc.store.load(snap["id"])
    assert item.revision == 1 and len(history) == 1 and history[0]["ply"] == 1
    # A fresh load (another Lambda instance) sees the same game.
    assert svc.get(snap["id"], token) == after


def test_rejected_requests_change_nothing():
    svc = service()
    snap = svc.create({"mode": "local"}, viewer=None)
    token = snap.pop("token")
    before = svc.store.load(snap["id"])
    for body, code in [({"revision": 0, "action": {"type": "move", "from": "e2", "to": "e5"}}, "illegal"),
                       ({"revision": 3, "action": first_move(snap)}, "stale"),
                       ({"revision": 0, "action": {"type": "nope"}}, "malformed"),
                       ({"revision": "0", "action": first_move(snap)}, "malformed")]:
        with pytest.raises(ServiceError) as err:
            svc.act(snap["id"], token, body)
        assert err.value.code == code
    assert svc.store.load(snap["id"]) == before


def test_duplicate_request_after_a_lost_response_is_answered_once():
    svc = service()
    snap = svc.create({"mode": "local"}, viewer=None)
    token = snap.pop("token")
    body = {"revision": 0, "action": first_move(snap), "request_id": "req-000000001"}
    first = svc.act(snap["id"], token, body)
    again = svc.act(snap["id"], token, body)  # the client retries: same request id
    assert again == first and again["revision"] == 1
    assert len(svc.store.load(snap["id"])[1]) == 1
    with pytest.raises(ServiceError) as err:  # a different request at the old revision is stale
        svc.act(snap["id"], token, {**body, "request_id": "req-000000002"})
    assert err.value.code == "stale"


def test_concurrent_commit_on_the_same_revision_loses():
    store = MemoryStore()
    svc = GameService(store, MemoryArchive(), log=lambda line: None)
    snap = svc.create({"mode": "local"}, viewer=None)
    item, _ = store.load(snap["id"])
    store.commit(item, 0, [])  # someone else committed revision 0 -> 0 (no-op write keeps rev 0)
    moved = dict(item.__dict__)
    moved["revision"] = 1
    from cloud.store import StateItem
    store.commit(StateItem(**moved), 0, [])
    with pytest.raises(Conflict):
        store.commit(StateItem(**moved), 0, [])


# --- engine turns: admission, pacing, fencing ---------------------------------------------------


def test_versus_ai_turn_uses_the_interactive_pool_and_releases_it():
    svc = service()
    snap = svc.create({"mode": "versus", "human": "black", "ai": "recruit"}, viewer=None)
    token = snap.pop("token")
    after = svc.ai_turn(snap["id"], token, {"revision": 0}, "versus")
    assert after["revision"] == 1 and after["history"][0]["actor"] == "ai"
    assert svc.store.slots == {} and svc.store.states[snap["id"]].ai_owner is None
    with pytest.raises(ServiceError) as err:  # now it is the human's turn
        svc.ai_turn(snap["id"], token, {"revision": 1}, "versus")
    assert err.value.code == "not_your_turn"


def test_routes_check_the_stored_mode_not_the_client():
    svc = service()
    versus = svc.create({"mode": "versus", "human": "black"}, viewer=None)
    with pytest.raises(ServiceError) as err:
        svc.ai_turn(versus["id"], versus["token"], {"revision": 0}, "spectate")
    assert err.value.code == "wrong_mode"
    watch = svc.create({"mode": "spectate"}, viewer=None)
    with pytest.raises(ServiceError) as err:
        svc.ai_turn(watch["id"], watch["token"], {"revision": 0}, "versus")
    assert err.value.code == "wrong_mode"
    with pytest.raises(ServiceError) as err:  # humans never run search, and cannot move engine seats
        svc.act(watch["id"], watch["token"], {"revision": 0, "action": {"type": "move", "from": "e2", "to": "e4"}})
    assert err.value.code == "not_your_turn"


def test_spectator_pause_is_enforced_by_the_server():
    svc = service(spectator_pause_s=5)
    snap = svc.create({"mode": "spectate", "ai": "recruit"}, viewer=None)
    token = snap["token"]
    one = svc.ai_turn(snap["id"], token, {"revision": 0}, "spectate")
    with pytest.raises(ServiceError) as err:
        svc.ai_turn(snap["id"], token, {"revision": 1}, "spectate")
    assert err.value.code == "paced" and err.value.status == 429 and 0 < err.value.retry_after <= 5
    assert svc.get(snap["id"], token)["revision"] == one["revision"] == 1
    later = svc.store.states[snap["id"]].next_ai_at + 0.1
    assert svc.ai_turn(snap["id"], token, {"revision": 1}, "spectate", now=later)["revision"] == 2


def test_full_pools_reject_with_retry_after_and_pools_are_separate():
    svc = service(interactive_slots=2, spectator_slots=1)
    now = 1_000.0
    held = [svc.store.claim_slot("interactive", 2, f"other-{i}", now + 30, now, "x") for i in range(2)]
    assert all(held)
    versus = svc.create({"mode": "versus", "human": "black"}, viewer=None)
    with pytest.raises(ServiceError) as err:
        svc.ai_turn(versus["id"], versus["token"], {"revision": 0}, "versus", now=now)
    assert err.value.code == "busy" and err.value.status == 503 and err.value.retry_after
    assert svc.store.states[versus["id"]].revision == 0  # rejection leaves the revision unchanged
    # Spectators cannot borrow interactive slots, and vice versa.
    watch = svc.create({"mode": "spectate"}, viewer=None)
    assert svc.ai_turn(watch["id"], watch["token"], {"revision": 0}, "spectate", now=now)["revision"] == 1
    # Human gameplay is unaffected by full engine pools.
    local = svc.create({"mode": "local"}, viewer=None)
    assert svc.act(local["id"], local["token"], {"revision": 0, "action": first_move(local)})["revision"] == 1


def test_expired_leases_are_recovered_and_late_results_rejected():
    store = MemoryStore()
    now = 1_000.0
    stale = store.claim_slot("interactive", 1, "crashed", now + 10, now, "g")
    assert stale is not None and store.claim_slot("interactive", 1, "next", now + 10, now, "g") is None
    fresh = store.claim_slot("interactive", 1, "next", now + 40, now + 11, "g")  # lease expired: recovered
    assert fresh is not None
    store.release_slot(stale)  # releasing someone else's lease is a no-op
    assert store.slots[("interactive", fresh.slot)][0] == "next"

    # A search that outlives its lease cannot commit.
    svc = GameService(store, MemoryArchive(), log=lambda line: None)
    snap = svc.create({"mode": "versus", "human": "black"}, viewer=None)
    store.slots.clear()

    def slow_search(state, preset):
        # While this search runs, its lease expires and another request takes the slot.
        store.slots[("interactive", 0)] = ("intruder", 9e9, "g")
        store.slots[("interactive", 1)] = ("intruder", 9e9, "g")
        from api.controller import choose_ai_action
        return choose_ai_action(state, preset)

    svc.search = slow_search
    with pytest.raises(ServiceError) as err:
        svc.ai_turn(snap["id"], snap["token"], {"revision": 0}, "versus")
    assert err.value.code == "stale"
    assert store.states[snap["id"]].revision == 0 and store.states[snap["id"]].ai_owner is None
    assert store.slots[("interactive", 0)][0] == "intruder"  # someone else's lease untouched


def test_resign_during_a_search_rejects_the_late_engine_move():
    svc = service()
    snap = svc.create({"mode": "versus", "human": "black"}, viewer=None)
    token = snap["token"]

    def search_then_resign(state, preset):
        svc.resign(snap["id"], token, {"revision": 0})
        from api.controller import choose_ai_action
        return choose_ai_action(state, preset)

    svc.search = search_then_resign
    with pytest.raises(ServiceError) as err:
        svc.ai_turn(snap["id"], token, {"revision": 0}, "versus")
    assert err.value.code == "stale"
    final = svc.get(snap["id"], token)
    assert final["result"]["reason"] == "resignation" and final["history"] == []
    assert svc.store.slots == {}


def test_creation_is_rate_limited_per_viewer():
    svc = service(creates_per_hour=3)
    for _ in range(3):
        svc.create({"mode": "local"}, viewer="9.9.9.9", now=7200.0)
    with pytest.raises(ServiceError) as err:
        svc.create({"mode": "local"}, viewer="9.9.9.9", now=7200.0)
    assert err.value.status == 429 and err.value.retry_after
    svc.create({"mode": "local"}, viewer="8.8.8.8", now=7200.0)  # other viewers unaffected


# --- archive and retention ----------------------------------------------------------------------


def test_terminal_commit_archives_once_and_recovers_from_failure():
    svc = service()
    snap = svc.create({"mode": "local"}, viewer=None)
    svc.archive.fail = True
    over = svc.resign(snap["id"], snap["token"], {"revision": 0})
    assert over["result"]["reason"] == "resignation"
    item = svc.store.states[snap["id"]]
    assert item.archive == "pending" and item.status == "over" and svc.archive.objects == {}
    assert svc.store.due("archive", 9e18, 10) == [snap["id"]]
    svc.archive.fail = False
    assert svc.sweep(now=item.updated + 120)["archived"] == 1
    key = f"games/v1/{snap['id']}.json"
    record = json.loads(svc.archive.objects[key])
    assert record["result"]["reason"] == "resignation" and record["seed"] is not None
    assert svc.store.states[snap["id"]].archive == "archived" and svc.store.due("archive", 9e18, 10) == []
    assert svc.try_archive(decode_game(item.doc, [])) is True  # idempotent: identical object already there
    assert svc.record(snap["id"], snap["token"])["result"]["reason"] == "resignation"


def test_inactive_sessions_expire_after_retention_but_finished_ones_do_not():
    svc = service()
    idle = svc.create({"mode": "local"}, viewer=None, now=0.0)
    done = svc.create({"mode": "local"}, viewer=None, now=0.0)
    svc.resign(done["id"], done["token"], {"revision": 0}, now=0.0)
    recent = svc.create({"mode": "local"}, viewer=None, now=6 * 86400.0)
    assert svc.sweep(now=7 * 86400.0 + 1)["expired"] == 1
    assert idle["id"] not in svc.store.states and idle["id"] not in svc.store.history
    assert done["id"] in svc.store.states and recent["id"] in svc.store.states


def test_expiring_session_rejects_commits():
    store = MemoryStore()
    svc = GameService(store, MemoryArchive(), log=lambda line: None)
    snap = svc.create({"mode": "local"}, viewer=None, now=0.0)
    item, _ = store.load(snap["id"])
    store.mark_expiring(snap["id"], 0)
    with pytest.raises(Conflict):
        store.commit(item, 0, [])
    with pytest.raises(ServiceError) as err:
        svc.get(snap["id"], snap["token"])
    assert err.value.status == 410


# --- Lambda handlers ----------------------------------------------------------------------------


def _event(route, path_params=None, body=None, token=None, headers=None):
    h = {"accept-encoding": "identity", **(headers or {})}
    if token:
        h["authorization"] = f"Bearer {token}"
    return {"routeKey": route, "pathParameters": path_params or {}, "headers": h,
            "body": None if body is None else json.dumps(body), "requestContext": {"requestId": "t"}}


def test_handlers_route_each_workload_to_its_own_function(monkeypatch):
    svc = service()
    monkeypatch.setattr(handlers, "_service", svc)
    created = handlers.gameplay(_event("POST /api/games", body={"mode": "versus", "human": "black"}), None)
    assert created["statusCode"] == 200 and created["headers"]["cache-control"] == "no-store"
    snap = json.loads(created["body"])
    gid, token = snap["id"], snap["token"]
    # The engine route is not served by the gameplay function, and vice versa.
    assert handlers.gameplay(_event("POST /api/games/{id}/ai-move", {"id": gid}, {"revision": 0}, token), None)["statusCode"] == 404
    assert handlers.interactive_ai(_event("POST /api/games", body={}), None)["statusCode"] == 404
    moved = handlers.interactive_ai(_event("POST /api/games/{id}/ai-move", {"id": gid}, {"revision": 0}, token), None)
    assert moved["statusCode"] == 200 and json.loads(moved["body"])["revision"] == 1
    wrong = handlers.spectator_ai(_event("POST /api/games/{id}/spectate-move", {"id": gid}, {"revision": 1}, token), None)
    assert wrong["statusCode"] == 409
    unauth = handlers.gameplay(_event("GET /api/games/{id}", {"id": gid}), None)
    assert unauth["statusCode"] == 401
    record = handlers.gameplay(_event("GET /api/games/{id}/record.txt", {"id": gid}, token=token), None)
    assert record["statusCode"] == 200 and record["headers"]["content-type"].startswith("text/plain")


def test_handlers_require_the_cloudfront_origin_header_and_compress(monkeypatch):
    svc = service()
    monkeypatch.setattr(handlers, "_service", svc)
    monkeypatch.setenv("ORIGIN_SECRET", "s3cret")
    assert handlers.gameplay(_event("GET /api/presets"), None)["statusCode"] == 403
    monkeypatch.setenv("SPECTATOR_PAUSE_S", "5")
    presets = handlers.gameplay(_event("GET /api/presets", headers={"x-origin-verify": "s3cret"}), None)
    assert json.loads(presets["body"])["spectator_pause_s"] == 5.0
    assert json.loads(presets["body"])["client_seeds"] is False
    ok = handlers.gameplay(_event("POST /api/games", body={"mode": "local"},
                                  headers={"x-origin-verify": "s3cret", "accept-encoding": "gzip, br"}), None)
    assert ok["statusCode"] == 200 and ok["headers"]["content-encoding"] == "gzip" and ok["isBase64Encoded"]
    busy_svc = service(interactive_slots=1)
    monkeypatch.setattr(handlers, "_service", busy_svc)
    busy_svc.store.claim_slot("interactive", 1, "x", 9e9, 0, "g")
    game = busy_svc.create({"mode": "versus", "human": "black"}, viewer=None)
    busy = handlers.interactive_ai(_event("POST /api/games/{id}/ai-move", {"id": game["id"]}, {"revision": 0}, game["token"],
                                          headers={"x-origin-verify": "s3cret"}), None)
    assert busy["statusCode"] == 503 and busy["headers"]["retry-after"] == "2"


def test_a_cloud_game_plays_to_the_end_like_the_local_one():
    """Every ply goes through load -> controller -> conditional commit; the stored game
    matches an in-memory game driven by the same actions and seed."""
    svc = service()
    snap = svc.create({"mode": "local"}, viewer=None)
    token = snap.pop("token")
    gid = snap["id"]
    registry = GameRegistry()
    local = registry.create(seed=svc.store.states[gid].doc["seed"], mode="local")
    agent = RandomAgent(11)
    from api.controller import action_to_dict
    for _ in range(80):
        if local.result is not None:
            break
        action = action_to_dict(agent.choose(local.state))
        submit_human_action(local, local.revision, action)
        snap = svc.act(gid, token, {"revision": snap["revision"], "action": action})
    ours = svc.get(gid, token)
    theirs = snapshot(local)
    for key in ("revision", "pieces", "factories", "players", "weather", "completed_rounds", "history"):
        if key == "history":
            assert [h["notation"] for h in ours[key]] == [h["notation"] for h in theirs[key]]
        else:
            assert ours[key] == theirs[key], key
    assert len(legal_actions(decode_game(svc.store.states[gid].doc, svc.store.load(gid)[1]).state)) == len(
        legal_actions(local.state))
    _ = play_ai_turn  # local AI path is covered by the API tests


# DynamoDB reserved words (https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/ReservedWords.html,
# fetched 2026-12-20). A bare reserved attribute name makes the live table reject the whole
# request with ValidationException, which the in-memory store cannot reproduce: E13 found
# `archive` used bare in production.
DYNAMODB_RESERVED = set("""
ABORT ABSOLUTE ACTION ADD AFTER AGENT AGGREGATE ALL ALLOCATE ALTER ANALYZE AND ANY ARCHIVE ARE ARRAY AS ASC ASCII
ASENSITIVE ASSERTION ASYMMETRIC AT ATOMIC ATTACH ATTRIBUTE AUTH AUTHORIZATION AUTHORIZE AUTO AVG BACK BACKUP BASE
BATCH BEFORE BEGIN BETWEEN BIGINT BINARY BIT BLOB BLOCK BOOLEAN BOTH BREADTH BUCKET BULK BY BYTE CALL CALLED CALLING
CAPACITY CASCADE CASCADED CASE CAST CATALOG CHAR CHARACTER CHECK CLASS CLOB CLOSE CLUSTER CLUSTERED CLUSTERING
CLUSTERS COALESCE COLLATE COLLATION COLLECTION COLUMN COLUMNS COMBINE COMMENT COMMIT COMPACT COMPILE COMPRESS
CONDITION CONFLICT CONNECT CONNECTION CONSISTENCY CONSISTENT CONSTRAINT CONSTRAINTS CONSTRUCTOR CONSUMED CONTINUE
CONVERT COPY CORRESPONDING COUNT COUNTER CREATE CROSS CUBE CURRENT CURSOR CYCLE DATA DATABASE DATE DATETIME DAY
DEALLOCATE DEC DECIMAL DECLARE DEFAULT DEFERRABLE DEFERRED DEFINE DEFINED DEFINITION DELETE DELIMITED DEPTH DEREF
DESC DESCRIBE DESCRIPTOR DETACH DETERMINISTIC DIAGNOSTICS DIRECTORIES DISABLE DISCONNECT DISTINCT DISTRIBUTE DO
DOMAIN DOUBLE DROP DUMP DURATION DYNAMIC EACH ELEMENT ELSE ELSEIF EMPTY ENABLE END EQUAL EQUALS ERROR ESCAPE
ESCAPED EVAL EVALUATE EXCEEDED EXCEPT EXCEPTION EXCEPTIONS EXCLUSIVE EXEC EXECUTE EXISTS EXIT EXPLAIN EXPLODE EXPORT
EXPRESSION EXTENDED EXTERNAL EXTRACT FAIL FALSE FAMILY FETCH FIELDS FILE FILTER FILTERING FINAL FINISH FIRST FIXED
FLATTERN FLOAT FOR FORCE FOREIGN FORMAT FORWARD FOUND FREE FROM FULL FUNCTION FUNCTIONS GENERAL GENERATE GET GLOB
GLOBAL GO GOTO GRANT GREATER GROUP GROUPING HANDLER HASH HAVE HAVING HEAP HIDDEN HOLD HOUR IDENTIFIED IDENTITY IF
IGNORE IMMEDIATE IMPORT IN INCLUDING INCLUSIVE INCREMENT INCREMENTAL INDEXED INDEXES INDICATOR INFINITE INITIALLY
INLINE INNER INNTER INOUT INPUT INSENSITIVE INSERT INSTEAD INT INTEGER INTERSECT INTERVAL INTO INVALIDATE IS
ISOLATION ITEM ITEMS ITERATE JOIN KEY KEYS LAG LANGUAGE LARGE LAST LATERAL LEAD LEADING LEAVE LEFT LENGTH LESS
LEVEL LIKE LIMIT LIMITED LINES LIST LOAD LOCAL LOCALTIME LOCALTIMESTAMP LOCATION LOCATOR LOCK LOCKS LOG LOGED LONG
LOOP LOWER MAP MATCH MATERIALIZED MAX MAXLEN MEMBER MERGE METHOD METRICS MIN MINUS MINUTE MISSING MOD MODE MODIFIES
MODIFY MODULE MONTH MULTI MULTISET NAME NAMES NATIONAL NATURAL NCHAR NCLOB NEW NO NONE NOT NULL NULLIF NUMBER
NUMERIC OBJECT OF OFFLINE OFFSET OLD ON ONLINE ONLY OPAQUE OPEN OPERATOR OPTION OR ORDER ORDINALITY OTHER OTHERS
OUT OUTER OUTPUT OVER OVERLAPS OVERRIDE OWNER PAD PARALLEL PARAMETER PARAMETERS PARTIAL PARTITION PARTITIONED
PARTITIONS PATH PERCENT PERCENTILE PERMISSION PERMISSIONS PIPE PIPELINED PLAN POOL POSITION PRECISION PREPARE
PRESERVE PRIMARY PRIOR PRIVATE PRIVILEGES PROCEDURE PROCESSED PROJECT PROJECTION PROPERTY PROVISIONING PUBLIC PUT
QUERY QUIT QUORUM RAISE RANDOM RANGE RANK RAW READ READS REAL REBUILD RECORD RECURSIVE REDUCE REF REFERENCE
REFERENCES REFERENCING REGEXP REGION REINDEX RELATIVE RELEASE REMAINDER RENAME REPEAT REPLACE REQUEST RESET
RESIGNAL RESOURCE RESPONSE RESTORE RESTRICT RESULT RETURN RETURNING RETURNS REVERSE REVOKE RIGHT ROLE ROLES
ROLLBACK ROLLUP ROUTINE ROW ROWS RULE RULES SAMPLE SATISFIES SAVE SAVEPOINT SCAN SCHEMA SCOPE SCROLL SEARCH SECOND
SECTION SEGMENT SEGMENTS SELECT SELF SEMI SENSITIVE SEPARATE SEQUENCE SERIALIZABLE SESSION SET SETS SHARD SHARE
SHARED SHORT SHOW SIGNAL SIMILAR SIZE SKEWED SMALLINT SNAPSHOT SOME SOURCE SPACE SPACES SPARSE SPECIFIC
SPECIFICTYPE SPLIT SQL SQLCODE SQLERROR SQLEXCEPTION SQLSTATE SQLWARNING START STATE STATIC STATUS STORAGE STORE
STORED STREAM STRING STRUCT STYLE SUB SUBMULTISET SUBPARTITION SUBSTRING SUBTYPE SUM SUPER SYMMETRIC SYNONYM SYSTEM
TABLE TABLESAMPLE TEMP TEMPORARY TERMINATED TEXT THAN THEN THROUGHPUT TIME TIMESTAMP TIMEZONE TINYINT TO TOKEN
TOTAL TOUCH TRAILING TRANSACTION TRANSFORM TRANSLATE TRANSLATION TREAT TRIGGER TRIM TRUE TRUNCATE TTL TUPLE TYPE
UNDER UNDO UNION UNIQUE UNIT UNKNOWN UNLOGGED UNNEST UNPROCESSED UNSIGNED UNTIL UPDATE UPPER URL USAGE USE USER
USERS USING UUID VACUUM VALUE VALUED VALUES VARCHAR VARIABLE VARIANCE VARINT VARYING VIEW VIEWS VIRTUAL VOID WAIT
WHEN WHENEVER WHERE WHILE WINDOW WITH WITHIN WITHOUT WORK WRAPPED WRITE YEAR ZONE
""".split())
EXPRESSION_SYNTAX = {"AND", "OR", "NOT", "SET", "REMOVE", "ADD", "DELETE", "BETWEEN", "IN", "attribute_exists",
                     "attribute_not_exists", "attribute_type", "begins_with", "contains", "size", "if_not_exists",
                     "list_append"}


class RecordingDynamo:
    """Stands in for the boto3 DynamoDB client: records every request, answers minimally."""

    class exceptions:  # noqa: N801 - mirrors boto3's client.exceptions
        class ConditionalCheckFailedException(Exception):
            pass

        class TransactionCanceledException(Exception):
            pass

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(**kwargs):
            self.calls.append((name, kwargs))
            return {"Items": [], "Responses": {}, "UnprocessedItems": {}}
        return call


def _expressions(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if k.endswith("Expression") and isinstance(v, str):
                yield k, v
            else:
                yield from _expressions(v)
    elif isinstance(value, list):
        for v in value:
            yield from _expressions(v)


def test_every_dynamodb_expression_aliases_reserved_attribute_names():
    import re

    from cloud.store import Claim, DynamoStore, StateItem

    client = RecordingDynamo()
    store = DynamoStore("t", client)
    item = StateItem(game_id="g", doc={"x": 1}, revision=2, token_digest="d", mode="spectate", status="over",
                     archive="pending", updated=5.0, last_request="r", next_ai_at=1.0)
    calls = [
        lambda: store.create(item),
        lambda: store.load("g"),
        lambda: store.commit(item, 1, [{"ply": 2}], ai_owner="o", slot=Claim("spectator", 0, "o")),
        lambda: store.commit(item, 1, []),
        lambda: store.claim_game("g", 2, "o", 9.0, 1.0),
        lambda: store.release_game("g", "o"),
        lambda: store.claim_slot("interactive", 2, "o", 9.0, 1.0, "g"),
        lambda: store.release_slot(Claim("interactive", 0, "o")),
        lambda: store.hit("create#ip", 1, 30, 9.0),
        lambda: store.set_archived("g", 2, "games/v1/g.json"),
        lambda: store.due("archive", 9.0, 5),
        lambda: store.mark_expiring("g", 2),
        lambda: store.delete_game("g"),
    ]
    for run in calls:
        try:
            run()
        except Exception:  # minimal fake answers; only the recorded requests matter here
            pass
    used = {name for name, _ in client.calls}
    assert {"update_item", "query", "transact_write_items", "put_item"} <= used
    bare = []
    for name, kwargs in client.calls:
        for key, expression in _expressions(kwargs):
            for token in re.findall(r"(?<![:#\w])[A-Za-z_]\w*", expression):
                if token not in EXPRESSION_SYNTAX and token.upper() in DYNAMODB_RESERVED:
                    bare.append((name, key, token))
    assert bare == []

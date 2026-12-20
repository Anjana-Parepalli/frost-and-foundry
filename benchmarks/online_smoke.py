"""Milestone 9A: smoke and bounded concurrency check of online duels on the public URL.

Plays a short duel between two independent clients (separate keys, no shared state),
races several redemptions of one invitation, checks that no response carries a key,
and times the status poll. Small and bounded: about 3 games and under 100 requests.

    python -m benchmarks.online_smoke https://<distribution>.cloudfront.net
"""

from __future__ import annotations

import json
import secrets
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from benchmarks.records import run_metadata, write_result


def call(base: str, method: str, path: str, body=None, key: str | None = None):
    req = urllib.request.Request(base + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {key}"} if key else {})})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    ms = (time.perf_counter() - t0) * 1000
    try:
        data = json.loads(raw)
    except ValueError:
        data = raw.decode(errors="replace")
    return status, data, ms


def main(base: str) -> dict:
    base = base.rstrip("/")
    checks: dict[str, bool] = {}
    timings: dict[str, list[float]] = {"status": [], "get": [], "act": []}

    # 1. Host creates an online game as Black; the guest (independent client) joins as White.
    st, host, _ = call(base, "POST", "/api/games", {"mode": "online", "human": "black"})
    assert st == 200, (st, host)
    gid, host_key, invite = host.pop("id"), host.pop("token"), host.pop("invite")
    checks["host_waits_before_join"] = host["awaiting"] == "opponent" and host["online"]["joined"] is False
    st, early, _ = call(base, "POST", f"/api/games/{gid}/actions",
                        {"revision": 0, "action": {"type": "move", "from": "e7", "to": "e5"}}, host_key)
    checks["no_move_before_join"] = st == 409
    guest_key = secrets.token_urlsafe(32)
    st, guest, _ = call(base, "POST", f"/api/games/{gid}/join", {"invite": invite, "seat_key": guest_key})
    checks["guest_joins_as_white"] = st == 200 and guest["online"]["seat"] == "white" and guest["awaiting"] == "human"
    st, again, _ = call(base, "POST", f"/api/games/{gid}/join", {"invite": invite, "seat_key": guest_key})
    checks["join_retry_same_key_ok"] = st == 200 and again["online"]["seat"] == "white"
    st, other, _ = call(base, "POST", f"/api/games/{gid}/join", {"invite": invite, "seat_key": secrets.token_urlsafe(32)})
    checks["second_guest_rejected"] = st == 409 and other["detail"]["code"] == "invite_used"
    st, nokey, _ = call(base, "GET", f"/api/games/{gid}")
    checks["read_without_key_rejected"] = st == 401

    # 2. Alternate six actions, each side learning of the other's move by polling status.
    seats = {"white": guest_key, "black": host_key}
    revision = 0
    for turn in range(6):
        colour = "white" if turn % 2 == 0 else "black"
        k, opp = seats[colour], seats["black" if colour == "white" else "white"]
        st, snap, ms = call(base, "GET", f"/api/games/{gid}", key=k)
        timings["get"].append(ms)
        assert snap["awaiting"] == "human", snap["awaiting"]
        if turn == 1:
            st, wrong, _ = call(base, "POST", f"/api/games/{gid}/actions",
                                {"revision": revision, "action": snap["legal_actions"][0]}, opp)
            checks["off_turn_seat_rejected"] = st == 409 and wrong["detail"]["code"] == "not_your_turn"
        action = next(a for a in snap["legal_actions"] if a["type"] == "move")
        st, after, ms = call(base, "POST", f"/api/games/{gid}/actions",
                             {"revision": revision, "action": action, "request_id": f"smoke-{gid[:8]}-{turn}"}, k)
        timings["act"].append(ms)
        assert st == 200, (st, after)
        revision = after["revision"]
        st, poll, ms = call(base, "GET", f"/api/games/{gid}/status", key=opp)
        timings["status"].append(ms)
        assert poll["revision"] == revision
    checks["six_alternating_actions"] = revision == 6

    # 3. Black (host) resigns on its own turn? It is White's turn: resigning is always allowed.
    st, done, _ = call(base, "POST", f"/api/games/{gid}/resign", {"revision": revision}, host_key)
    checks["host_resigns_own_side"] = st == 200 and done["result"]["winner"] == "white"
    st, poll, _ = call(base, "GET", f"/api/games/{gid}/status", key=guest_key)
    checks["guest_sees_game_over_by_poll"] = poll.get("over") is True
    st, rec_g, _ = call(base, "GET", f"/api/games/{gid}/record", key=guest_key)
    st2, rec_h, _ = call(base, "GET", f"/api/games/{gid}/record", key=host_key)
    checks["both_seats_export"] = st == st2 == 200 and rec_g == rec_h
    texts = json.dumps([host, guest, again, done, poll, rec_g])
    checks["no_secret_in_responses"] = not any(s in texts for s in (host_key, guest_key, invite))

    # 4. Bounded concurrency: eight simultaneous redemptions of one fresh invitation.
    st, race, _ = call(base, "POST", "/api/games", {"mode": "online", "human": "white"})
    race_id, race_invite = race["id"], race["invite"]
    with ThreadPoolExecutor(8) as pool:
        outcomes = list(pool.map(lambda _: call(base, "POST", f"/api/games/{race_id}/join",
                                                {"invite": race_invite, "seat_key": secrets.token_urlsafe(32)}), range(8)))
    codes = [o[0] if o[0] == 200 else o[1].get("detail", {}).get("code", o[0]) if isinstance(o[1], dict) else o[0]
             for o in outcomes]
    checks["race_exactly_one_join"] = codes.count(200) == 1
    call(base, "POST", f"/api/games/{race_id}/resign", {"revision": 0}, race["token"])

    summary = {k: {"n": len(v), "median_ms": round(statistics.median(v), 1), "max_ms": round(max(v), 1)}
               for k, v in timings.items() if v}
    return {"base": base, "checks": checks, "all_passed": all(checks.values()),
            "race_outcomes": codes, "latency": summary}


if __name__ == "__main__":
    result = main(sys.argv[1])
    path = write_result("online_smoke-m9a", {"meta": run_metadata(), **result})
    print(json.dumps({k: result[k] for k in ("checks", "all_passed", "race_outcomes", "latency")}, indent=1))
    print(path)

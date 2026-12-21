"""E13: bounded end-to-end measurements of the deployed cloud service.

Runs from the developer machine against the public CloudFront URL (or the API
origin directly with the origin header, for backend-only checks). Every request
is a real HTTPS round trip, so latencies include the network to ap-south-1.

    python -m benchmarks.cloud_e2e --base https://<distribution>.cloudfront.net --label m8c

Phases: latency of ordinary routes; engine turns per difficulty; admission under
concurrent load (interactive pool, spectator pool, human play during spectator
saturation); correctness probes (duplicate, stale, unauthorized, wrong mode).
Results go to benchmarks/results/cloud_e2e-<label>-<timestamp>.json.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import threading
import time
import uuid

import httpx

from benchmarks.records import run_metadata, write_result


def pct(values, q):
    values = sorted(values)
    if not values:
        return None
    k = (len(values) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def dist(values):
    return {"n": len(values), "median": pct(values, 0.5), "p95": pct(values, 0.95), "max": max(values) if values else None,
            "mean": statistics.fmean(values) if values else None}


class Client:
    def __init__(self, base: str, origin_secret: str | None):
        self.http = httpx.Client(base_url=base, timeout=40.0, http2=False)
        self.extra = {"X-Origin-Verify": origin_secret} if origin_secret else {}

    def call(self, method: str, path: str, token: str | None = None, body: dict | None = None):
        headers = dict(self.extra)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        t = time.perf_counter()
        r = self.http.request(method, path, headers=headers, json=body)
        return r, time.perf_counter() - t

    def create(self, **body):
        r, _ = self.call("POST", "/api/games", body=body)
        r.raise_for_status()
        data = r.json()
        return data, data.pop("token")


def first_move(snap):
    return next(a for a in snap["legal_actions"] if a["type"] == "move")


def phase_latency(c: Client, n: int) -> dict:
    out: dict = {}
    samples: dict[str, list[float]] = {k: [] for k in ("presets", "create_local", "get", "action", "record", "record_txt",
                                                       "positions", "lab", "health")}
    sizes = {}
    for i in range(n):
        r, s = c.call("GET", "/api/presets"); samples["presets"].append(s)
        r, s = c.call("GET", "/api/health"); samples["health"].append(s)
        r, s = c.call("POST", "/api/games", body={"mode": "local"}); samples["create_local"].append(s)
        snap = r.json(); token = snap.pop("token")
        r, s = c.call("GET", f"/api/games/{snap['id']}", token); samples["get"].append(s)
        for _ in range(2):
            r, s = c.call("POST", f"/api/games/{snap['id']}/actions", token,
                          {"revision": snap["revision"], "action": first_move(snap), "request_id": uuid.uuid4().hex})
            samples["action"].append(s)
            snap = r.json()
        r, s = c.call("GET", f"/api/games/{snap['id']}/record", token); samples["record"].append(s)
        r, s = c.call("GET", f"/api/games/{snap['id']}/record.txt", token); samples["record_txt"].append(s)
        r, s = c.call("GET", f"/api/games/{snap['id']}/positions", token); samples["positions"].append(s)
        if i < 5:
            r, s = c.call("GET", "/api/lab"); samples["lab"].append(s)
            sizes["lab_bytes_on_wire"] = int(r.headers.get("content-length") or 0)
            sizes["lab_content_encoding"] = r.headers.get("content-encoding")
    for k, v in samples.items():
        out[k] = dist(v)
    out["sizes"] = sizes
    return out


def _versus_turns(c: Client, preset: str, turns: int) -> list[dict]:
    """Engine plays White; the 'human' (Black) answers with its first legal move."""
    snap, token = c.create(mode="versus", human="black", ai=preset)
    rows = []
    while len(rows) < turns and snap["result"] is None:
        if snap["awaiting"] == "ai":
            r, s = c.call("POST", f"/api/games/{snap['id']}/ai-move", token,
                          {"revision": snap["revision"], "request_id": uuid.uuid4().hex})
            if r.status_code == 503:
                time.sleep(float(r.headers.get("retry-after", "2")))
                continue
            r.raise_for_status()
            snap = r.json()
            eng = snap["history"][-1]["engine"]
            rows.append({"latency_s": s, "elapsed_s": eng.get("elapsed_s"), "depth": eng.get("completed_depth"),
                         "nodes": eng.get("nodes"), "fallback": eng.get("fallback"), "timed_out": eng.get("timed_out"),
                         "ply": len(snap["history"])})
        else:
            r, _ = c.call("POST", f"/api/games/{snap['id']}/actions", token,
                          {"revision": snap["revision"], "action": snap["legal_actions"][0], "request_id": uuid.uuid4().hex})
            r.raise_for_status()
            snap = r.json()
    return rows


def phase_engines(c: Client, turns: int) -> dict:
    out = {}
    for preset in ("recruit", "commander", "general", "marshal"):
        rows = _versus_turns(c, preset, turns)
        out[preset] = {
            "turns": rows,
            "latency_s": dist([r["latency_s"] for r in rows]),
            "engine_elapsed_s": dist([r["elapsed_s"] for r in rows]),
            "overhead_s": dist([r["latency_s"] - r["elapsed_s"] for r in rows]),
            "depth_mean": statistics.fmean(r["depth"] for r in rows),
            "nodes": dist([r["nodes"] for r in rows]),
            "fallbacks": sum(bool(r["fallback"]) for r in rows),
        }
    return out


def phase_admission(c: Client, seconds: float) -> dict:
    """Saturate both engine pools while a local two-player game keeps moving."""
    stop = time.perf_counter() + seconds
    log: dict[str, list] = {"interactive": [], "spectator": [], "human": []}
    lock = threading.Lock()

    def interactive_loop():
        snap, token = c.create(mode="versus", human="black", ai="general")
        while time.perf_counter() < stop and snap["result"] is None:
            if snap["awaiting"] == "ai":
                r, s = c.call("POST", f"/api/games/{snap['id']}/ai-move", token, {"revision": snap["revision"]})
                with lock:
                    log["interactive"].append({"status": r.status_code, "s": s, "retry_after": r.headers.get("retry-after")})
                if r.status_code == 200:
                    snap = r.json()
                else:
                    time.sleep(float(r.headers.get("retry-after", "1")))
            else:
                r, _ = c.call("POST", f"/api/games/{snap['id']}/actions", token,
                              {"revision": snap["revision"], "action": snap["legal_actions"][0]})
                snap = r.json() if r.status_code == 200 else c.call("GET", f"/api/games/{snap['id']}", token)[0].json()

    def spectator_loop():
        snap, token = c.create(mode="spectate", ai="marshal")
        while time.perf_counter() < stop and snap["result"] is None:
            r, s = c.call("POST", f"/api/games/{snap['id']}/spectate-move", token, {"revision": snap["revision"]})
            with lock:
                log["spectator"].append({"status": r.status_code, "s": s, "retry_after": r.headers.get("retry-after")})
            if r.status_code == 200:
                snap = r.json()
            else:
                time.sleep(min(float(r.headers.get("retry-after", "1")), 5))

    def human_loop():
        snap, token = c.create(mode="local")
        while time.perf_counter() < stop and snap["result"] is None:
            r, s = c.call("POST", f"/api/games/{snap['id']}/actions", token,
                          {"revision": snap["revision"], "action": snap["legal_actions"][0]})
            with lock:
                log["human"].append({"status": r.status_code, "s": s})
            snap = r.json()
            time.sleep(0.5)

    threads = [threading.Thread(target=interactive_loop) for _ in range(4)]
    threads += [threading.Thread(target=spectator_loop) for _ in range(3)]
    threads += [threading.Thread(target=human_loop)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    summary = {}
    for k, rows in log.items():
        codes: dict[str, int] = {}
        for r in rows:
            codes[str(r["status"])] = codes.get(str(r["status"]), 0) + 1
        summary[k] = {"requests": len(rows), "status_counts": codes,
                      "latency_ok_s": dist([r["s"] for r in rows if r["status"] == 200]),
                      "latency_rejected_s": dist([r["s"] for r in rows if r["status"] != 200])}
    return {"seconds": seconds, "clients": {"interactive_general": 4, "spectator_marshal": 3, "local_human": 1},
            "summary": summary}


def phase_correctness(c: Client) -> dict:
    out = {}
    snap, token = c.create(mode="local")
    gid = snap["id"]
    body = {"revision": 0, "action": first_move(snap), "request_id": "dup-" + uuid.uuid4().hex[:12]}
    r1, _ = c.call("POST", f"/api/games/{gid}/actions", token, body)
    r2, _ = c.call("POST", f"/api/games/{gid}/actions", token, body)
    out["duplicate_request"] = {"first": r1.status_code, "retry": r2.status_code,
                                "same_snapshot": r1.json() == r2.json(), "revision": r2.json()["revision"]}
    r3, _ = c.call("POST", f"/api/games/{gid}/actions", token, {**body, "request_id": "other-" + uuid.uuid4().hex[:8]})
    out["stale_request"] = {"status": r3.status_code, "code": r3.json()["detail"]["code"]}
    r4, _ = c.call("GET", f"/api/games/{gid}", "not-the-key")
    r5, _ = c.call("GET", f"/api/games/{gid}")
    r6, _ = c.call("POST", f"/api/games/{gid}/actions", "not-the-key", {"revision": 1, "action": first_move(r1.json())})
    out["unauthorized"] = {"wrong_key_read": r4.status_code, "no_key_read": r5.status_code, "wrong_key_action": r6.status_code}
    r7, _ = c.call("POST", f"/api/games/{gid}/ai-move", token, {"revision": 1})
    r8, _ = c.call("POST", f"/api/games/{gid}/spectate-move", token, {"revision": 1})
    out["wrong_mode"] = {"ai_move_on_local": [r7.status_code, r7.json()["detail"]["code"]],
                         "spectate_move_on_local": [r8.status_code, r8.json()["detail"]["code"]]}
    r9, _ = c.call("POST", f"/api/games/{gid}/actions", token, {"revision": 1, "action": {"type": "move", "from": "a1", "to": "a8"}})
    after, _ = c.call("GET", f"/api/games/{gid}", token)
    out["illegal_action"] = {"status": r9.status_code, "revision_after": after.json()["revision"]}
    r10, _ = c.call("POST", f"/api/games/{gid}/resign", token, {"revision": 1})
    out["resign"] = {"status": r10.status_code, "result": r10.json().get("result"), "seed_revealed": r10.json().get("seed") is not None}
    out["resigned_game_id"] = gid
    return out


def phase_faults(c: Client, stack: str, region: str) -> dict:
    """Fault injection against the live table (needs AWS credentials for the account):
    dead and live admission leases, and an archive retry after a simulated crash between
    the S3 write and the 'archived' mark."""
    import boto3

    cfn = boto3.client("cloudformation", region_name=region)
    outputs = {o["OutputKey"]: o["OutputValue"] for o in cfn.describe_stacks(StackName=stack)["Stacks"][0]["Outputs"]}
    table, bucket = outputs["TableName"], outputs["ArchiveBucketName"]
    sweep_fn = cfn.describe_stack_resource(StackName=stack, LogicalResourceId="SweepFunction")[
        "StackResourceDetail"]["PhysicalResourceId"]
    ddb = boto3.client("dynamodb", region_name=region)
    s3 = boto3.client("s3", region_name=region)
    lam = boto3.client("lambda", region_name=region)
    out: dict = {}

    def occupy(until: float) -> None:
        for n in range(2):  # InteractiveSlots = 2
            ddb.put_item(TableName=table, Item={"pk": {"S": "SLOT#interactive"}, "sk": {"S": str(n)},
                                                "owner": {"S": "probe"}, "until": {"N": repr(until)}, "game": {"S": "probe"}})

    def release() -> None:
        for n in range(2):
            try:
                ddb.update_item(TableName=table, Key={"pk": {"S": "SLOT#interactive"}, "sk": {"S": str(n)}},
                                UpdateExpression="REMOVE #o, #u, #g", ConditionExpression="#o = :me",
                                ExpressionAttributeNames={"#o": "owner", "#u": "until", "#g": "game"},
                                ExpressionAttributeValues={":me": {"S": "probe"}})
            except ddb.exceptions.ConditionalCheckFailedException:
                pass

    def engine_turn():
        snap, token = c.create(mode="versus", human="black", ai="recruit")
        r, s = c.call("POST", f"/api/games/{snap['id']}/ai-move", token, {"revision": 0})
        after, _ = c.call("GET", f"/api/games/{snap['id']}", token)
        return {"status": r.status_code, "retry_after": r.headers.get("retry-after"), "latency_s": s,
                "revision_after": after.json()["revision"]}

    try:
        occupy(time.time() - 120)  # holders that died two minutes ago
        out["dead_leases_recovered"] = engine_turn()
        occupy(time.time() + 40)  # both slots held by live searches
        out["live_leases_reject"] = engine_turn()
    finally:
        release()
    out["after_release"] = engine_turn()

    snap, token = c.create(mode="local")
    gid = snap["id"]
    c.call("POST", f"/api/games/{gid}/actions", token, {"revision": 0, "action": first_move(snap)})
    c.call("POST", f"/api/games/{gid}/resign", token, {"revision": 1})
    key = {"pk": {"S": f"G#{gid}"}, "sk": {"S": "S"}}
    state = ddb.get_item(TableName=table, Key=key, ConsistentRead=True)["Item"]
    obj_key = f"games/v1/{gid}.json"
    versions = lambda: len(s3.list_object_versions(Bucket=bucket, Prefix=obj_key).get("Versions", []))  # noqa: E731
    before = {"archive": state["archive"]["S"], "object_versions": versions()}
    ddb.update_item(TableName=table, Key=key,
                    UpdateExpression="SET #a = :p, gsi1pk = :k, gsi1sk = :t REMOVE archive_key",
                    ConditionExpression="#a = :done",
                    ExpressionAttributeNames={"#a": "archive"},  # reserved word
                    ExpressionAttributeValues={":p": {"S": "pending"}, ":k": {"S": "archive"},
                                               ":t": {"N": repr(time.time() - 3600)}, ":done": {"S": "archived"}})
    swept = json.loads(lam.invoke(FunctionName=sweep_fn, InvocationType="RequestResponse")["Payload"].read())
    state = ddb.get_item(TableName=table, Key=key, ConsistentRead=True)["Item"]
    out["archive_retry"] = {"game": gid, "inline": before, "sweep": swept, "archive_after": state["archive"]["S"],
                            "object_versions_after": versions(), "still_indexed": "gsi1pk" in state}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--label", default="m8c")
    ap.add_argument("--phases", default="latency,engines,admission,correctness")
    ap.add_argument("--latency-n", type=int, default=15)
    ap.add_argument("--engine-turns", type=int, default=8)
    ap.add_argument("--admission-s", type=float, default=45.0)
    ap.add_argument("--stack", default="frost-foundry", help="backend stack, for the faults phase")
    ap.add_argument("--experiment", default="E13 cloud end-to-end measurements")
    ap.add_argument("--quota", type=int, default=10, help="account Lambda concurrency quota at run time (recorded only)")
    ap.add_argument("--reserved", default="none",
                    help="function reservations at run time, recorded only, e.g. gameplay=20,interactive=8,spectator=3,sweep=2")
    args = ap.parse_args()
    c = Client(args.base, os.environ.get("ORIGIN_SECRET"))
    started = time.perf_counter()
    results: dict = {}
    for phase in args.phases.split(","):
        t = time.perf_counter()
        try:
            if phase == "latency":
                results[phase] = phase_latency(c, args.latency_n)
            elif phase == "engines":
                results[phase] = phase_engines(c, args.engine_turns)
            elif phase == "admission":
                results[phase] = phase_admission(c, args.admission_s)
            elif phase == "correctness":
                results[phase] = phase_correctness(c)
            elif phase == "faults":
                results[phase] = phase_faults(c, args.stack, "ap-south-1")
        except Exception as exc:  # keep other phases' evidence
            results[phase] = {"error": f"{type(exc).__name__}: {exc}"}
        results.setdefault(phase, {})["wall_s"] = round(time.perf_counter() - t, 1)
        print(phase, "done", round(time.perf_counter() - t, 1), "s", flush=True)
    health, _ = c.call("GET", "/api/health")
    payload = {
        "experiment": args.experiment,
        "base_url_kind": "cloudfront" if "cloudfront" in args.base else "api-origin",
        "region": "ap-south-1",
        "release": health.json().get("release"),
        "client": "developer laptop (India), HTTPS over the public internet",
        "configuration": {"interactive_slots": 2, "spectator_slots": 1, "spectator_pause_s": 5,
                          "ai_memory_mb": 1769, "gameplay_memory_mb": 1024, "architecture": "arm64",
                          "lambda_concurrency_quota": args.quota,
                          "reserved_concurrency": args.reserved},
        "wall_s": round(time.perf_counter() - started, 1),
        "results": results,
        **run_metadata(),
    }
    path = write_result(f"cloud_e2e-{args.label}", payload)
    print(path)


if __name__ == "__main__":
    main()

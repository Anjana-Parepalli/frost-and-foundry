"""AWS Lambda entry points (API Gateway HTTP API, payload format 2.0).

Three workload functions, each routed to directly by API Gateway:

* ``gameplay``       games, human actions (local and versus), resign, records, lab, health
* ``interactive_ai`` the engine's turn in a versus game
* ``spectator_ai``   the next engine turn in a spectated game (paced, separate capacity)

plus ``sweep`` (scheduled archive recovery and inactive-session expiry). Every
function is the same package; the routes differ only in which service call they make.
Logs carry no session keys, seeds or RNG state.
"""

from __future__ import annotations

import base64
import gzip
import hmac
import json
import os
import time
from pathlib import Path

from api.controller import AI_PRESETS, DEFAULT_AI, DIFFICULTIES
from core.maps import catalogue
from cloud.archive import S3Archive
from cloud.service import GameService, ServiceError, Settings, retry_after_header
from cloud.store import DynamoStore

HERE = Path(__file__).resolve().parent
RELEASE = os.environ.get("RELEASE", "dev")
MAX_BODY = 8 * 1024


def _settings() -> Settings:
    env = os.environ
    return Settings(
        interactive_slots=int(env.get("INTERACTIVE_SLOTS", "2")),
        spectator_slots=int(env.get("SPECTATOR_SLOTS", "1")),
        spectator_pause_s=float(env.get("SPECTATOR_PAUSE_S", "5")),
        lease_margin_s=float(env.get("LEASE_MARGIN_S", "20")),
        creates_per_hour=int(env.get("CREATES_PER_HOUR", "30")),
    )


_service: GameService | None = None


def service() -> GameService:
    global _service
    if _service is None:
        _service = GameService(DynamoStore(os.environ["TABLE"]), S3Archive(os.environ["ARCHIVE_BUCKET"]), _settings())
    return _service


def _lab() -> dict:
    return json.loads((HERE / "lab.json").read_text())


def _response(status: int, body, headers: dict | None = None, event: dict | None = None, text: bool = False) -> dict:
    raw = (body if text else json.dumps(body, separators=(",", ":"))).encode()
    out = {"content-type": "text/plain; charset=utf-8" if text else "application/json",
           "cache-control": "no-store", "x-content-type-options": "nosniff", **(headers or {})}
    accepts = (event or {}).get("headers", {}).get("accept-encoding", "")
    if len(raw) > 1024 and "gzip" in accepts:
        out["content-encoding"] = "gzip"
        out["vary"] = "accept-encoding"
        return {"statusCode": status, "headers": out, "isBase64Encoded": True,
                "body": base64.b64encode(gzip.compress(raw, compresslevel=6)).decode()}
    return {"statusCode": status, "headers": out, "body": raw.decode()}


def _error(exc: ServiceError, event: dict) -> dict:
    return _response(exc.status, {"detail": {"code": exc.code, "message": exc.message}},
                     retry_after_header(exc), event)


def _body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    if len(raw) > MAX_BODY:
        raise ServiceError("malformed", "request body too large")
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise ServiceError("malformed", "request body must be JSON") from exc
    if not isinstance(body, dict):
        raise ServiceError("malformed", "request body must be a JSON object")
    return body


def _token(event: dict) -> str | None:
    auth = event.get("headers", {}).get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else None


def _viewer(event: dict) -> str | None:
    """The viewer's IP, from the header CloudFront adds (``ip:port``)."""
    addr = event.get("headers", {}).get("cloudfront-viewer-address")
    return addr.rsplit(":", 1)[0] if addr else event.get("requestContext", {}).get("http", {}).get("sourceIp")


def _from_cloudfront(event: dict) -> bool:
    """Requests must come through CloudFront, which adds a secret origin header."""
    secret = os.environ.get("ORIGIN_SECRET")
    if not secret:
        return True  # local runs and tests
    return hmac.compare_digest(event.get("headers", {}).get("x-origin-verify", ""), secret)


def _log(event: dict, status: int, started: float, **extra) -> None:
    ctx = event.get("requestContext", {})
    print(json.dumps({"event": "request", "route": event.get("routeKey"), "status": status,
                      "ms": round((time.perf_counter() - started) * 1000, 1), "request": ctx.get("requestId"),
                      "release": RELEASE, **extra}))


def _dispatch(event: dict, routes: dict) -> dict:
    started = time.perf_counter()
    route = event.get("routeKey", "")
    if not _from_cloudfront(event):
        _log(event, 403, started)
        return _response(403, {"detail": {"code": "forbidden", "message": "use the public site"}})
    handler = routes.get(route)
    if handler is None:
        _log(event, 404, started)
        return _response(404, {"detail": {"code": "not_found", "message": "unknown route"}}, event=event)
    params = event.get("pathParameters") or {}
    try:
        result = handler(event, params)
        status = 200
        response = result if isinstance(result, dict) and "statusCode" in result else _response(200, result, event=event)
    except ServiceError as exc:
        status = exc.status
        response = _error(exc, event)
    _log(event, status, started)
    return response


# --- routes --------------------------------------------------------------------------------


def _presets(event, params):
    return {"default": DEFAULT_AI, "presets": AI_PRESETS, "difficulties": [{"id": k, **v} for k, v in DIFFICULTIES.items()],
            "spectator_pause_s": _settings().spectator_pause_s, "client_seeds": False, "online": True,
            "maps": catalogue()}


def _evidence(event, params):
    name = params.get("name", "")
    allowed = set(_lab().get("evidence", []))
    path = HERE / "evidence" / name
    if name not in allowed or not path.is_file():
        raise ServiceError("not_found", "unknown evidence file")
    return _response(200, path.read_text(), {"content-type": "application/json" if name.endswith(".json") else "text/plain",
                                             "cache-control": "public, max-age=3600"}, event, text=True)


def _record_text(event, params):
    return _response(200, service().record(params["id"], _token(event), text=True), event=event, text=True)


GAMEPLAY = {
    "GET /api/health": lambda e, p: {"ok": True, "release": RELEASE},
    "GET /api/presets": _presets,
    "GET /api/lab": lambda e, p: _lab(),
    "GET /api/lab/evidence/{name}": _evidence,
    "POST /api/games": lambda e, p: service().create(_body(e), _viewer(e)),
    "GET /api/games/{id}": lambda e, p: service().get(p["id"], _token(e)),
    "POST /api/games/{id}/actions": lambda e, p: service().act(p["id"], _token(e), _body(e)),
    "POST /api/games/{id}/resign": lambda e, p: service().resign(p["id"], _token(e), _body(e)),
    "GET /api/games/{id}/record": lambda e, p: service().record(p["id"], _token(e)),
    "GET /api/games/{id}/record.txt": _record_text,
    "GET /api/games/{id}/positions": lambda e, p: service().positions(p["id"], _token(e)),
    "GET /api/games/{id}/status": lambda e, p: service().status(p["id"], _token(e)),
    "POST /api/games/{id}/join": lambda e, p: service().join(p["id"], _body(e), _viewer(e)),
}
INTERACTIVE = {"POST /api/games/{id}/ai-move": lambda e, p: service().ai_turn(p["id"], _token(e), _body(e), "versus")}
SPECTATOR = {"POST /api/games/{id}/spectate-move": lambda e, p: service().ai_turn(p["id"], _token(e), _body(e), "spectate")}


def gameplay(event, context):
    return _dispatch(event, GAMEPLAY)


def interactive_ai(event, context):
    return _dispatch(event, INTERACTIVE)


def spectator_ai(event, context):
    return _dispatch(event, SPECTATOR)


def sweep(event, context):
    started = time.perf_counter()
    done = service().sweep()
    print(json.dumps({"event": "sweep", **done, "ms": round((time.perf_counter() - started) * 1000, 1)}))
    return done

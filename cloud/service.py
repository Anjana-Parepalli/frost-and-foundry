"""Cloud game service: durable sessions on top of the authoritative controller.

Each request loads the session (consistent read), applies the same controller
logic the local server uses, and commits the new state and any new history
entries in one transaction conditioned on the expected revision. A rejected
request writes nothing, so it consumes neither resources nor weather draws.

AI turns: admission lease (fixed slots per pool) -> per-game claim -> search with
no transaction held -> validate -> commit fenced on revision, game claim and the
lease. A late result (lease or claim lost, revision moved) is rejected.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import random
import secrets
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from api.controller import (
    DIFFICULTIES,
    ControllerError,
    Game,
    apply_ai_action,
    choose_ai_action,
    normalize_preset,
    resign as controller_resign,
    submit_human_action,
)
from api.record import game_record, record_text
from api.serialize import positions, snapshot
from cloud.codec import CodecError, decode_game, encode_game
from cloud.store import Claim, Conflict, StateItem
from core.board import Player
from core.rules import initial_state

STATUS = {"not_found": 404, "malformed": 422, "illegal": 422, "stale": 409, "not_your_turn": 409,
          "game_over": 409, "busy": 503, "wrong_mode": 409, "unauthorized": 401, "paced": 429,
          "rate_limited": 429, "unavailable": 410}


class ServiceError(Exception):
    def __init__(self, code: str, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.code, self.message, self.retry_after = code, message, retry_after
        self.status = STATUS[code]


@dataclass(frozen=True)
class Settings:
    interactive_slots: int = 2
    spectator_slots: int = 1
    spectator_pause_s: float = 5.0
    lease_margin_s: float = 20.0  # lease = search budget + margin; must exceed the function timeout
    creates_per_hour: int = 30  # per viewer address
    inactivity_s: float = 7 * 24 * 3600


POOLS = {"versus": "interactive", "spectate": "spectator"}


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> float:
    return time.time()


def _request_id(body: dict) -> str | None:
    rid = body.get("request_id")
    if rid is None:
        return None
    if not isinstance(rid, str) or not 8 <= len(rid) <= 64:
        raise ServiceError("malformed", "request_id must be a string of 8-64 characters")
    return rid


def _revision(body: dict) -> int:
    rev = body.get("revision")
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 0:
        raise ServiceError("malformed", "revision must be a non-negative integer")
    return rev


def _item(game: Game, token_digest: str, now: float, previous: StateItem | None = None,
          request_id: str | None = None, next_ai_at: float | None = None) -> StateItem:
    over = game.result is not None
    archive = previous.archive if previous else "none"
    if over and archive == "none":
        archive = "pending"  # set in the same transaction as the terminal commit
    return StateItem(
        game_id=game.id, doc=encode_game(game), revision=game.revision, token_digest=token_digest,
        mode=game.mode, status="over" if over else "active", archive=archive, updated=now,
        last_request=request_id if request_id else (previous.last_request if previous else None),
        next_ai_at=next_ai_at if next_ai_at is not None else (previous.next_ai_at if previous else 0.0),
    )


class GameService:
    def __init__(self, store, archive, settings: Settings = Settings(), search=choose_ai_action, log=print):
        self.store, self.archive, self.settings, self.search, self.log = store, archive, settings, search, log

    # --- sessions -----------------------------------------------------------------------
    def create(self, body: dict, viewer: str | None, now: float | None = None) -> dict:
        now = _now() if now is None else now
        if viewer and not self.store.hit(f"create#{viewer}", int(now // 3600), self.settings.creates_per_hour, now + 7200):
            raise ServiceError("rate_limited", "too many new games from this address; try again later",
                               retry_after=3600 - now % 3600)
        mode = body.get("mode", "versus")
        human = body.get("human", "white")
        if mode not in ("versus", "local", "spectate") or human not in ("white", "black"):
            raise ServiceError("malformed", "mode must be versus, local or spectate; human must be white or black")
        try:
            ai = normalize_preset(body.get("ai") or "commander")
            black_ai = normalize_preset(body.get("black_ai")) if body.get("black_ai") else None
        except ControllerError as exc:
            raise ServiceError(exc.code, exc.message) from exc
        seats: dict[Player, str | None]
        if mode == "versus":
            seats = {p: None if p is Player[human.upper()] else ai for p in Player}
        elif mode == "local":
            seats = {p: None for p in Player}
        else:
            seats = {Player.WHITE: ai, Player.BLACK: black_ai or ai}
        # The seed is always chosen by the server: a client-chosen seed would reveal future weather.
        seed = secrets.randbelow(2**31)
        state = initial_state()
        game = Game(id=uuid.uuid4().hex, seed=seed, seats=seats, state=state, weather_rng=random.Random(seed),
                    agents={}, start=state, created=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        token = secrets.token_urlsafe(32)
        self.store.create(_item(game, digest(token), now))
        return {**snapshot(game), "token": token}

    def _load(self, game_id: str, token: str | None) -> tuple[Game, StateItem]:
        if not isinstance(game_id, str) or not 1 <= len(game_id) <= 64:
            raise ServiceError("not_found", "unknown game")
        loaded = self.store.load(game_id)
        if loaded is None:
            raise ServiceError("not_found", "unknown game")
        item, history = loaded
        if not token or not hmac.compare_digest(digest(token), item.token_digest):
            raise ServiceError("unauthorized", "this game needs its session key")
        if item.expiring:
            raise ServiceError("unavailable", "this game expired after a week without moves")
        try:
            return decode_game(item.doc, history), item
        except CodecError as exc:
            raise ServiceError("unavailable", f"this game cannot be resumed: {exc}") from exc

    def get(self, game_id: str, token: str | None) -> dict:
        return snapshot(self._load(game_id, token)[0])

    def record(self, game_id: str, token: str | None, text: bool = False):
        record = game_record(self._load(game_id, token)[0])
        return record_text(record) if text else record

    def positions(self, game_id: str, token: str | None) -> list[dict]:
        return positions(self._load(game_id, token)[0])

    # --- commits --------------------------------------------------------------------------
    def _replayed(self, game: Game, item: StateItem, revision: int, request_id: str | None) -> dict | None:
        """The current snapshot if this request already succeeded (its response was lost)."""
        if request_id and revision < game.revision and item.last_request == request_id:
            return snapshot(game)
        return None

    def _commit(self, game: Game, item: StateItem, revision: int, request_id: str | None, now: float,
                ai_owner: str | None = None, slot: Claim | None = None, next_ai_at: float | None = None) -> None:
        new = game.history[item.doc["plies"]:]
        for entry in new:
            if request_id:
                entry["request_id"] = request_id
        try:
            self.store.commit(_item(game, item.token_digest, now, item, request_id, next_ai_at), revision, new,
                              ai_owner=ai_owner, slot=slot)
        except Conflict as exc:
            raise ServiceError("stale", "the game changed while this request ran; reload and try again") from exc
        if game.result is not None:
            self.try_archive(game)

    def _controller(self, fn, *args):
        try:
            return fn(*args)
        except ControllerError as exc:
            raise ServiceError(exc.code, exc.message) from exc

    def act(self, game_id: str, token: str | None, body: dict, now: float | None = None) -> dict:
        now = _now() if now is None else now
        revision, request_id = _revision(body), _request_id(body)
        action = body.get("action")
        if not isinstance(action, dict):
            raise ServiceError("malformed", "action must be an object")
        game, item = self._load(game_id, token)
        replay = self._replayed(game, item, revision, request_id)
        if replay is not None:
            return replay
        self._controller(submit_human_action, game, revision, action)
        self._commit(game, item, revision, request_id, now)
        return snapshot(game)

    def resign(self, game_id: str, token: str | None, body: dict, now: float | None = None) -> dict:
        now = _now() if now is None else now
        revision, request_id = _revision(body), _request_id(body)
        game, item = self._load(game_id, token)
        replay = self._replayed(game, item, revision, request_id)
        if replay is not None:
            return replay
        self._controller(controller_resign, game, revision)
        self._commit(game, item, revision, request_id, now)
        return snapshot(game)

    def ai_turn(self, game_id: str, token: str | None, body: dict, mode: str, now: float | None = None) -> dict:
        """One engine turn: ``mode`` is the route's workload ("versus" or "spectate"), checked against the stored game."""
        now = _now() if now is None else now
        revision, request_id = _revision(body), _request_id(body)
        game, item = self._load(game_id, token)
        replay = self._replayed(game, item, revision, request_id)
        if replay is not None:
            return replay
        if game.mode != mode:
            raise ServiceError("wrong_mode", f"this route serves {mode} games; this game is {game.mode}")
        if game.result is not None:
            raise ServiceError("game_over", "the game is over")
        if revision != game.revision:
            raise ServiceError("stale", f"stale revision {revision}; current is {game.revision}")
        if game.is_human(game.state.active):
            raise ServiceError("not_your_turn", "it is a human player's turn")
        if item.next_ai_at > now:
            raise ServiceError("paced", "spectated games advance at most once every few seconds",
                               retry_after=item.next_ai_at - now)
        preset = game.seats[game.state.active]
        assert preset is not None
        budget = DIFFICULTIES[preset]["time_budget_s"]
        pool = POOLS[mode]
        capacity = self.settings.interactive_slots if pool == "interactive" else self.settings.spectator_slots
        owner = uuid.uuid4().hex
        until = now + budget + self.settings.lease_margin_s
        claim = self.store.claim_slot(pool, capacity, owner, until, now, game_id)
        if claim is None:
            self.log(json.dumps({"event": "admission", "pool": pool, "result": "busy"}))
            raise ServiceError("busy", "all engines are busy; try again in a moment", retry_after=2 if pool == "interactive" else 5)
        claimed_game = False
        try:
            try:
                self.store.claim_game(game_id, revision, owner, until, now)
                claimed_game = True
            except Conflict as exc:
                raise ServiceError("stale", "another engine turn or move is in progress; reload and try again") from exc
            started = time.perf_counter()
            action, info = self.search(game.state, preset)
            search_s = time.perf_counter() - started
            self._controller(apply_ai_action, game, action, info)
            done = _now()
            next_ai_at = done + self.settings.spectator_pause_s if mode == "spectate" else 0.0
            self._commit(game, item, revision, request_id, done, ai_owner=owner, slot=claim, next_ai_at=next_ai_at)
            claimed_game = False  # the commit cleared the claim and released the lease
            claim = None
            self.log(json.dumps({"event": "search", "pool": pool, "preset": preset, "budget_s": budget,
                                 "search_s": round(search_s, 4), "depth": info.get("completed_depth"),
                                 "nodes": info.get("nodes"), "fallback": info.get("fallback"),
                                 "timed_out": info.get("timed_out")}))
            return snapshot(game)
        finally:
            if claimed_game:
                self.store.release_game(game_id, owner)
            if claim is not None:
                self.store.release_slot(claim)

    # --- archival -------------------------------------------------------------------------
    def try_archive(self, game: Game) -> bool:
        """Write the immutable record of a finished game, then mark it archived. Safe to repeat."""
        key = f"games/v1/{game.id}.json"
        body = json.dumps(game_record(game), sort_keys=True, separators=(",", ":")).encode()
        try:
            self.archive.put_once(key, body)
            self.store.set_archived(game.id, game.revision, key)
            self.log(json.dumps({"event": "archived", "game": game.id, "bytes": len(body)}))
            return True
        except Conflict:
            return True  # already archived
        except Exception as exc:  # recovered by the scheduled sweep
            self.log(json.dumps({"event": "archive_failed", "game": game.id, "error": type(exc).__name__}))
            return False

    def sweep(self, now: float | None = None, limit: int = 25) -> dict:
        """Scheduled reconciliation: archive finished games whose inline archive failed, and
        remove sessions inactive for longer than the retention period (never pending archives)."""
        now = _now() if now is None else now
        done = {"archived": 0, "archive_failed": 0, "expired": 0}
        for game_id in self.store.due("archive", now - 60, limit):
            loaded = self.store.load(game_id)
            if loaded is None:
                continue
            item, history = loaded
            ok = item.archive == "pending" and self.try_archive(decode_game(item.doc, history))
            done["archived" if ok else "archive_failed"] += 1
        for game_id in self.store.due("expiring", now, limit):
            self.store.delete_game(game_id)
            done["expired"] += 1
        for game_id in self.store.due("active", now - self.settings.inactivity_s, limit):
            loaded = self.store.load(game_id)
            if loaded is None:
                continue
            try:
                self.store.mark_expiring(game_id, loaded[0].revision)
            except Conflict:
                continue  # moved or finished meanwhile
            self.store.delete_game(game_id)
            done["expired"] += 1
        return done


def retry_after_header(exc: ServiceError) -> dict:
    return {} if exc.retry_after is None else {"retry-after": str(max(1, math.ceil(exc.retry_after)))}


__all__ = ["GameService", "ServiceError", "Settings", "digest", "retry_after_header", "replace"]

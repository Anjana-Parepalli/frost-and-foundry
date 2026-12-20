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
from cloud.codec import RULESETS, CodecError, decode_game, decode_state, encode_game
from cloud.store import Claim, Conflict, StateItem
from core.board import Player
from core.maps import choose_map, deposit_list, describe
from core.rules import initial_state

STATUS = {"not_found": 404, "malformed": 422, "illegal": 422, "stale": 409, "not_your_turn": 409,
          "game_over": 409, "busy": 503, "wrong_mode": 409, "unauthorized": 401, "paced": 429,
          "rate_limited": 429, "unavailable": 410, "not_joined": 409, "invite_used": 409,
          "invite_expired": 410, "invite_invalid": 403}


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
    invite_ttl_s: float = 24 * 3600  # online invitations: single use, expire after a day


POOLS = {"versus": "interactive", "spectate": "spectator"}


# Online games: a side to move that has not polled (and has not moved) for this long may be
# declared to have left; the waiting player can then claim the game.
ABANDON_AFTER_S = 120.0
SEEN_WRITE_EVERY_S = 15.0  # presence writes per seat at most this often


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _key_shaped(value, lo: int = 32, hi: int = 128) -> bool:
    """A URL-safe random secret of plausible length (base64url alphabet)."""
    return (isinstance(value, str) and lo <= len(value) <= hi
            and all(c.isascii() and (c.isalnum() or c in "-_") for c in value))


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
          request_id: str | None = None, next_ai_at: float | None = None, **seats) -> StateItem:
    """``seats``: online seat fields for a new item; later items copy them from ``previous``."""
    over = game.result is not None
    archive = previous.archive if previous else "none"
    if over and archive == "none":
        archive = "pending"  # set in the same transaction as the terminal commit
    return StateItem(
        game_id=game.id, doc=encode_game(game), revision=game.revision, token_digest=token_digest,
        mode=game.mode, status="over" if over else "active", archive=archive, updated=now,
        last_request=request_id if request_id else (previous.last_request if previous else None),
        next_ai_at=next_ai_at if next_ai_at is not None else (previous.next_ai_at if previous else 0.0),
        **({k: getattr(previous, k) for k in ("host_seat", "guest_digest", "invite_digest", "invite_exp", "seats_v",
                                             "seen_white", "seen_black")}
           if previous else seats),
    )


def _seat_of(item: StateItem, token: str | None) -> Player | None:
    """The side a key acts for in an online game, or None if it opens no seat."""
    if not token or item.host_seat is None:
        return None
    key = digest(token)
    host = Player[item.host_seat.upper()]
    if hmac.compare_digest(key, item.token_digest):
        return host
    if item.guest_digest and hmac.compare_digest(key, item.guest_digest):
        return host.opponent
    return None


def _presence(item: StateItem, seat: Player, now: float) -> dict:
    """How long the opponent has been silent (no poll and no commit) and whether this seat may
    claim the game: only while it is the silent opponent's turn."""
    opponent = seat.opponent
    idle = max(0.0, now - max(getattr(item, f"seen_{opponent.name.lower()}"), item.updated))
    active = item.doc["state"]["active"]
    claimable = (item.guest_digest is not None and item.status == "active" and active == opponent.name
                 and idle >= ABANDON_AFTER_S)
    return {"opponent_idle": round(idle), "claimable": claimable, "abandon_after": ABANDON_AFTER_S}


def view(game: Game, item: StateItem, seat: Player | None, now: float | None = None) -> dict:
    """The snapshot one requester sees. In online games it carries their seat; actions are
    offered only to the side to move once both seats are taken. No key or digest is included."""
    data = snapshot(game)
    if not game.online or seat is None:
        return data
    joined = item.guest_digest is not None
    mine = joined and data["result"] is None and game.state.active is seat
    data["human"] = seat.name.lower()  # the side shown at the bottom
    data["online"] = {"seat": seat.name.lower(), "joined": joined, "host": item.host_seat,
                      "invite_expires": None if joined else item.invite_exp,
                      **_presence(item, seat, _now() if now is None else now)}
    if data["result"] is None:
        data["awaiting"] = "human" if mine else "opponent"
    if not mine:
        data["legal_actions"], data["unaffordable_moves"] = [], []
    return data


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
        if mode not in ("versus", "local", "spectate", "online") or human not in ("white", "black"):
            raise ServiceError("malformed", "mode must be versus, local, spectate or online; human must be white or black")
        try:
            ai = normalize_preset(body.get("ai") or "commander")
            black_ai = normalize_preset(body.get("black_ai")) if body.get("black_ai") else None
        except ControllerError as exc:
            raise ServiceError(exc.code, exc.message) from exc
        seats: dict[Player, str | None]
        if mode == "versus":
            seats = {p: None if p is Player[human.upper()] else ai for p in Player}
        elif mode in ("local", "online"):
            seats = {p: None for p in Player}
        else:
            seats = {Player.WHITE: ai, Player.BLACK: black_ai or ai}
        # The seed is always chosen by the server: a client-chosen seed would reveal future weather.
        seed = secrets.randbelow(2**31)
        try:
            board_map = choose_map(body.get("map"), body.get("deposits"))
        except ValueError as exc:
            raise ServiceError("malformed", str(exc)) from exc
        state = initial_state(board_map=board_map)
        game = Game(id=uuid.uuid4().hex, seed=seed, seats=seats, state=state, weather_rng=random.Random(seed),
                    agents={}, start=state, created=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    online=mode == "online")
        token = secrets.token_urlsafe(32)
        if not game.online:
            self.store.create(_item(game, digest(token), now))
            return {**snapshot(game), "token": token}
        # Online: the host's key opens the chosen seat; the invitation (256 random bits, shown
        # once, stored as a digest) lets one guest claim the other seat within a day.
        invite = secrets.token_urlsafe(32)
        item = _item(game, digest(token), now, host_seat=human, guest_digest=None, invite_digest=digest(invite),
                     invite_exp=now + self.settings.invite_ttl_s, seats_v=0)
        self.store.create(item)
        return {**view(game, item, Player[human.upper()], now), "token": token, "invite": invite}

    def _authorize(self, item: StateItem, token: str | None) -> Player | None:
        """The requester's seat in an online game (None otherwise); 401 for a wrong or missing key."""
        if item.host_seat is not None:
            seat = _seat_of(item, token)
            if seat is None:
                raise ServiceError("unauthorized", "this game needs a player's key")
            return seat
        if not token or not hmac.compare_digest(digest(token), item.token_digest):
            raise ServiceError("unauthorized", "this game needs its session key")
        return None

    def _load(self, game_id: str, token: str | None) -> tuple[Game, StateItem, Player | None]:
        if not isinstance(game_id, str) or not 1 <= len(game_id) <= 64:
            raise ServiceError("not_found", "unknown game")
        loaded = self.store.load(game_id)
        if loaded is None:
            raise ServiceError("not_found", "unknown game")
        item, history = loaded
        seat = self._authorize(item, token)
        if item.expiring:
            raise ServiceError("unavailable", "this game expired after a week without moves")
        try:
            return decode_game(item.doc, history), item, seat
        except CodecError as exc:
            raise ServiceError("unavailable", f"this game cannot be resumed: {exc}") from exc

    def _seen(self, item: StateItem, seat: Player | None, now: float) -> None:
        """Record an online seat's poll (rate-limited per seat); never counts as activity."""
        if seat is None or item.status != "active":
            return
        key = f"seen_{seat.name.lower()}"
        if now - getattr(item, key) >= SEEN_WRITE_EVERY_S:
            self.store.touch(item.game_id, seat.name.lower(), now)

    def get(self, game_id: str, token: str | None, now: float | None = None) -> dict:
        now = _now() if now is None else now
        game, item, seat = self._load(game_id, token)
        self._seen(item, seat, now)
        return view(game, item, seat, now)

    def status(self, game_id: str, token: str | None, now: float | None = None) -> dict:
        """A cheap poll for remote play: the state item only, no history, no snapshot. Reading
        never counts as activity, so polling cannot keep an abandoned game alive."""
        if not isinstance(game_id, str) or not 1 <= len(game_id) <= 64:
            raise ServiceError("not_found", "unknown game")
        item = self.store.peek(game_id)
        if item is None:
            raise ServiceError("not_found", "unknown game")
        now = _now() if now is None else now
        seat = self._authorize(item, token)
        if item.expiring:
            raise ServiceError("unavailable", "this game expired after a week without moves")
        self._seen(item, seat, now)
        out = {"revision": item.revision, "over": item.status == "over", "joined": item.guest_digest is not None,
               "seats_v": item.seats_v}
        if seat is not None:
            out.update(_presence(item, seat, now))
        return out

    def join(self, game_id: str, body: dict, viewer: str | None = None, now: float | None = None) -> dict:
        """Redeem an online invitation. The guest proposes its own seat key (kept by its browser
        before the request), so a retry after a lost response succeeds only with that same key."""
        now = _now() if now is None else now
        if viewer and not self.store.hit(f"join#{viewer}", int(now // 3600), self.settings.creates_per_hour, now + 7200):
            raise ServiceError("rate_limited", "too many join attempts from this address; try again later",
                               retry_after=3600 - now % 3600)
        invite, seat_key = body.get("invite"), body.get("seat_key")
        if body.get("preview") is True:
            return self._preview(game_id, invite, now)
        if not _key_shaped(invite) or not _key_shaped(seat_key):
            raise ServiceError("malformed", "invite and seat_key must be URL-safe secrets of 32-128 characters")
        if not isinstance(game_id, str) or not 1 <= len(game_id) <= 64:
            raise ServiceError("not_found", "unknown game")
        item = self.store.peek(game_id)
        if item is None:
            raise ServiceError("not_found", "unknown game")
        if item.host_seat is None:
            raise ServiceError("wrong_mode", "this game is not an online game")
        invite_ok = item.invite_digest is not None and hmac.compare_digest(digest(invite), item.invite_digest)
        if not invite_ok:
            raise ServiceError("invite_invalid", "this invitation link is not valid for this game")
        if digest(seat_key) == item.token_digest:
            raise ServiceError("malformed", "choose a new seat key")
        try:
            self.store.join(game_id, item.invite_digest, digest(seat_key), now)
        except Conflict:
            item = self.store.peek(game_id) or item
            if not (item.guest_digest and hmac.compare_digest(digest(seat_key), item.guest_digest)):
                if item.guest_digest:
                    raise ServiceError("invite_used", "someone has already joined this game") from None
                if item.expiring:
                    raise ServiceError("unavailable", "this game expired after a week without moves") from None
                if item.status != "active":
                    raise ServiceError("game_over", "this game has already ended") from None
                if item.invite_exp <= now:
                    raise ServiceError("invite_expired", "this invitation has expired") from None
                raise ServiceError("stale", "the game changed while joining; try again") from None
            # The same guest retrying after a lost response: the seat is already theirs.
        return self.get(game_id, seat_key)

    def _preview(self, game_id: str, invite, now: float) -> dict:
        """What a guest sees before accepting an invitation: the map and the free seat.
        Needs the valid invitation; redeems nothing and changes nothing."""
        if not _key_shaped(invite) or not isinstance(game_id, str) or not 1 <= len(game_id) <= 64:
            raise ServiceError("malformed", "invite must be a URL-safe secret of 32-128 characters")
        item = self.store.peek(game_id)
        if item is None:
            raise ServiceError("not_found", "unknown game")
        if item.invite_digest is None or not hmac.compare_digest(digest(invite), item.invite_digest):
            raise ServiceError("invite_invalid", "this invitation link is not valid for this game")
        board = decode_state(item.doc["start"], RULESETS[item.doc["ruleset"]])
        host = Player[item.host_seat.upper()]
        return {"map": {**describe(board.board_map), "deposits": deposit_list(board.board_map)},
                "your_seat": host.opponent.name.lower(), "joined": item.guest_digest is not None,
                "over": item.status != "active", "expired": item.invite_exp <= now}

    def record(self, game_id: str, token: str | None, text: bool = False):  # both seats may export
        record = game_record(self._load(game_id, token)[0])  # never contains keys or digests
        return record_text(record) if text else record

    def positions(self, game_id: str, token: str | None) -> list[dict]:
        return positions(self._load(game_id, token)[0])

    # --- commits --------------------------------------------------------------------------
    def _replayed(self, game: Game, item: StateItem, revision: int, request_id: str | None,
                  seat: Player | None = None) -> dict | None:
        """The current snapshot if this request already succeeded (its response was lost)."""
        if request_id and revision < game.revision and item.last_request == request_id:
            return view(game, item, seat)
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
        game, item, seat = self._load(game_id, token)
        replay = self._replayed(game, item, revision, request_id, seat)
        if replay is not None:
            return replay
        if game.online and item.guest_digest is None:
            raise ServiceError("not_joined", "your opponent has not joined yet")
        if isinstance(action, dict) and action.get("type") == "claim_abandonment":
            return self._claim(game, item, seat, revision, request_id, now)
        self._controller(submit_human_action, game, revision, action, seat)
        self._commit(game, item, revision, request_id, now)
        return view(game, item, seat)

    def _claim(self, game: Game, item: StateItem, seat: Player | None, revision: int,
               request_id: str | None, now: float) -> dict:
        """End an online game whose side to move has gone silent: the waiting seat wins."""
        if not game.online or seat is None:
            raise ServiceError("wrong_mode", "only online games can be claimed")
        if game.result is not None:
            raise ServiceError("game_over", "the game is over")
        if revision != game.revision:
            raise ServiceError("stale", f"stale revision {revision}; current is {game.revision}")
        if not _presence(item, seat, now)["claimable"]:
            raise ServiceError("not_your_turn", "your opponent is still in the game; you can claim it only after "
                                                f"{int(ABANDON_AFTER_S // 60)} minutes without contact on their turn")
        game.abandoned = seat.opponent
        game.revision += 1
        self._commit(game, item, revision, request_id, now)
        return view(game, item, seat, now)

    def resign(self, game_id: str, token: str | None, body: dict, now: float | None = None) -> dict:
        now = _now() if now is None else now
        revision, request_id = _revision(body), _request_id(body)
        game, item, seat = self._load(game_id, token)
        replay = self._replayed(game, item, revision, request_id, seat)
        if replay is not None:
            return replay
        self._controller(controller_resign, game, revision, seat)  # online: always the requester's own side
        self._commit(game, item, revision, request_id, now)
        return view(game, item, seat)

    def ai_turn(self, game_id: str, token: str | None, body: dict, mode: str, now: float | None = None) -> dict:
        """One engine turn: ``mode`` is the route's workload ("versus" or "spectate"), checked against the stored game."""
        now = _now() if now is None else now
        revision, request_id = _revision(body), _request_id(body)
        game, item, _ = self._load(game_id, token)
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

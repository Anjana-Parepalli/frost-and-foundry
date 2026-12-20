"""Versioned, explicit persistence codec for game sessions (no pickle).

A session is stored as one JSON document (the current state item) plus one
history entry per committed ply. The document holds everything needed to resume
a game exactly: the start and current positions, seats, revision, ruleset id and
fingerprint, the full private weather-RNG state, engine metadata and the outcome.

Rulesets are referenced by id and verified by fingerprint on load, so a stored
game keeps the rules it started with; a game whose rules no longer exist (or no
longer match) is refused rather than silently resumed under different rules.
"""

from __future__ import annotations

import base64
import hashlib
import json
import random
import struct

from api.controller import ENGINE_VERSION, Game
from core.board import BoardMap, Piece, PieceType, Player, Resource, Terrain, Tile, parse_square, square_name
from core.config import DEFAULT_CONFIG, LEGACY_CONFIG, WINTER_ECONOMY_1, GameConfig, Technology, Weather
from core.state import Factory, GameResult, GameState, ProductionOrder, TerminalReason

CODEC_VERSION = 1
# Every ruleset a stored game may reference. New rules get a new ruleset id.
RULESETS: dict[str, GameConfig] = {c.ruleset: c for c in (DEFAULT_CONFIG, WINTER_ECONOMY_1, LEGACY_CONFIG)}


class CodecError(Exception):
    pass


def rules_fingerprint(config: GameConfig) -> str:
    """The same fingerprint game records carry: sha256 of the public rules document."""
    from api.serialize import config_dict

    probe = GameState(board=(None,) * 64, board_map=BoardMap(tuple(Tile() for _ in range(64))), config=config,
                      inventories=((0, 0, 0), (0, 0, 0)), weather=Weather.CLEAR, active=Player.WHITE,
                      completed_rounds=0)
    text = json.dumps(config_dict(probe), sort_keys=True).encode()
    return "sha256:" + hashlib.sha256(text).hexdigest()[:16]


# --- positions --------------------------------------------------------------------------------


def _piece(p: Piece | None) -> str | None:
    if p is None:
        return None
    return ("w" if p.owner is Player.WHITE else "b") + p.kind.value + ("*" if p.can_double_step else "")


def _unpiece(text: str | None) -> Piece | None:
    if text is None:
        return None
    if len(text) not in (2, 3) or text[0] not in "wb" or (len(text) == 3 and text[2] != "*"):
        raise CodecError(f"bad piece {text!r}")
    return Piece(Player.WHITE if text[0] == "w" else Player.BLACK, PieceType(text[1]), can_double_step=len(text) == 3)


def encode_state(state: GameState) -> dict:
    return {
        "board": [_piece(p) for p in state.board],
        "tiles": [[square_name(sq), t.terrain.name, t.deposit.name if t.deposit else None]
                  for sq, t in enumerate(state.board_map.tiles) if t != Tile()],
        "ruleset": state.config.ruleset,
        "inventories": [list(inv) for inv in state.inventories],
        "weather": state.weather.value,
        "active": state.active.name,
        "completed_rounds": state.completed_rounds,
        "factories": [
            {"square": square_name(f.square), "owner": f.owner.name, "deploy": square_name(f.deploy_sq),
             "order": None if f.order is None else {"kind": f.order.kind.value, "remaining": f.order.remaining}}
            for f in state.factories
        ],
        "result": None if state.result is None else {
            "winner": state.result.winner.name if state.result.winner else None, "reason": state.result.reason.value},
        "technologies": [sorted(t.value for t in techs) for techs in state.technologies],
        "exposure": list(state.exposure),
    }


def decode_state(data: dict, config: GameConfig) -> GameState:
    try:
        if data["ruleset"] != config.ruleset:
            raise CodecError("state ruleset does not match the session ruleset")
        board = tuple(_unpiece(p) for p in data["board"])
        if len(board) != 64:
            raise CodecError("board must have 64 squares")
        tiles = [Tile() for _ in range(64)]
        for name, terrain, deposit in data["tiles"]:
            tiles[parse_square(name)] = Tile(Terrain[terrain], Resource[deposit] if deposit else None)
        result = data["result"]
        inv = [tuple(int(x) for x in row) for row in data["inventories"]]
        techs = [frozenset(Technology(t) for t in row) for row in data["technologies"]]
        exposure = [int(x) for x in data["exposure"]]
        if len(inv) != 2 or len(techs) != 2 or len(exposure) != 2:
            raise CodecError("per-player fields must have two entries")
        return GameState(
            board=board,
            board_map=BoardMap(tuple(tiles)),
            config=config,
            inventories=(inv[0], inv[1]),
            weather=Weather(data["weather"]),
            active=Player[data["active"]],
            completed_rounds=int(data["completed_rounds"]),
            factories=tuple(
                Factory(parse_square(f["square"]), Player[f["owner"]], parse_square(f["deploy"]),
                        None if f["order"] is None else ProductionOrder(PieceType(f["order"]["kind"]),
                                                                        int(f["order"]["remaining"])))
                for f in data["factories"]
            ),
            result=None if result is None else GameResult(
                Player[result["winner"]] if result["winner"] else None, TerminalReason(result["reason"])),
            technologies=(techs[0], techs[1]),
            exposure=(exposure[0], exposure[1]),
        )
    except CodecError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise CodecError(f"malformed stored state: {exc}") from exc


# --- weather RNG --------------------------------------------------------------------------------


def encode_rng(rng: random.Random) -> str:
    """The full Mersenne Twister state (625 words), packed and base64-encoded. Private: never sent to clients."""
    version, internal, gauss = rng.getstate()
    if version != 3 or gauss is not None or len(internal) != 625:
        raise CodecError("unsupported random state")
    return base64.b64encode(struct.pack("<625I", *internal)).decode()


def decode_rng(text: str) -> random.Random:
    internal = struct.unpack("<625I", base64.b64decode(text))
    rng = random.Random()
    rng.setstate((3, internal, None))
    return rng


# --- sessions -----------------------------------------------------------------------------------


def encode_game(game: Game) -> dict:
    """The current-state document of a session (history entries are stored separately)."""
    config = game.state.config
    return {
        "codec": CODEC_VERSION,
        "id": game.id,
        "seed": game.seed,
        "created": game.created,
        "revision": game.revision,
        "seats": {p.name: preset for p, preset in game.seats.items()},
        "ruleset": config.ruleset,
        "fingerprint": rules_fingerprint(config),
        "engine_version": ENGINE_VERSION,
        "start": encode_state(game.start or game.state),
        "state": encode_state(game.state),
        "rng": encode_rng(game.weather_rng),
        "last_ai": game.last_ai,
        "resigned": game.resigned.name if game.resigned else None,
        "plies": len(game.history),
        # Optional (absent for earlier games, which decode as not online).
        **({"online": True} if game.online else {}),
        **({"abandoned": game.abandoned.name} if game.abandoned else {}),
    }


def decode_game(doc: dict, history: list[dict]) -> Game:
    if doc.get("codec") != CODEC_VERSION:
        raise CodecError(f"unsupported session codec {doc.get('codec')!r}")
    config = RULESETS.get(doc["ruleset"])
    if config is None:
        raise CodecError(f"unknown ruleset {doc['ruleset']!r}")
    if rules_fingerprint(config) != doc["fingerprint"]:
        raise CodecError(f"ruleset {doc['ruleset']!r} has changed since this game was stored")
    if len(history) != doc["plies"]:
        raise CodecError(f"history has {len(history)} plies; the session expects {doc['plies']}")
    game = Game(
        id=doc["id"],
        seed=int(doc["seed"]),
        seats={Player[name]: preset for name, preset in doc["seats"].items()},
        state=decode_state(doc["state"], config),
        weather_rng=decode_rng(doc["rng"]),
        agents={},
        start=decode_state(doc["start"], config),
        created=doc["created"],
        revision=int(doc["revision"]),
        history=history,
        last_ai=doc["last_ai"],
        resigned=Player[doc["resigned"]] if doc["resigned"] else None,
        online=bool(doc.get("online", False)),
        abandoned=Player[doc["abandoned"]] if doc.get("abandoned") else None,
    )
    return game

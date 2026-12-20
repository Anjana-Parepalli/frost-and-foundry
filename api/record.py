"""Game records: a structured JSON record and its human-readable FFN text form.

Both are built from the session's recorded plies, which were derived from the
authoritative transitions as they happened; Boreas is never re-run. The weather
seed (which fixes every future weather draw) appears only after the game ends.
"""

from __future__ import annotations

from core.maps import describe

import hashlib
import json

from api.controller import AI_PRESETS, DIFFICULTIES, ENGINE_SETTINGS, Game
from api.notation import NOTATION, letter, ply_text, result_score, termination_text
from api.serialize import config_dict
from core.board import Player, Resource, square_name
from core.state import GameState

RECORD_FORMAT = "frost-and-foundry/game-record"
RECORD_VERSION = 3  # 2: research plies, FFN-2, technologies; 3: winter economy (fuel, exposure, FFN-3)


def placement(state: GameState) -> str:
    """FEN-style piece placement (rank 8 first); White upper case, Black lower case."""
    ranks = []
    for rank in range(7, -1, -1):
        row, empty = "", 0
        for file in range(8):
            piece = state.board[rank * 8 + file]
            if piece is None:
                empty += 1
                continue
            row += (str(empty) if empty else "") + (letter(piece.kind) if piece.owner is Player.WHITE else piece.kind.value)
            empty = 0
        ranks.append(row + (str(empty) if empty else ""))
    return "/".join(ranks)


def _start(state: GameState) -> dict:
    return {
        "position": placement(state),
        "active": state.active.name.lower(),
        "weather": state.weather.value,
        "deposits": [
            {"square": square_name(sq), "resource": tile.deposit.name.lower()}
            for sq, tile in enumerate(state.board_map.tiles) if tile.deposit is not None
        ],
        "inventories": {
            p: {r.name.lower(): inv[r.value] for r in Resource}
            for p, inv in zip(("white", "black"), state.inventories)
        },
        "factories": [],
        "technologies": {p: sorted(t.value for t in techs) for p, techs in zip(("white", "black"), state.technologies)},
        "exposure": dict(zip(("white", "black"), state.exposure)),
    }


def game_record(game: Game) -> dict:
    start = game.start or game.state
    config = config_dict(start)
    rules_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:16]
    players = {
        p.name.lower(): {"type": "human"} if preset is None
        else {"type": "engine", "preset": preset, "label": AI_PRESETS[preset], **ENGINE_SETTINGS[preset]}
        for p, preset in game.seats.items()
    }
    weather = [{"round": 1, "weather": start.weather.value}] + [
        {"round": e["round"], "weather": e["to"]}
        for ply in game.history for e in ply["events"] if e["type"] == "weather"
    ]
    result = game.result
    return {
        "format": RECORD_FORMAT,
        "version": RECORD_VERSION,
        "notation": NOTATION,
        "game_id": game.id,
        "created": game.created,
        "mode": game.mode,
        "players": players,
        "seed": game.seed if result is not None else None,
        "rules": {"fingerprint": f"sha256:{rules_hash}", "config": config},
        "start": _start(start),
        "map": describe(start.board_map),
        "plies": game.history,
        "weather": weather,
        "result": None if result is None else {**result, "score": result_score(result)},
        "final": {
            "completed_rounds": game.state.completed_rounds,
            "weather": game.state.weather.value,
            "position": placement(game.state),
            "technologies": {
                p: sorted(t.value for t in techs) for p, techs in zip(("white", "black"), game.state.technologies)
            },
            "inventories": {
                p: {r.name.lower(): inv[r.value] for r in Resource}
                for p, inv in zip(("white", "black"), game.state.inventories)
            },
            "exposure": dict(zip(("white", "black"), game.state.exposure)),
        },
    }


def _player_name(record: dict, colour: str) -> str:
    p = record["players"][colour]
    return "Human" if p["type"] == "human" else f"Boreas {DIFFICULTIES[p['preset']]['name']}"


def record_text(record: dict) -> str:
    result = record["result"]
    engines = [f"{c}: {p['preset']} ({p['label']}; engine {p['version']}, {p['weather_model']} weather)"
               for c, p in record["players"].items() if p["type"] == "engine"]
    tags = [
        ("Event", "Frost & Foundry"),
        ("Notation", record["notation"]),
        ("Game", record["game_id"]),
        ("Date", record["created"][:10]),
        ("White", _player_name(record, "white")),
        ("Black", _player_name(record, "black")),
        ("Mode", record["mode"]),
        ("Engine", "; ".join(engines) or "none"),
        ("Rules", f'{record["rules"]["config"]["ruleset"]} {record["rules"]["fingerprint"]}'),
        ("Position", record["start"]["position"]),
        ("Map", record["map"]["name"]),
        ("Deposits", " ".join(f"{d['square']}:{d['resource']}" for d in record["start"]["deposits"])),
        ("Weather", record["start"]["weather"]),
        ("RoundLimit", str(record["rules"]["config"]["round_limit"])),
        ("Seed", str(record["seed"]) if record["seed"] is not None else "hidden until the game ends"),
        ("Result", result_score(result)),
        ("Termination", termination_text(result)),
    ]
    lines = [f'[{k} "{v}"]' for k, v in tags]
    lines += [
        "",
        "; FFN-3: SAN moves; F@sq>dep builds a factory; F@sq:X orders piece X there; T:XX researches a technology.",
        "; +/# describe the player to move after weather and turn-start events.",
        "; [..] automatic events: ~Weather change, X@sq deployment, xF@sq factory destroyed,",
        "; K@sq cold/critical/warming/warm/frozen cold exposure. Coal burned by moves is in the JSON record.",
        "",
    ]
    rounds: dict[int, list[dict]] = {}
    for ply in record["plies"]:
        rounds.setdefault(ply["round"], []).append(ply)
    for number, plies in rounds.items():
        prefix = f"{number}." if plies[0]["player"] == "white" else f"{number}..."
        lines.append(" ".join([prefix] + [ply_text(p) for p in plies]))
    end = result_score(result)
    lines.append(end if result is None else f"{end} {{{termination_text(result)}}}")
    return "\n".join(lines) + "\n"

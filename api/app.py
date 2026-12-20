"""HTTP API (FastAPI). Run: .venv/bin/uvicorn api.app:app --port 8000

Endpoints are plain ``def`` functions, so FastAPI runs them in its threadpool and
CPU-bound search does not block the event loop. Games live in process memory
(see DEVELOPMENT.md for deployment implications). If ``frontend/dist`` exists it
is served from the same origin.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.maps import catalogue, choose_map
from api.controller import (
    AI_PRESETS,
    DEFAULT_AI,
    DIFFICULTIES,
    ControllerError,
    GameRegistry,
    play_ai_turn,
    resign,
    submit_human_action,
)
from api.lab import evidence_path, lab_data
from api.record import game_record, record_text
from api.serialize import positions, snapshot

STATUS = {"not_found": 404, "malformed": 422, "illegal": 422, "stale": 409, "not_your_turn": 409,
          "game_over": 409, "busy": 409, "wrong_mode": 409}

app = FastAPI(title="Frost & Foundry")
registry = GameRegistry()


# Current difficulty ids, plus the Boreas ids of earlier releases (normalized by the controller).
Preset = Literal["recruit", "commander", "general", "marshal", "boreas-0.5s", "boreas-1s", "boreas-2s"]


class NewGame(BaseModel):
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    mode: Literal["versus", "local", "spectate"] = "versus"
    human: Literal["white", "black"] = "white"  # versus only
    ai: Preset = DEFAULT_AI  # the opponent (versus) or White's engine (spectate)
    black_ai: Preset | None = None  # Black's engine when spectating; defaults to ``ai``
    map: str | None = Field(default=None, max_length=32)  # a preset id; default The Foundry
    deposits: list[dict] | None = Field(default=None, max_length=32)  # a custom map instead of a preset


class MoveAction(BaseModel):
    type: Literal["move"]
    from_: str = Field(alias="from", min_length=2, max_length=2)
    to: str = Field(min_length=2, max_length=2)
    promotion: Literal["queen", "rook", "bishop", "knight"] | None = None


class BuildAction(BaseModel):
    type: Literal["build"]
    square: str = Field(min_length=2, max_length=2)
    deploy: str = Field(min_length=2, max_length=2)


class ManufactureAction(BaseModel):
    type: Literal["manufacture"]
    factory: str = Field(min_length=2, max_length=2)
    piece: Literal["pawn", "knight", "bishop", "rook", "queen"]


class ResearchAction(BaseModel):
    type: Literal["research"]
    tech: str = Field(min_length=1, max_length=40)


class ActionRequest(BaseModel):
    revision: int
    action: MoveAction | BuildAction | ManufactureAction | ResearchAction = Field(discriminator="type")


class RevisionRequest(BaseModel):
    revision: int


def _run(fn, *args):
    try:
        return fn(*args)
    except ControllerError as exc:
        raise HTTPException(STATUS[exc.code], {"code": exc.code, "message": exc.message}) from exc


@app.get("/api/presets")
def presets() -> dict:
    return {
        "default": DEFAULT_AI,
        "presets": AI_PRESETS,
        "difficulties": [{"id": k, **v} for k, v in DIFFICULTIES.items()],  # weakest first
        "maps": catalogue(),
    }


@app.post("/api/games")
def create_game(body: NewGame) -> dict:
    try:
        board_map = choose_map(body.map, body.deposits)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "malformed", "message": str(exc)}) from exc
    return snapshot(_run(registry.create, body.seed, body.human, body.ai, body.mode, body.black_ai, board_map))


@app.get("/api/games/{game_id}")
def get_game(game_id: str) -> dict:
    return snapshot(_run(registry.get, game_id))


@app.post("/api/games/{game_id}/actions")
def post_action(game_id: str, body: ActionRequest) -> dict:
    game = _run(registry.get, game_id)
    _run(submit_human_action, game, body.revision, body.action.model_dump(by_alias=True))
    return snapshot(game)


@app.post("/api/games/{game_id}/ai-move")
def post_ai_move(game_id: str, body: RevisionRequest) -> dict:
    """The engine's turn in a human-versus-engine game."""
    game = _run(registry.get, game_id)
    _run(play_ai_turn, game, body.revision, "versus")
    return snapshot(game)


@app.post("/api/games/{game_id}/spectate-move")
def post_spectate_move(game_id: str, body: RevisionRequest) -> dict:
    """The next engine turn in an engine-versus-engine game (a separate route, as in the cloud deployment)."""
    game = _run(registry.get, game_id)
    _run(play_ai_turn, game, body.revision, "spectate")
    return snapshot(game)


@app.post("/api/games/{game_id}/resign")
def post_resign(game_id: str, body: RevisionRequest) -> dict:
    game = _run(registry.get, game_id)
    _run(resign, game, body.revision)
    return snapshot(game)


@app.get("/api/lab")
def get_lab() -> dict:
    return lab_data()


@app.get("/api/lab/evidence/{name}")
def get_evidence(name: str):
    path = evidence_path(name)
    if path is None or not path.is_file():
        raise HTTPException(404, {"code": "not_found", "message": "unknown evidence file"})
    return FileResponse(path, media_type="application/json" if name.endswith(".json") else "text/plain")


@app.get("/api/games/{game_id}/record")
def get_record(game_id: str) -> dict:
    return game_record(_run(registry.get, game_id))


@app.get("/api/games/{game_id}/positions")
def get_positions(game_id: str) -> list[dict]:
    return positions(_run(registry.get, game_id))


@app.get("/api/games/{game_id}/record.txt", response_class=PlainTextResponse)
def get_record_text(game_id: str) -> str:
    return record_text(game_record(_run(registry.get, game_id)))


DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if DIST.is_dir():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")

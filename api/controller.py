"""Game controller: sessions, validated turns, controller-owned weather RNG, AI turns.

Framework-free: the HTTP layer (``api.app``) only translates requests. All
actions are validated by the authoritative core before any state change or RNG
use, so rejected requests leave the session (including its weather RNG)
untouched. Weather is sampled here, only at actual round boundaries; agents and
clients never see future outcomes.
"""

from __future__ import annotations

import random
import secrets
import threading
import uuid
from dataclasses import dataclass, field

from core.board import PieceType, Player, Resource, parse_square, square_name
from core.config import Weather
from core.rules import advance_turn, apply_action, initial_state, legal_actions, weather_outcomes
from core.state import Action, BuildFactory, GameResult, GameState, Manufacture, Move
from engine.agents import BoreasAgent, GreedyAgent
from engine.search import SearchConfig

# Fixed server-side presets; clients cannot request arbitrary search settings.
AI_PRESETS = {
    "boreas-1s": "Boreas, 1 s search (default)",
    "boreas-0.5s": "Boreas, 0.5 s search",
    "boreas-2s": "Boreas, 2 s search",
    "greedy": "Greedy one-step baseline",
}
DEFAULT_AI = "boreas-1s"
MAX_GAMES = 200  # in-memory registry bound; oldest games are evicted


class ControllerError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def make_agent(preset: str, seed: int):
    if preset == "greedy":
        return GreedyAgent(seed)
    budgets = {"boreas-1s": 1.0, "boreas-0.5s": 0.5, "boreas-2s": 2.0}
    if preset not in budgets:
        raise ControllerError("malformed", f"unknown AI preset {preset!r}")
    return BoreasAgent(SearchConfig(time_budget_s=budgets[preset]))


# --- action (de)serialization -------------------------------------------------------------

PIECE_NAMES = {k: k.name.lower() for k in PieceType}
PIECE_BY_NAME = {v: k for k, v in PIECE_NAMES.items()}


def action_to_dict(action: Action) -> dict:
    if isinstance(action, Move):
        return {
            "type": "move",
            "from": square_name(action.from_sq),
            "to": square_name(action.to_sq),
            "promotion": PIECE_NAMES[action.promotion] if action.promotion else None,
        }
    if isinstance(action, BuildFactory):
        return {"type": "build", "square": square_name(action.square), "deploy": square_name(action.deploy_sq)}
    return {"type": "manufacture", "factory": square_name(action.factory_sq), "piece": PIECE_NAMES[action.kind]}


def action_from_dict(data: dict) -> Action:
    try:
        kind = data["type"]
        if kind == "move":
            promo = data.get("promotion")
            return Move(parse_square(data["from"]), parse_square(data["to"]), PIECE_BY_NAME[promo] if promo else None)
        if kind == "build":
            return BuildFactory(parse_square(data["square"]), parse_square(data["deploy"]))
        if kind == "manufacture":
            return Manufacture(parse_square(data["factory"]), PIECE_BY_NAME[data["piece"]])
    except (KeyError, TypeError, ValueError) as exc:
        raise ControllerError("malformed", f"malformed action: {exc}") from exc
    raise ControllerError("malformed", f"unknown action type {data.get('type')!r}")


def describe_action(state: GameState, action: Action) -> str:
    if isinstance(action, Move):
        piece = state.board[action.from_sq]
        victim = state.board[action.to_sq]
        text = f"{PIECE_NAMES[piece.kind].capitalize()} {square_name(action.from_sq)}–{square_name(action.to_sq)}"
        if victim is not None:
            text += f", captures {PIECE_NAMES[victim.kind]}"
        if action.promotion:
            text += f", promotes to {PIECE_NAMES[action.promotion]}"
        return text
    if isinstance(action, BuildFactory):
        return f"Builds a factory on {square_name(action.square)} (deploys to {square_name(action.deploy_sq)})"
    spec = state.config.production[action.kind]
    return (
        f"Orders a {PIECE_NAMES[action.kind]} at {square_name(action.factory_sq)} "
        f"({spec.ticks} production turn{'s' if spec.ticks != 1 else ''}, {spec.cost[Resource.IRON.value]} iron)"
    )


# --- sessions ----------------------------------------------------------------------------


@dataclass
class Game:
    id: str
    seed: int
    human: Player
    ai_preset: str
    state: GameState
    weather_rng: random.Random
    agent: object
    revision: int = 0
    history: list[dict] = field(default_factory=list)
    last_ai: dict | None = None
    resigned: Player | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def ai(self) -> Player:
        return self.human.opponent

    @property
    def result(self) -> dict | None:
        if self.resigned is not None:
            return {"winner": self.resigned.opponent.name.lower(), "reason": "resignation"}
        r: GameResult | None = self.state.result
        if r is None:
            return None
        return {"winner": r.winner.name.lower() if r.winner else None, "reason": r.reason.value}


def _events(before: GameState, action: Action, after: GameState, nxt: GameState, weather: Weather | None) -> list[str]:
    """Describe what actually changed during one action and the following automatic phase."""
    events = []
    destroyed = {f.square for f in before.factories} - {f.square for f in after.factories}
    for sq in sorted(destroyed):
        events.append(f"Factory on {square_name(sq)} destroyed")
    if weather is not None:
        if weather is before.weather:
            events.append(f"New round: weather stays {weather.value}")
        else:
            events.append(f"New round: weather turns from {before.weather.value} to {weather.value}")
    if nxt.result is not None and nxt.result.reason.value == "king_frozen":
        events.append(f"{nxt.active.name.capitalize()}'s king froze: not enough coal for heating")
        return events
    player = nxt.active
    delta = [b - a for a, b in zip(after.inventories[player.value], nxt.inventories[player.value])]
    parts = [f"{d:+d} {r.name.lower()}" for r, d in zip(Resource, delta) if d]
    if parts:
        events.append(f"{player.name.capitalize()} turn start (income, heating, production): {', '.join(parts)}")
    for sq in range(64):
        if after.board[sq] is None and nxt.board[sq] is not None:
            events.append(f"{player.name.capitalize()} {PIECE_NAMES[nxt.board[sq].kind]} deployed on {square_name(sq)}")
    for f in nxt.factories:
        prev = after.factory_at(f.square)
        if f.owner is player and f.order and prev and prev.order == f.order and f.order.remaining > 0:
            events.append(f"Production at {square_name(f.square)} paused: not enough coal")
        if f.owner is player and f.order and f.order.remaining == 0 and nxt.board[f.deploy_sq] is not None:
            events.append(f"Completed {PIECE_NAMES[f.order.kind]} at {square_name(f.square)} waits: {square_name(f.deploy_sq)} is blocked")
    return events


class GameRegistry:
    """In-memory, single-process registry. Not shared across processes or Lambda invocations."""

    def __init__(self, max_games: int = MAX_GAMES):
        self.games: dict[str, Game] = {}
        self.max_games = max_games
        self.lock = threading.Lock()

    def create(self, seed: int | None = None, human: str = "white", ai_preset: str = DEFAULT_AI) -> Game:
        if human not in ("white", "black"):
            raise ControllerError("malformed", "human colour must be 'white' or 'black'")
        if ai_preset not in AI_PRESETS:
            raise ControllerError("malformed", f"unknown AI preset {ai_preset!r}")
        seed = secrets.randbelow(2**31) if seed is None else seed
        game = Game(
            id=uuid.uuid4().hex,
            seed=seed,
            human=Player[human.upper()],
            ai_preset=ai_preset,
            state=initial_state(),
            weather_rng=random.Random(seed),
            agent=make_agent(ai_preset, seed),
        )
        game.history.append({"ply": 0, "actor": None, "action": "Game started", "events": []})
        with self.lock:
            while len(self.games) >= self.max_games:
                self.games.pop(next(iter(self.games)))
            self.games[game.id] = game
        return game

    def get(self, game_id: str) -> Game:
        game = self.games.get(game_id)
        if game is None:
            raise ControllerError("not_found", "unknown game")
        return game


def _guard(game: Game, revision: int, actor: Player) -> None:
    if game.result is not None:
        raise ControllerError("game_over", "the game is over")
    if revision != game.revision:
        raise ControllerError("stale", f"stale revision {revision}; current is {game.revision}")
    if game.state.active is not actor:
        raise ControllerError("not_your_turn", f"it is {game.state.active.name.lower()}'s turn")


def _commit(game: Game, action: Action, actor: str) -> None:
    """Apply a validated action, sample weather if a round ends, advance the turn."""
    before = game.state
    after = apply_action(before, action)  # authoritative validation; raises before any change
    outcomes = weather_outcomes(after)
    weather = None
    if outcomes:
        weather = game.weather_rng.choices([w for w, _ in outcomes], [p for _, p in outcomes])[0]
    nxt = advance_turn(after, weather)
    game.history.append({
        "ply": len(game.history),
        "actor": actor,
        "player": before.active.name.lower(),
        "action": describe_action(before, action),
        "events": _events(before, action, after, nxt, weather),
    })
    game.state = nxt
    game.revision += 1


def _locked(game: Game):
    if not game.lock.acquire(blocking=False):
        raise ControllerError("busy", "another request for this game is in progress")
    return game.lock


def submit_human_action(game: Game, revision: int, action_data: dict) -> None:
    action = action_from_dict(action_data)
    lock = _locked(game)
    try:
        _guard(game, revision, game.human)
        if action not in legal_actions(game.state):
            raise ControllerError("illegal", "illegal action")
        _commit(game, action, "human")
    finally:
        lock.release()


def play_ai_turn(game: Game, revision: int) -> None:
    lock = _locked(game)
    try:
        _guard(game, revision, game.ai)
        state = game.state
        action = game.agent.choose(state)
        info = dict(game.agent.last_info)
        game.last_ai = {
            "agent": game.ai_preset,
            "player": state.active.name.lower(),
            "action": action_to_dict(action),
            "description": describe_action(state, action),
            **{k: info.get(k) for k in (
                "value", "completed_depth", "nodes", "evaluations", "chance_outcomes",
                "elapsed_s", "timed_out", "fallback", "root_candidates", "legal_actions", "candidates",
            ) if k in info},
        }
        _commit(game, action, "ai")
    finally:
        lock.release()


def resign(game: Game, revision: int) -> None:
    lock = _locked(game)
    try:
        if game.result is not None:
            raise ControllerError("game_over", "the game is over")
        if revision != game.revision:
            raise ControllerError("stale", f"stale revision {revision}; current is {game.revision}")
        game.resigned = game.human
        game.history.append({"ply": len(game.history), "actor": "human", "player": game.human.name.lower(),
                             "action": "Resigns", "events": []})
        game.revision += 1
    finally:
        lock.release()

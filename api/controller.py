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
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from api.notation import action_token, check_marker, transition_events
from core.board import BoardMap, PieceType, Player, Resource, parse_square, square_name
from core.rules import advance_turn, apply_action, initial_state, legal_actions, weather_outcomes
from core.config import Technology
from core.state import Action, BuildFactory, GameResult, GameState, Manufacture, Move, Research
from core.technology import TECH_INFO
from engine.agents import BoreasAgent
from engine.presets import DIFFICULTY_ENGINE

# Fixed server-side difficulties, weakest first; clients cannot request arbitrary
# search settings. Every difficulty is the improved Boreas engine assuming the
# current weather holds during its lookahead (measured stronger than enumerating
# weather at equal time, EXPERIMENTS.md E9); only the thinking time differs.
# Baselines, the greedy agent and other weather models stay internal to the benchmarks.
DIFFICULTIES = {
    "recruit": {"name": "Recruit", "time_budget_s": 0.5,
                "description": "Thinks for about half a second: the quickest, shallowest search."},
    "commander": {"name": "Commander", "time_budget_s": 1.0,
                  "description": "Thinks for about a second. The standard opponent."},
    "general": {"name": "General", "time_budget_s": 2.0,
                "description": "Thinks for about two seconds, so it looks further ahead."},
    "marshal": {"name": "Marshal", "time_budget_s": 3.0,
                "description": "Thinks for about three seconds: the deepest search."},
}
DEFAULT_AI = "commander"
# Ids accepted from earlier releases, mapped to the difficulty with the same budget.
LEGACY_PRESETS = {"boreas-0.5s": "recruit", "boreas-1s": "commander", "boreas-2s": "general"}
AI_PRESETS = {k: f"{v['name']}, about {v['time_budget_s']:g} s per move" for k, v in DIFFICULTIES.items()}
ENGINE_VERSION = "boreas-m7"  # winter economy evaluation and fuel-aware ordering (engine.presets.DIFFICULTY_ENGINE)
# Engine settings behind each preset, recorded in game records.
ENGINE_SETTINGS = {
    k: {"engine": "boreas", "version": ENGINE_VERSION, "time_budget_s": v["time_budget_s"],
        "weather_model": DIFFICULTY_ENGINE.weather_model}
    for k, v in DIFFICULTIES.items()
}
MODES = ("versus", "local", "spectate")  # human v AI, two humans on one device, AI v AI
MAX_GAMES = 200  # in-memory registry bound; oldest games are evicted
# Searches running at once across all games. Each search holds the interpreter
# for its whole budget, so more concurrent searches only make each one shallower.
MAX_CONCURRENT_SEARCHES = 4
SEARCH_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_SEARCHES)
SEARCH_QUEUE_TIMEOUT_S = 10.0


def normalize_preset(preset: str | None) -> str | None:
    """A current difficulty id for ``preset`` (legacy ids map to their successors)."""
    if preset is None:
        return None
    preset = LEGACY_PRESETS.get(preset, preset)
    if preset not in DIFFICULTIES:
        raise ControllerError("malformed", f"unknown AI preset {preset!r}; choose from {list(DIFFICULTIES)}")
    return preset


class ControllerError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def make_agent(preset: str, seed: int):
    """The engine for a difficulty. Boreas is deterministic, so ``seed`` is unused."""
    preset = normalize_preset(preset)
    return BoreasAgent(replace(DIFFICULTY_ENGINE, time_budget_s=DIFFICULTIES[preset]["time_budget_s"], max_nodes=None))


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
    if isinstance(action, Research):
        return {"type": "research", "tech": action.tech.value}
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
        if kind == "research":
            return Research(Technology(data["tech"]))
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
    if isinstance(action, Research):
        gold = state.config.research_cost[action.tech][Resource.GOLD.value]
        return f"Researches {TECH_INFO[action.tech].name} ({gold} gold)"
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
    # Who plays each side: an AI preset name, or None for a human at this device.
    seats: dict[Player, str | None]
    state: GameState
    weather_rng: random.Random
    agents: dict[Player, object]  # one agent per AI seat
    start: GameState | None = None  # initial position, for game records
    created: str = ""
    revision: int = 0
    history: list[dict] = field(default_factory=list)
    last_ai: dict | None = None
    resigned: Player | None = None
    abandoned: Player | None = None  # online: this side stopped responding and the other claimed the game
    # Two humans on separate devices (cloud only): each seat acts through its own credential.
    online: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def mode(self) -> str:
        if self.online:
            return "online"
        humans = sum(preset is None for preset in self.seats.values())
        return ("spectate", "versus", "local")[humans]

    def is_human(self, player: Player) -> bool:
        return self.seats[player] is None

    @property
    def human(self) -> Player:
        """The side shown at the bottom by default: the human's side against an
        AI, otherwise White."""
        if self.mode == "versus":
            return next(p for p in Player if self.is_human(p))
        return Player.WHITE

    @property
    def ai_preset(self) -> str | None:
        """The preset of the (first) AI seat, or None when two humans play."""
        return next((self.seats[p] for p in Player if not self.is_human(p)), None)

    @property
    def result(self) -> dict | None:
        if self.resigned is not None:
            return {"winner": self.resigned.opponent.name.lower(), "reason": "resignation"}
        if self.abandoned is not None:
            return {"winner": self.abandoned.opponent.name.lower(), "reason": "abandonment"}
        r: GameResult | None = self.state.result
        if r is None:
            return None
        return {"winner": r.winner.name.lower() if r.winner else None, "reason": r.reason.value}


class GameRegistry:
    """In-memory, single-process registry. Not shared across processes or Lambda invocations."""

    def __init__(self, max_games: int = MAX_GAMES):
        self.games: dict[str, Game] = {}
        self.max_games = max_games
        self.lock = threading.Lock()

    def create(
        self,
        seed: int | None = None,
        human: str = "white",
        ai_preset: str = DEFAULT_AI,
        mode: str = "versus",
        black_ai: str | None = None,
        board_map: BoardMap | None = None,
    ) -> Game:
        """``versus``: ``human`` plays ``ai_preset``. ``local``: two humans share the
        device. ``spectate``: ``ai_preset`` (White) plays ``black_ai`` (default: the same)."""
        if mode not in MODES:
            raise ControllerError("malformed", f"mode must be one of {MODES}")
        if human not in ("white", "black"):
            raise ControllerError("malformed", "human colour must be 'white' or 'black'")
        ai_preset, black_ai = normalize_preset(ai_preset), normalize_preset(black_ai)
        if mode == "versus":
            seats = {p: None if p is Player[human.upper()] else ai_preset for p in Player}
        elif mode == "local":
            seats = {p: None for p in Player}
        else:
            seats = {Player.WHITE: ai_preset, Player.BLACK: black_ai or ai_preset}
        seed = secrets.randbelow(2**31) if seed is None else seed
        # Agent seeds: the single opponent keeps the game seed; a second engine gets seed + 1.
        agents = {p: make_agent(preset, seed + (p.value if mode == "spectate" else 0))
                  for p, preset in seats.items() if preset is not None}
        game = Game(
            id=uuid.uuid4().hex,
            seed=seed,
            seats=seats,
            state=initial_state(board_map=board_map),
            weather_rng=random.Random(seed),
            agents=agents,
            created=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        game.start = game.state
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


def _guard(game: Game, revision: int, human: bool) -> None:
    """Reject finished games, stale revisions, and requests for the wrong kind of
    seat: humans act only for human seats, the AI endpoint only for AI seats."""
    if game.result is not None:
        raise ControllerError("game_over", "the game is over")
    if revision != game.revision:
        raise ControllerError("stale", f"stale revision {revision}; current is {game.revision}")
    active = game.state.active
    if game.is_human(active) is not human:
        whose = "a human player's" if game.is_human(active) else "the engine's"
        raise ControllerError("not_your_turn", f"it is {whose} turn ({active.name.lower()})")


def _commit(game: Game, action: Action, actor: str, engine: dict | None = None) -> None:
    """Apply a validated action, sample weather if a round ends, advance the turn,
    and record the ply from the states that actually occurred."""
    before = game.state
    after = apply_action(before, action)  # authoritative validation; raises before any change
    outcomes = weather_outcomes(after)
    weather = None
    if outcomes:
        weather = game.weather_rng.choices([w for w, _ in outcomes], [p for _, p in outcomes])[0]
    nxt = advance_turn(after, weather)
    marker = check_marker(nxt)
    entry = {
        "ply": len(game.history) + 1,
        "round": before.completed_rounds + 1,
        "player": before.active.name.lower(),
        "actor": actor,
        "action": action_to_dict(action),
        "description": describe_action(before, action),
        "notation": action_token(before, action) + marker,
        "check": marker == "+",
        "checkmate": marker == "#",
        "events": transition_events(before, after, nxt, weather, action),
        # The acting player's own resource change caused by the action itself:
        # costs are negative, capture rewards positive.
        "action_delta": {
            r.name.lower(): b - a
            for r, a, b in zip(Resource, before.inventories[before.active.value], after.inventories[before.active.value])
        },
    }
    if engine is not None:
        entry["engine"] = engine
    game.state = nxt
    game.history.append(entry)
    game.revision += 1


def _locked(game: Game):
    if not game.lock.acquire(blocking=False):
        raise ControllerError("busy", "another request for this game is in progress")
    return game.lock


def submit_human_action(game: Game, revision: int, action_data: dict, player: Player | None = None) -> None:
    """``player``: the authenticated side (online games); it must be the side to move."""
    action = action_from_dict(action_data)
    lock = _locked(game)
    try:
        _guard(game, revision, human=True)
        if player is not None and game.state.active is not player:
            raise ControllerError("not_your_turn", "it is your opponent's turn")
        if action not in legal_actions(game.state):
            raise ControllerError("illegal", "illegal action")
        _commit(game, action, "human")
    finally:
        lock.release()


ENGINE_STAT_KEYS = ("completed_depth", "nodes", "chance_outcomes", "value", "elapsed_s", "timed_out", "fallback")


def choose_ai_action(state: GameState, preset: str) -> tuple[Action, dict]:
    """The search interface: an immutable state and a server-owned difficulty in,
    the chosen action and its search statistics out. Independent of HTTP and storage."""
    agent = make_agent(preset, 0)
    action = agent.choose(state)
    return action, dict(agent.last_info)


def apply_ai_action(game: Game, action: Action, info: dict) -> None:
    """Validate a searched action against the authoritative rules and commit it."""
    state = game.state
    if action not in legal_actions(state):
        raise ControllerError("illegal", "the engine returned an illegal action")
    preset = game.seats[state.active]
    game.last_ai = {
        "agent": preset,
        "player": state.active.name.lower(),
        "action": action_to_dict(action),
        "description": describe_action(state, action),
        **{k: info.get(k) for k in (
            "value", "completed_depth", "nodes", "evaluations", "chance_outcomes",
            "elapsed_s", "timed_out", "fallback", "root_candidates", "legal_actions", "candidates",
        ) if k in info},
    }
    _commit(game, action, "ai", engine={"preset": preset, **{k: info.get(k) for k in ENGINE_STAT_KEYS if k in info}})


def play_ai_turn(game: Game, revision: int, mode: str | None = None) -> None:
    """One AI turn in this process. ``mode`` restricts the endpoint to one game mode."""
    lock = _locked(game)
    try:
        if mode is not None and game.mode != mode:
            raise ControllerError("wrong_mode", f"this endpoint serves {mode} games; this game is {game.mode}")
        _guard(game, revision, human=False)
        if not SEARCH_SLOTS.acquire(timeout=SEARCH_QUEUE_TIMEOUT_S):
            raise ControllerError("busy", "the server is running other searches; try again shortly")
        try:
            action, info = choose_ai_action(game.state, game.seats[game.state.active])
        finally:
            SEARCH_SLOTS.release()
        apply_ai_action(game, action, info)
    finally:
        lock.release()


def resign(game: Game, revision: int, player: Player | None = None) -> None:
    """``player``: the authenticated side resigning (online games), whoever is to move."""
    lock = _locked(game)
    try:
        if game.result is not None:
            raise ControllerError("game_over", "the game is over")
        if revision != game.revision:
            raise ControllerError("stale", f"stale revision {revision}; current is {game.revision}")
        if game.mode == "spectate":
            raise ControllerError("not_your_turn", "only a human player can resign")
        # Against an AI the human resigns; between two humans, the side to move does.
        if player is not None:
            game.resigned = player
        else:
            game.resigned = game.human if game.mode == "versus" else game.state.active
        game.revision += 1
    finally:
        lock.release()

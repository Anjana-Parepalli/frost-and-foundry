"""Frost & Foundry Notation (FFN-3), derived from authoritative transitions.

Every token here is computed from states the core produced during a real
transition: the state before the action (for SAN disambiguation), the state
after it, the realized weather, and the next decision state. Nothing is
re-simulated, so the record says what happened rather than what a second
rules implementation thinks should have happened.

Voluntary actions (one per ply):
    e4, Nbd2, exd5, Qxf7, e8=Q    military moves, SAN-style (no castling, no en passant)
    F@e3>d4                       build a factory on e3 that deploys to d4
    F@e3:N                        order a knight at the factory on e3

Check markers ``+`` and ``#`` follow the action. They are evaluated once, at the
next decision point: after the action, any weather change and the opponent's
turn-start phase. They therefore describe whether the player who must decide
next is in check (``+``) or checkmated (``#``), which may come from weather or a
deployment rather than from the move itself.

Automatic events follow in square brackets, in the order they happened:
    [xF@e3]           a factory destroyed by the action
    [~Snowfall]       the weather changed at the round boundary (unchanged weather is omitted)
    [N@d4]            a manufactured knight deployed on d4 at its owner's turn start
    [F@e3 paused]     production paused for lack of coal (or held: coal kept for the king)
    [F@e3 blocked]    a finished piece is waiting because its deployment square is occupied
    [K@e8 cold]       the king went unheated: cold exposure rose to 1 (``critical`` at 2)
    [K@e8 warming]    heating was paid and exposure fell (``warm`` once back at 0)
    [K@e8 frozen]     cold exposure reached the threshold; its owner loses

FFN-3 adds the cold exposure tokens. Coal burned by a move is recorded as a
structured ``fuel`` event without a token, so action notation is unchanged.
"""

from __future__ import annotations

from core.board import PieceType, Player, Resource, square_name
from core.config import Technology, Weather
from core.economy import movement_cost
from core.rules import find_king, is_in_check, legal_actions
from core.technology import king_upkeep
from core.state import Action, BuildFactory, GameState, Move, Research, TerminalReason
from core.technology import TECH_INFO

NOTATION = "FFN-3"  # FFN-2 (research token T:XX) plus cold exposure tokens

COLD_NAMES = ("warm", "cold", "critical")


def cold_name(level: int, threshold: int) -> str:
    """Warm, cold or critical below the threshold (critical = one step from freezing)."""
    if level >= threshold:
        return "frozen"
    if level == 0:
        return "warm"
    return "critical" if level == threshold - 1 else "cold"


# Stable research tokens. Tier I keeps the original initials (FFN-2); tier II adds "2".
TECH_CODES = {
    Technology.MECHANIZED_ROOKS: "MR", Technology.MOBILE_CAVALRY: "MC", Technology.EFFICIENT_FURNACES: "EF",
    Technology.WINTER_LOGISTICS: "WL", Technology.ROYAL_INSULATION: "RI", Technology.FUEL_EFFICIENCY: "FE",
    Technology.MECHANIZED_ROOKS_2: "MR2", Technology.MOBILE_CAVALRY_2: "MC2", Technology.EFFICIENT_FURNACES_2: "EF2",
    Technology.WINTER_LOGISTICS_2: "WL2", Technology.ROYAL_INSULATION_2: "RI2", Technology.FUEL_EFFICIENCY_2: "FE2",
}


def tech_code(tech: Technology) -> str:
    """The research token, e.g. ``MR`` for Mechanized Rooks, ``MR2`` for its tier II."""
    return TECH_CODES[tech]


def letter(kind: PieceType) -> str:
    return kind.value.upper()


def _name(kind: PieceType) -> str:
    return kind.name.lower()


def _colour(player: Player) -> str:
    return player.name.lower()


def move_token(before: GameState, move: Move) -> str:
    """SAN-style token for a legal move in ``before`` (without check marker)."""
    piece = before.board[move.from_sq]
    capture = before.board[move.to_sq] is not None
    origin, target = square_name(move.from_sq), square_name(move.to_sq)
    if piece.kind is PieceType.PAWN:
        token = f"{origin[0]}x{target}" if capture else target
    else:
        rivals = {
            square_name(a.from_sq)
            for a in legal_actions(before)
            if isinstance(a, Move) and a.to_sq == move.to_sq and a.from_sq != move.from_sq
            and before.board[a.from_sq].kind is piece.kind
        }
        if not rivals:
            prefix = ""
        elif all(r[0] != origin[0] for r in rivals):
            prefix = origin[0]
        elif all(r[1] != origin[1] for r in rivals):
            prefix = origin[1]
        else:
            prefix = origin
        token = f"{letter(piece.kind)}{prefix}{'x' if capture else ''}{target}"
    if move.promotion is not None:
        token += f"={letter(move.promotion)}"
    return token


def action_token(before: GameState, action: Action) -> str:
    if isinstance(action, Move):
        return move_token(before, action)
    if isinstance(action, BuildFactory):
        return f"F@{square_name(action.square)}>{square_name(action.deploy_sq)}"
    if isinstance(action, Research):
        return f"T:{tech_code(action.tech)}"
    return f"F@{square_name(action.factory_sq)}:{letter(action.kind)}"


def check_marker(decision: GameState) -> str:
    """``#``, ``+`` or ``""`` for the player who must decide in ``decision``."""
    result = decision.result
    if result is not None and result.reason is TerminalReason.CHECKMATE:
        return "#"
    if result is not None and result.reason is TerminalReason.KING_FROZEN:
        return ""
    return "+" if is_in_check(decision, decision.active) else ""


def _event(kind: str, phase: str, token: str | None, text: str, **fields) -> dict:
    return {"type": kind, "phase": phase, "token": token, "text": text, **fields}


def transition_events(
    before: GameState, after: GameState, decision: GameState, weather: Weather | None, action: Action | None = None
) -> list[dict]:
    """Structured events of one ply, in the order they happened.

    ``phase`` is ``action`` (immediate consequences of the action), ``round``
    (weather at a round boundary) or ``turn_start`` (the next player's automatic
    phase: income, heating, production, deployment).
    """
    events = []
    mover = before.active
    if isinstance(action, Move):
        fuel = movement_cost(before, action)[Resource.COAL.value]
        if fuel:
            piece = before.board[action.from_sq]
            events.append(_event("fuel", "action", None, f"{_colour(mover).capitalize()} {_name(piece.kind)} burns {fuel} coal to move",
                                 player=_colour(mover), piece=_name(piece.kind), coal=fuel))
    for f in before.factories:
        if after.factory_at(f.square) is None:
            sq = square_name(f.square)
            events.append(_event("factory_destroyed", "action", f"xF@{sq}", f"{_colour(f.owner).capitalize()} factory on {sq} destroyed",
                                 square=sq, owner=_colour(f.owner)))
    for sq in range(64):
        victim = before.board[sq]
        if victim is not None and victim.owner is not mover and after.board[sq] is not None and after.board[sq].owner is mover:
            reward = before.config.capture_reward[victim.kind][Resource.GOLD.value]
            events.append(_event("capture", "action", None, f"Captures {_name(victim.kind)} on {square_name(sq)} (+{reward} gold)",
                                 square=square_name(sq), piece=_name(victim.kind), owner=_colour(victim.owner), gold=reward))

    if weather is not None:
        changed = weather is not before.weather
        text = (f"Round {decision.completed_rounds + 1}: weather turns from {before.weather.value} to {weather.value}"
                if changed else f"Round {decision.completed_rounds + 1}: weather stays {weather.value}")
        events.append(_event("weather", "round", f"~{weather.value.capitalize()}" if changed else None, text,
                             round=decision.completed_rounds + 1, **{"from": before.weather.value, "to": weather.value}))

    player = decision.active
    who = _colour(player).capitalize()
    delta = {r.name.lower(): b - a for r, a, b in zip(Resource, after.inventories[player.value], decision.inventories[player.value])}
    if any(delta.values()):
        parts = ", ".join(f"{d:+d} {r}" for r, d in delta.items() if d)
        events.append(_event("resources", "turn_start", None, f"{who} turn start (income, heating, production): {parts}",
                             player=_colour(player), delta=delta))
    threshold = decision.config.exposure_threshold
    old, new = after.exposure[player.value], decision.exposure[player.value]
    king = square_name(find_king(decision, player))
    frozen = decision.result is not None and decision.result.reason is TerminalReason.KING_FROZEN
    if new != old and not frozen:
        upkeep = king_upkeep(decision, player)
        name = cold_name(new, threshold)
        if new > old:
            text = (f"{who}'s king on {king} went unheated ({upkeep} coal needed): {name}, "
                    f"exposure {new} of {threshold}")
            token = f"K@{king} {name}"
        else:
            text = f"{who}'s king on {king} was heated ({upkeep} coal): exposure {old} to {new}, {name}"
            token = f"K@{king} {'warm' if new == 0 else 'warming'}"
        events.append(_event("exposure", "turn_start", token, text, player=_colour(player), square=king,
                             **{"from": old, "to": new, "threshold": threshold, "level": name, "heating": upkeep}))
    if frozen:
        events.append(_event("king_frozen", "turn_start", f"K@{king} frozen",
                             f"{who}'s king on {king} froze: not enough coal for heating"
                             + (f" (cold exposure reached {threshold})" if threshold > 1 else ""),
                             player=_colour(player), square=king))
        return events
    held = new > old  # unpaid heating: unfinished orders keep their coal for the king
    for f in after.factories:
        if f.owner is not player or f.order is None:
            continue
        now = decision.factory_at(f.square)
        sq, deploy, kind = square_name(f.square), square_name(f.deploy_sq), f.order.kind
        if now.order is None:
            events.append(_event("deployed", "turn_start", f"{letter(kind)}@{deploy}", f"{who} {_name(kind)} deployed on {deploy}",
                                 player=_colour(player), piece=_name(kind), square=deploy, factory=sq))
        elif now.order.remaining > 0 and now.order.remaining == f.order.remaining:
            reason = "coal kept for the unheated king" if held else "not enough coal"
            events.append(_event("production_paused", "turn_start", f"F@{sq} paused",
                                 f"Production at {sq} paused: {reason}", player=_colour(player), factory=sq,
                                 piece=_name(kind), held_for_king=held))
        elif now.order.remaining == 0:
            events.append(_event("deployment_blocked", "turn_start", f"F@{sq} blocked",
                                 f"Finished {_name(kind)} at {sq} waits: {deploy} is occupied",
                                 player=_colour(player), factory=sq, square=deploy, piece=_name(kind)))
    return events


def ply_text(entry: dict) -> str:
    """One ply in FFN: the action token with its check marker, then event tokens."""
    tokens = [entry["notation"]] + [f"[{e['token']}]" for e in entry["events"] if e["token"]]
    return " ".join(tokens)


def result_score(result: dict | None) -> str:
    if result is None:
        return "*"
    if result["winner"] is None:
        return "1/2-1/2"
    return "1-0" if result["winner"] == "white" else "0-1"


def termination_text(result: dict | None) -> str:
    if result is None:
        return "in progress"
    winner = result["winner"]
    loser = None if winner is None else ("black" if winner == "white" else "white").capitalize()
    return {
        "checkmate": f"{loser} is checkmated",
        "stalemate": "stalemate: no legal action",
        "round_limit": "round limit reached",
        "king_frozen": f"{loser}'s king froze",
        "resignation": f"{loser} resigned",
        "abandonment": f"{loser} left the game",
    }.get(result["reason"], result["reason"])

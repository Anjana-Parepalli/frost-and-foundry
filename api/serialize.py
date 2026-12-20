"""Observation boundary: converts a session into a JSON-ready snapshot.

All gameplay information is public for now (no fog of war). The weather RNG and
any future outcomes are never included; the forecast is the public transition
distribution for the next round boundary.
"""

from __future__ import annotations

from core.board import Player, Resource, square_name
from core.economy import movement_cost, turn_income
from core.movement import attack_map
from core.config import Weather
from core.movement import slide_range
from core.rules import advance_turn, apply_action, is_in_check, legal_actions, unaffordable_moves
from core.state import Move
from core.maps import describe
from core.technology import TECH_INFO, king_upkeep, production_upkeep
from api.controller import AI_PRESETS, PIECE_NAMES, Game, action_from_dict, action_to_dict
from api.notation import cold_name

COAL = Resource.COAL.value
from engine.evaluation import PIECE_VALUES


def _resources(values) -> dict:
    return {r.name.lower(): values[r.value] for r in Resource}


def config_dict(state) -> dict:
    c = state.config
    return {
        "ruleset": c.ruleset,
        "round_limit": c.round_limit,
        "initial_stock": _resources(c.initial_stock),
        "passive_income": _resources(c.passive_income),
        "deposit_yield": {r.name.lower(): v for r, v in c.deposit_yield.items()},
        "capture_reward_gold": {PIECE_NAMES[k]: v[Resource.GOLD.value] for k, v in c.capture_reward.items()},
        "factory_cost": _resources(c.factory_cost),
        "max_factories_per_player": c.max_factories_per_player,
        "production": {
            PIECE_NAMES[k]: {"cost": _resources(s.cost), "ticks": s.ticks} for k, s in c.production.items()
        },
        "king_upkeep": {w.value: v for w, v in c.king_upkeep.items()},
        "exposure_threshold": c.exposure_threshold,
        "movement_cost": {PIECE_NAMES[k]: {w.value: v for w, v in row.items()} for k, row in c.movement_cost.items()},
        "factory_upkeep": {w.value: v for w, v in c.factory_upkeep.items()},
        "max_slide_range": {w.value: v for w, v in c.max_slide_range.items()},
        "research": [
            {
                "id": tech.value,
                "name": TECH_INFO[tech].name,
                "category": TECH_INFO[tech].category,
                "effect": TECH_INFO[tech].effect,
                "cost": _resources(cost),
                # Only tiered rulesets carry prerequisites; earlier rulesets' documents are unchanged.
                **({"requires": c.research_prerequisites[tech].value} if tech in c.research_prerequisites else {}),
            }
            for tech, cost in c.research_cost.items()
        ],
        "weather_transitions": {
            w.value: {n.value: p for n, p in row.items()} for w, row in c.weather_transitions.items()
        },
    }


def _action_dict(state, action) -> dict:
    """A legal action for the client; moves carry their authoritative coal cost."""
    data = action_to_dict(action)
    if isinstance(action, Move):
        data["coal"] = movement_cost(state, action)[COAL]
    return data


def heating_outlook(state, player: Player) -> dict:
    """The player's next king heating, before any further spending this turn.

    The next turn start follows a weather change at the round boundary, except for
    Black while White is to act (Black's turn start comes in the same round).
    """
    available = state.inventories[player.value][COAL] + turn_income(state, player)[COAL]
    if state.active is Player.WHITE and player is Player.BLACK:
        outcomes = [(state.weather, 1.0)]
    else:
        outcomes = [(w, p) for w, p in state.config.weather_transitions[state.weather].items() if p > 0]
    level = state.exposure[player.value]
    threshold = state.config.exposure_threshold
    costs = [{"weather": w.value, "probability": p, "heating": king_upkeep(state, player, w)} for w, p in outcomes]
    return {
        "available": available,
        "costs": costs,
        "p_unpaid": sum(c["probability"] for c in costs if c["heating"] > available),
        "freezes_if_unpaid": level + 1 >= threshold,
        "unheated_turns_to_freeze": threshold - level,
    }


def snapshot(game: Game) -> dict:
    state = game.state
    white, black = attack_map(state, Player.WHITE), attack_map(state, Player.BLACK)
    result = game.result
    human_to_move = result is None and game.is_human(state.active)
    deposits = []
    for sq, tile in enumerate(state.board_map.tiles):
        if tile.deposit is not None:
            controller = "white" if white[sq] > black[sq] else "black" if black[sq] > white[sq] else None
            deposits.append({"square": square_name(sq), "resource": tile.deposit.name.lower(), "controller": controller})
    captured = {"white": [], "black": []}
    for entry in game.history:
        captured[entry["player"]].extend(e["piece"] for e in entry["events"] if e["type"] == "capture")
    players = {}
    for p in Player:
        colour = p.name.lower()
        players[colour] = {
            "inventory": _resources(state.inventories[p.value]),
            "income_per_turn": _resources(turn_income(state, p)),
            "factories": sum(f.owner is p for f in state.factories),
            "in_check": is_in_check(state, p),
            # Enemy pieces this player has captured, in order.
            "captured": captured[colour],
            # Engine piece values of the pieces on the board (pawn = 1, king = 0).
            "material": int(sum(PIECE_VALUES[piece.kind] for _, piece in state.pieces(p))),
            "technologies": sorted(t.value for t in state.technologies[p.value]),
            # Technology-adjusted costs: coal per turn start for king heating, coal per
            # production turn of each factory, and the current sliding range.
            "heating": {w.value: king_upkeep(state, p, w) for w in Weather},
            "production_upkeep": {w.value: production_upkeep(state, p, w) for w in Weather},
            "slide_range": slide_range(state, p),
            "exposure": {
                "level": state.exposure[p.value],
                "threshold": state.config.exposure_threshold,
                "name": cold_name(state.exposure[p.value], state.config.exposure_threshold),
            },
            "heating_now": king_upkeep(state, p),
            "heating_outlook": heating_outlook(state, p),
        }
    # Forecast for the next round boundary (applied after Black's action).
    forecast = [
        {"weather": w.value, "probability": prob}
        for w, prob in state.config.weather_transitions[state.weather].items() if prob > 0
    ]
    return {
        "id": game.id,
        # The seed determines every future weather draw, so it is revealed only
        # once the game is over.
        "seed": game.seed if result is not None else None,
        "revision": game.revision,
        "mode": game.mode,
        "seats": {
            p.name.lower(): {"type": "human"} if preset is None
            else {"type": "ai", "preset": preset, "label": AI_PRESETS[preset]}
            for p, preset in game.seats.items()
        },
        # The side shown at the bottom by default (the human's side against an AI).
        "human": game.human.name.lower(),
        "ai": None if game.ai_preset is None else {"preset": game.ai_preset, "label": AI_PRESETS[game.ai_preset]},
        "active": state.active.name.lower(),
        "completed_rounds": state.completed_rounds,
        "weather": state.weather.value,
        "max_slide_range": state.config.max_slide_range[state.weather],
        # Coal per move by piece in the current weather (the authoritative table).
        "movement_cost": {PIECE_NAMES[k]: row[state.weather] for k, row in state.config.movement_cost.items()},
        "forecast": forecast,
        "forecast_after_this_turn": state.active is Player.BLACK,
        "pieces": [
            {"square": square_name(sq), "owner": p.owner.name.lower(), "kind": PIECE_NAMES[p.kind]}
            for sq, p in enumerate(state.board) if p is not None
        ],
        "factories": [
            {
                "square": square_name(f.square),
                "owner": f.owner.name.lower(),
                "deploy": square_name(f.deploy_sq),
                "order": None if f.order is None else {
                    "piece": PIECE_NAMES[f.order.kind],
                    "remaining": f.order.remaining,
                    "total": state.config.production[f.order.kind].ticks,
                },
            }
            for f in state.factories
        ],
        "deposits": deposits,
        "map": describe(state.board_map),
        "influence": {"white": list(white), "black": list(black)},
        "players": players,
        "result": result,
        "legal_actions": [_action_dict(state, a) for a in legal_actions(state)] if human_to_move else [],
        # Moves that only lack coal: shown as unavailable, never playable.
        "unaffordable_moves": [_action_dict(state, m) for m in unaffordable_moves(state)] if human_to_move else [],
        "awaiting": None if result else ("human" if human_to_move else "ai"),
        "last_ai": game.last_ai,
        "history": game.history,  # bounded by the round limit
        "config": config_dict(state),
    }




def _board_view(state, ply: int, entry: dict | None) -> dict:
    """What the board looked like after a ply: enough to redraw it, nothing playable."""
    action = entry["action"] if entry else None
    return {
        "ply": ply,
        "completed_rounds": state.completed_rounds,
        "weather": state.weather.value,
        "last_move": {"from": action["from"], "to": action["to"]} if action and action["type"] == "move" else None,
        "notation": entry.get("notation") if entry else None,
        "pieces": [
            {"square": square_name(sq), "owner": p.owner.name.lower(), "kind": PIECE_NAMES[p.kind]}
            for sq, p in enumerate(state.board) if p is not None
        ],
        "factories": [
            {
                "square": square_name(f.square),
                "owner": f.owner.name.lower(),
                "deploy": square_name(f.deploy_sq),
                "order": None if f.order is None else {
                    "piece": PIECE_NAMES[f.order.kind],
                    "remaining": f.order.remaining,
                    "total": state.config.production[f.order.kind].ticks,
                },
            }
            for f in state.factories
        ],
        "exposure": {
            p.name.lower(): cold_name(state.exposure[p.value], state.config.exposure_threshold) for p in Player
        },
    }


def positions(game: Game) -> list[dict]:
    """Every position of the game so far, rebuilt by replaying the recorded actions and drawn weather.

    For reviewing earlier moves; the live game is untouched. Index 0 is the start, index k follows ply k.
    """
    history = list(game.history)
    state = game.start
    views = [_board_view(state, 0, None)]
    for ply, entry in enumerate(history, start=1):
        after = apply_action(state, action_from_dict(entry["action"]))
        # A weather event is recorded for every draw, unchanged weather included.
        weather = next((e["to"] for e in entry["events"] if e["type"] == "weather"), None)
        state = advance_turn(after, Weather(weather) if weather is not None else None)
        views.append(_board_view(state, ply, entry))
    return views

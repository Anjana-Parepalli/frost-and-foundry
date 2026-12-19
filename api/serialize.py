"""Observation boundary: converts a session into a JSON-ready snapshot.

All gameplay information is public for now (no fog of war). The weather RNG and
any future outcomes are never included; the forecast is the public transition
distribution for the next round boundary.
"""

from __future__ import annotations

from core.board import Player, Resource, square_name
from core.economy import turn_income
from core.movement import attack_map
from core.rules import is_in_check, legal_actions
from api.controller import AI_PRESETS, PIECE_NAMES, Game, action_to_dict


def _resources(values) -> dict:
    return {r.name.lower(): values[r.value] for r in Resource}


def config_dict(state) -> dict:
    c = state.config
    return {
        "round_limit": c.round_limit,
        "passive_income": _resources(c.passive_income),
        "deposit_yield": {r.name.lower(): v for r, v in c.deposit_yield.items()},
        "capture_reward_gold": {PIECE_NAMES[k]: v[Resource.GOLD.value] for k, v in c.capture_reward.items()},
        "factory_cost": _resources(c.factory_cost),
        "max_factories_per_player": c.max_factories_per_player,
        "production": {
            PIECE_NAMES[k]: {"cost": _resources(s.cost), "ticks": s.ticks} for k, s in c.production.items()
        },
        "king_upkeep": {w.value: v for w, v in c.king_upkeep.items()},
        "factory_upkeep": {w.value: v for w, v in c.factory_upkeep.items()},
        "max_slide_range": {w.value: v for w, v in c.max_slide_range.items()},
        "weather_transitions": {
            w.value: {n.value: p for n, p in row.items()} for w, row in c.weather_transitions.items()
        },
    }


def snapshot(game: Game) -> dict:
    state = game.state
    white, black = attack_map(state, Player.WHITE), attack_map(state, Player.BLACK)
    result = game.result
    human_to_move = result is None and state.active is game.human
    deposits = []
    for sq, tile in enumerate(state.board_map.tiles):
        if tile.deposit is not None:
            controller = "white" if white[sq] > black[sq] else "black" if black[sq] > white[sq] else None
            deposits.append({"square": square_name(sq), "resource": tile.deposit.name.lower(), "controller": controller})
    players = {}
    for p in Player:
        players[p.name.lower()] = {
            "inventory": _resources(state.inventories[p.value]),
            "income_per_turn": _resources(turn_income(state, p)),
            "factories": sum(f.owner is p for f in state.factories),
            "in_check": is_in_check(state, p),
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
        "human": game.human.name.lower(),
        "ai": {"preset": game.ai_preset, "label": AI_PRESETS[game.ai_preset]},
        "active": state.active.name.lower(),
        "completed_rounds": state.completed_rounds,
        "weather": state.weather.value,
        "max_slide_range": state.config.max_slide_range[state.weather],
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
        "influence": {"white": list(white), "black": list(black)},
        "players": players,
        "result": result,
        "legal_actions": [action_to_dict(a) for a in legal_actions(state)] if human_to_move else [],
        "awaiting": None if result else ("human" if human_to_move else "ai"),
        "last_ai": game.last_ai,
        "history": game.history,  # bounded by the round limit
        "config": config_dict(state),
    }



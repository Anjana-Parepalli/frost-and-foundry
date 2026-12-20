"""FFN-1 notation: tokens and events derived from real core transitions."""

from api.notation import action_token, check_marker, ply_text, result_score, termination_text, transition_events
from core.board import PieceType, Player, parse_square as sq
from core.config import LEGACY_CONFIG, Technology, Weather
from core.rules import advance_turn, apply_action, initial_state
from core.state import BuildFactory, Factory, Manufacture, Move, ProductionOrder, Research
from tests.helpers import make_state

W, B = Player.WHITE, Player.BLACK
N, P = PieceType.KNIGHT, PieceType.PAWN


def ply(state, action, weather=None):
    """Run one authoritative transition and return (notation, events, next state)."""
    after = apply_action(state, action)
    nxt = advance_turn(after, weather)
    return action_token(state, action) + check_marker(nxt), transition_events(state, after, nxt, weather, action), nxt


def mv(uci: str) -> Move:
    return Move.from_uci(uci)


def tokens(events) -> list[str]:
    return [e["token"] for e in events if e["token"]]


def test_pawn_moves_captures_and_promotions():
    assert ply(initial_state(), mv("e2e4"))[0] == "e4"
    notation, events, _ = ply(make_state({"e4": "P", "d5": "p", "a1": "K", "h8": "k"}), mv("e4d5"))
    assert notation == "exd5"
    assert [e["type"] for e in events if e["phase"] == "action"] == ["capture"]
    assert events[0]["piece"] == "pawn" and events[0]["square"] == "d5"
    assert ply(make_state({"a7": "P", "e1": "K", "h8": "k"}), mv("a7a8q"))[0] == "a8=Q+"
    assert ply(make_state({"b7": "P", "a8": "r", "e1": "K", "h3": "k"}), mv("b7a8n"))[0] == "bxa8=N"


def test_san_disambiguation_by_file_rank_and_square():
    knights = make_state({"b1": "N", "f3": "N", "h1": "K", "h8": "k"})
    assert ply(knights, mv("b1d2"))[0] == "Nbd2"
    rooks = make_state({"a1": "R", "a5": "R", "h1": "K", "h8": "k"})
    assert ply(rooks, mv("a1a3"))[0] == "R1a3"
    queens = make_state({"a1": "Q", "a3": "Q", "c1": "Q", "h1": "K", "h7": "k"})
    assert ply(queens, mv("a1b2"))[0] == "Qa1b2"
    lone = make_state({"b1": "N", "h1": "K", "h8": "k"})
    assert ply(lone, mv("b1c3"))[0] == "Nc3"


def test_industrial_action_tokens():
    state = make_state({"d2": "P", "a1": "K", "h8": "k"})
    assert ply(state, BuildFactory(sq("e3"), sq("d4")))[0] == "F@e3>d4"
    with_factory = make_state({"a1": "K", "h8": "k"}, factories=(Factory(sq("e3"), W, sq("d4")),))
    assert ply(with_factory, Manufacture(sq("e3"), N))[0] == "F@e3:N"


def test_checkmate_marker_is_evaluated_at_the_next_decision_point():
    pieces = {"h1": "K", "g2": "P", "h2": "P", "a7": "r", "h8": "k"}
    notation, _, nxt = ply(make_state(pieces, active=B), mv("a7a1"), Weather.CLEAR)
    assert notation == "Ra1#" and nxt.result.winner is B


def test_weather_can_remove_a_check_the_move_created():
    state = make_state({"a1": "K", "f8": "r", "h8": "k"}, active=B)
    assert ply(state, mv("f8f1"), Weather.CLEAR)[0] == "Rf1+"  # range 7 reaches a1
    notation, events, _ = ply(state, mv("f8f1"), Weather.SNOWFALL)  # range 4 does not
    assert notation == "Rf1" and tokens(events) == ["~Snowfall"]


def test_deployment_creates_a_check_marked_at_the_next_decision():
    order = Factory(sq("f5"), W, sq("f7"), ProductionOrder(N, 1))
    state = make_state({"a1": "K", "h8": "k", "a7": "p"}, active=B, factories=(order,))
    notation, events, nxt = ply(state, mv("a7a6"), Weather.CLEAR)
    assert notation == "a6"  # White, not Black, is about to decide; White is not in check
    assert tokens(events) == ["N@f7"]
    deployed = next(e for e in events if e["type"] == "deployed")
    assert deployed == {**deployed, "player": "white", "piece": "knight", "square": "f7", "factory": "f5", "phase": "turn_start"}
    assert ply(nxt, mv("a1b1"))[0] == "Kb1+"  # Black now decides in check from the deployed knight


def test_factory_destruction_and_capture_events():
    enemy = Factory(sq("e5"), B, sq("e6"))
    notation, events, _ = ply(make_state({"e1": "R", "a1": "K", "h8": "k"}, factories=(enemy,)), mv("e1e5"))
    assert notation == "Re5" and tokens(events) == ["xF@e5"]
    notation, events, _ = ply(make_state({"e1": "R", "e5": "n", "a1": "K", "h8": "k"}, factories=(enemy,)), mv("e1e5"))
    # The rook burns 1 coal to move in Clear (recorded without a token), then destroys and captures.
    assert notation == "Rxe5" and [e["type"] for e in events if e["phase"] == "action"] == ["fuel", "factory_destroyed", "capture"]
    assert next(e for e in events if e["type"] == "fuel")["coal"] == 1


def test_paused_and_blocked_production_events():
    # 2 coal + 1 passive pays the 3-coal Snowfall heating, leaving nothing for production.
    paused = make_state(
        {"a1": "K", "h8": "k"}, active=B, weather=Weather.SNOWFALL, inventories=((50, 30, 2), (50, 30, 30)),
        factories=(Factory(sq("e3"), W, sq("e4"), ProductionOrder(N, 1)),),
    )
    _, events, _ = ply(paused, mv("h8g8"), Weather.SNOWFALL)
    assert tokens(events) == ["F@e3 paused"]
    assert next(e for e in events if e["type"] == "production_paused")["held_for_king"] is False
    blocked = make_state(
        {"a1": "K", "h8": "k", "e4": "p"}, active=B, factories=(Factory(sq("e3"), W, sq("e4"), ProductionOrder(P, 1)),),
    )
    _, events, _ = ply(blocked, mv("h8g8"), Weather.CLEAR)
    assert tokens(events) == ["F@e3 blocked"]


def test_king_freezing_event_and_no_check_marker():
    # Legacy rules: the first unpaid heating freezes the king.
    poor = make_state({"a1": "K", "h8": "k"}, active=B, weather=Weather.BLIZZARD, inventories=((50, 30, 0), (50, 30, 30)),
                      config=LEGACY_CONFIG)
    notation, events, nxt = ply(poor, mv("h8g8"), Weather.BLIZZARD)
    assert notation == "Kg8" and tokens(events) == ["K@a1 frozen"]
    assert events[-1]["player"] == "white" and nxt.result.winner is B


def test_unchanged_weather_is_recorded_but_not_tokenised():
    _, events, _ = ply(make_state({"a1": "K", "h8": "k"}, active=B), mv("h8g8"), Weather.CLEAR)
    weather = [e for e in events if e["type"] == "weather"]
    assert weather == [{**weather[0], "from": "clear", "to": "clear", "token": None, "round": 2}]


def test_ply_text_and_results():
    entry = {"notation": "Kb1+", "events": [{"token": None}, {"token": "~Blizzard"}, {"token": "N@f7"}]}
    assert ply_text(entry) == "Kb1+ [~Blizzard] [N@f7]"
    assert result_score(None) == "*" and result_score({"winner": None, "reason": "round_limit"}) == "1/2-1/2"
    assert result_score({"winner": "black", "reason": "king_frozen"}) == "0-1"
    assert termination_text({"winner": "black", "reason": "king_frozen"}) == "White's king froze"
    assert termination_text({"winner": "white", "reason": "resignation"}) == "Black resigned"


def test_research_tokens_and_check_from_upgraded_geometry():
    notation, events, _ = ply(initial_state(), Research(Technology.EFFICIENT_FURNACES))
    assert notation == "T:EF" and [e for e in events if e["phase"] == "action"] == []
    # Mechanized Rooks makes the d4 rook attack e5 diagonally: the research gives check.
    notation, _, _ = ply(make_state({"a1": "K", "d4": "R", "e5": "k"}), Research(Technology.MECHANIZED_ROOKS))
    assert notation == "T:MR+"

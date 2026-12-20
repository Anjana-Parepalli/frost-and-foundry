"""Technology research: legality, effects through the shared attack geometry,
upkeep modifiers, engine integration and API/record serialization."""

import warnings
from dataclasses import replace

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from fastapi.testclient import TestClient  # noqa: E402

from api.app import app  # noqa: E402
from api.notation import tech_code  # noqa: E402
from core.board import Piece, PieceType, Player, Resource, parse_square as sq, square_name  # noqa: E402
from core.config import Technology, Weather  # noqa: E402
from core.economy import turn_income  # noqa: E402
from core.movement import attack_map, may_reach, piece_attacks, slide_range  # noqa: E402
from core.rules import (  # noqa: E402
    IllegalActionError,
    advance_turn,
    apply_action,
    initial_state,
    is_in_check,
    legal_actions,
)
from core.state import Factory, Move, ProductionOrder, Research, TerminalReason  # noqa: E402
from core.technology import TECH_INFO, king_upkeep, production_upkeep  # noqa: E402
from engine.evaluation import evaluate, technology_value  # noqa: E402
from engine.search import SearchConfig, _order, search  # noqa: E402
from tests.helpers import legal_moves, make_state, play  # noqa: E402
from dataclasses import replace  # noqa: E402
from functools import partial  # noqa: E402

from core.config import LEGACY_CONFIG  # noqa: E402

# This module's expectations were written for the rules before the winter economy
# (milestone 7); they are pinned to LEGACY_CONFIG so they keep testing those exact
# values. The current rules are covered in tests/test_winter_economy.py.
make_state = partial(make_state, config=LEGACY_CONFIG)


W, B = Player.WHITE, Player.BLACK
MR = Technology.MECHANIZED_ROOKS
MC = Technology.MOBILE_CAVALRY
EF = Technology.EFFICIENT_FURNACES
WL = Technology.WINTER_LOGISTICS
RI = Technology.ROYAL_INSULATION


def techs(state, white=(), black=()):
    return replace(state, technologies=(frozenset(white), frozenset(black)))


def names(squares) -> set[str]:
    return {square_name(s) for s in squares}


def research(state) -> list[Research]:
    return [a for a in legal_actions(state) if isinstance(a, Research)]


# --- the research action ------------------------------------------------------------


def test_research_spends_gold_and_is_owned_by_the_researcher_only():
    state = initial_state(LEGACY_CONFIG)
    assert set(research(state)) == {Research(t) for t in LEGACY_CONFIG.research_cost}
    after = apply_action(state, Research(MR))
    gold = Resource.GOLD.value
    assert after.inventories[W.value][gold] == state.inventories[W.value][gold] - 40
    assert after.inventories[W.value][1:] == state.inventories[W.value][1:]
    assert after.inventories[B.value] == state.inventories[B.value]
    assert after.has_tech(W, MR) and not after.has_tech(B, MR)
    # The original state (and any sibling search branch built from it) is untouched.
    assert state.technologies == (frozenset(), frozenset())


def test_research_consumes_the_turn():
    after = apply_action(initial_state(LEGACY_CONFIG), Research(EF))
    assert after.active is W  # apply_action performs only the voluntary action
    nxt = advance_turn(after)
    assert nxt.active is B and nxt.has_tech(W, EF)
    again = play(nxt, ["e7e5"])  # Black replies; White decides again
    assert again.active is W and Research(EF) not in legal_actions(again)


def test_unaffordable_and_duplicate_research_are_illegal():
    poor = make_state({"e1": "K", "e8": "k"}, inventories=((29, 30, 30), (50, 30, 30)))
    assert research(poor) == []  # the cheapest technology costs 30 gold
    with pytest.raises(IllegalActionError):
        apply_action(poor, Research(EF))
    owned = techs(make_state({"e1": "K", "e8": "k"}), white=[MR])
    assert Research(MR) not in legal_actions(owned) and Research(MC) in legal_actions(owned)
    with pytest.raises(IllegalActionError):
        apply_action(owned, Research(MR))
    # Black has not researched it, so Black still may.
    assert Research(MR) in legal_actions(replace(owned, active=B))


def test_research_is_illegal_in_check_and_can_give_check():
    checked = techs(make_state({"e4": "K", "d5": "r", "h8": "k"}), black=[MR])
    assert is_in_check(checked, W)
    assert all(isinstance(a, Move) for a in legal_actions(checked))
    # Researching Mechanized Rooks puts the diagonal-adjacent king in check at once.
    state = make_state({"a1": "K", "d4": "R", "e5": "k"})
    assert not is_in_check(state, B)
    assert is_in_check(apply_action(state, Research(MR)), B)


# --- upgraded geometry: moves, attacks, king safety, influence ----------------------


KNIGHT_FROM_D4 = {"b3", "b5", "c2", "c6", "e2", "e6", "f3", "f5"}


def test_mobile_cavalry_is_player_specific():
    state = techs(make_state({"e1": "K", "e8": "k", "d4": "N", "d5": "n"}), black=[MC])
    assert names(piece_attacks(state, sq("d4"))) == KNIGHT_FROM_D4
    assert {"c5", "e5", "d6", "d4"} <= names(piece_attacks(state, sq("d5")))
    black_moves = {m.uci() for m in legal_moves(replace(state, active=B)) if m.from_sq == sq("d5")}
    assert {"d5c5", "d5e5", "d5d6", "d5d4"} <= black_moves  # d4 is a capture


def test_mechanized_rook_moves_and_captures_diagonally():
    pieces = {"a1": "K", "h8": "k", "d4": "R", "e5": "p", "c3": "P"}
    plain = make_state(pieces)
    upgraded = techs(plain, white=[MR])
    assert {"c5", "e5", "c3", "e3"} <= names(piece_attacks(upgraded, sq("d4")))
    moves = {m.uci() for m in legal_moves(upgraded) if m.from_sq == sq("d4")}
    assert {"d4e5", "d4c5", "d4e3"} <= moves and "d4c3" not in moves  # own pawn on c3
    assert not {"d4e5", "d4c5"} & {m.uci() for m in legal_moves(plain)}
    after = apply_action(upgraded, Move.from_uci("d4e5"))
    assert after.board[sq("e5")] == Piece(W, PieceType.ROOK)


def test_king_safety_sees_upgraded_attacks():
    pieces = {"e4": "K", "d5": "r", "h8": "k"}
    assert not is_in_check(make_state(pieces), W)
    upgraded = techs(make_state(pieces), black=[MR])
    assert is_in_check(upgraded, W)
    moves = {m.uci() for m in legal_moves(upgraded)}
    assert "e4d5" in moves  # capturing the undefended rook ends the check
    assert "e4e5" not in moves and "e4c4" not in moves  # still on the rook's lines
    # A king may not step next to an upgraded knight's orthogonal reach either.
    cavalry = techs(make_state({"e1": "K", "e3": "n", "h8": "k"}), black=[MC])
    assert "e1e2" not in {m.uci() for m in legal_moves(cavalry)}


def test_influence_and_income_follow_upgraded_attacks():
    plain = make_state({"a1": "K", "h8": "k", "g5": "R"})  # f4 holds a gold deposit
    upgraded = techs(plain, white=[MR])
    assert attack_map(plain, W)[sq("f4")] == 0 and attack_map(upgraded, W)[sq("f4")] == 1
    gold = Resource.GOLD.value
    assert turn_income(upgraded, W)[gold] == turn_income(plain, W)[gold] + plain.config.deposit_yield[Resource.GOLD]


def test_benefits_apply_to_newly_manufactured_pieces():
    order = ProductionOrder(PieceType.KNIGHT, 1)
    state = techs(
        make_state({"a1": "K", "h8": "k"}, active=B, factories=(Factory(sq("d3"), W, sq("d4"), order),)),
        white=[MC],
    )
    after = play(state, ["h8h7"])  # White's turn start finishes and deploys the knight
    assert after.board[sq("d4")] == Piece(W, PieceType.KNIGHT)
    assert {"d5", "c4", "e4", "d3"} <= names(piece_attacks(after, sq("d4")))


@pytest.mark.parametrize("weather", list(Weather))
def test_may_reach_never_excludes_an_upgraded_attack(weather):
    # Exhaustive over every square and piece type with every technology owned.
    for kind in PieceType:
        for origin in range(64):
            state = techs(make_state({square_name(origin): kind.value.upper()}, weather=weather), white=list(Technology))
            for target in piece_attacks(state, origin):
                assert may_reach(origin, kind, target), (kind, square_name(origin), square_name(target))


# --- winter modifiers -----------------------------------------------------------------


@pytest.mark.parametrize("weather,plain,upgraded", [
    (Weather.CLEAR, 7, 7), (Weather.SNOWFALL, 4, 5), (Weather.BLIZZARD, 2, 3),
])
def test_winter_logistics_extends_sliding_range_up_to_the_clear_maximum(weather, plain, upgraded):
    state = make_state({"a1": "R", "h8": "k", "h1": "K"}, weather=weather)
    owned = techs(state, white=[WL])
    assert slide_range(state, W) == plain and slide_range(owned, W) == upgraded
    assert slide_range(owned, B) == plain
    assert names(piece_attacks(owned, sq("a1"))) >= {f"a{1 + upgraded}"}
    if upgraded < 7:
        assert f"a{2 + upgraded}" not in names(piece_attacks(owned, sq("a1")))


def test_upkeep_reductions_never_go_below_one():
    state = make_state({"a1": "K", "h8": "k"})
    owned = techs(state, white=[EF, RI])
    for weather, base, reduced in [(Weather.CLEAR, 1, 1), (Weather.SNOWFALL, 2, 1), (Weather.BLIZZARD, 3, 2)]:
        assert production_upkeep(state, W, weather) == king_upkeep(state, W, weather) == base
        assert production_upkeep(owned, W, weather) == king_upkeep(owned, W, weather) == reduced
        assert production_upkeep(owned, B, weather) == king_upkeep(owned, B, weather) == base


def test_reduced_upkeep_is_paid_at_turn_start():
    order = ProductionOrder(PieceType.ROOK, 3)
    base = make_state(
        {"a1": "K", "h8": "k"}, active=B, weather=Weather.SNOWFALL, factories=(Factory(sq("d3"), W, sq("d4"), order),)
    )

    def coal(state):
        return play(state, ["h8h7"]).inventories[W.value][Resource.COAL.value]

    assert coal(techs(base, white=[EF])) == coal(base) + 1
    assert coal(techs(base, white=[RI])) == coal(base) + 1
    assert coal(techs(base, white=[EF, RI])) == coal(base) + 2


def test_royal_insulation_can_save_a_freezing_king():
    # Blizzard heating is 3 coal; White starts its turn with 0 + 2 passive income.
    cold = make_state({"a1": "K", "h8": "k"}, active=B, weather=Weather.BLIZZARD, inventories=((50, 30, 0), (50, 30, 30)))
    assert play(cold, ["h8h7"]).result.reason is TerminalReason.KING_FROZEN
    assert play(techs(cold, white=[RI]), ["h8h7"]).result is None


# --- engine -----------------------------------------------------------------------------


def test_evaluation_values_owned_technology_modestly():
    state = initial_state(LEGACY_CONFIG)
    for tech in LEGACY_CONFIG.research_cost:
        value = technology_value(state, W, tech)
        assert 0 < value < 1, tech  # well under a pawn
        assert evaluate(techs(state, white=[tech]), W) > evaluate(state, W)


def test_ordering_keeps_every_research_action():
    state = initial_state(LEGACY_CONFIG)
    full = _order(state, legal_actions(state), SearchConfig(selective=False), 1, lambda: None)
    assert {a for a in full if isinstance(a, Research)} == set(research(state))


def test_boreas_selects_research_when_it_mates():
    # Mechanized Rooks turns Rg7 into a diagonal attack on h8; g7 is guarded by
    # the king and every flight square is covered, so researching mates at once.
    state = make_state({"f6": "K", "g7": "R", "h8": "k"})
    assert Research(MR) in legal_actions(state)
    result = search(state, SearchConfig(time_budget_s=None, max_nodes=4000))
    assert result.action == Research(MR)
    nxt = advance_turn(apply_action(state, result.action))
    assert nxt.result.reason is TerminalReason.CHECKMATE and nxt.result.winner is W


# --- API and records ---------------------------------------------------------------------


@pytest.mark.usefixtures("fast_ai")
def test_research_through_the_api_history_and_record():
    client = TestClient(app)
    g = client.post("/api/games", json={"seed": 3, "ai": "recruit"}).json()
    catalog = {t["id"]: t for t in g["config"]["research"]}
    assert set(catalog) == {t.value for t in Technology}
    assert catalog["mechanized_rooks"]["cost"]["gold"] == 40 and catalog["mechanized_rooks"]["category"] == "Military Engineering"
    assert {"type": "research", "tech": "mechanized_rooks"} in g["legal_actions"]
    bad = client.post(f"/api/games/{g['id']}/actions", json={"revision": 0, "action": {"type": "research", "tech": "warp_drive"}})
    assert bad.status_code == 422
    r = client.post(f"/api/games/{g['id']}/actions",
                    json={"revision": 0, "action": {"type": "research", "tech": "mechanized_rooks"}})
    assert r.status_code == 200
    s = r.json()
    ply = s["history"][0]
    assert ply["notation"] == "T:MR" and ply["action"] == {"type": "research", "tech": "mechanized_rooks"}
    assert ply["description"] == "Researches Mechanized Rooks (40 gold)" and ply["action_delta"]["gold"] == -40
    assert s["players"]["white"]["technologies"] == ["mechanized_rooks"] and s["players"]["black"]["technologies"] == []
    record = client.get(f"/api/games/{g['id']}/record").json()
    assert record["start"]["technologies"] == {"white": [], "black": []}
    assert record["final"]["technologies"]["white"] == ["mechanized_rooks"]
    assert client.get(f"/api/games/{g['id']}/record.txt").text.splitlines()[-2].startswith("1. T:MR")


def test_tech_codes_are_unique():
    codes = [tech_code(t) for t in Technology]
    assert len(set(codes)) == len(codes) and tech_code(MR) == "MR"
    assert all(TECH_INFO[t].category in ("Military Engineering", "Thermal Engineering") for t in Technology)

"""Milestone 9B: the technology tree (ruleset tech-tree-1).

Tier I technologies keep their identifiers, prices and effects; each tier II requires
its tier I and replaces its magnitude. Fuel Efficiency discounts only moves whose
table cost is 2 or more. Earlier rulesets keep their exact rules and fingerprints.
"""

from dataclasses import replace

import pytest

from api.notation import tech_code
from cloud.codec import RULESETS, decode_game, encode_game, rules_fingerprint
from core.board import Piece, PieceType, Player, Resource, parse_square as sq, square_name
from core.config import DEFAULT_CONFIG, LEGACY_CONFIG, WINTER_ECONOMY_1, Technology as T, Weather
from core.economy import movement_cost
from core.movement import attack_map, piece_attacks, slide_range
from core.rules import apply_action, is_in_check, legal_actions
from core.state import Factory, Move, ProductionOrder, Research
from core.technology import king_upkeep, production_upkeep
from engine.evaluation import technology_value
from tests.helpers import legal_moves, make_state, play

W, B = Player.WHITE, Player.BLACK
COAL = Resource.COAL.value


def techs(state, white=(), black=()):
    return replace(state, technologies=(frozenset(white), frozenset(black)))


def names(squares) -> set[str]:
    return {square_name(s) for s in squares}


def research(state):
    return {a.tech for a in legal_actions(state) if isinstance(a, Research)}


# --- rulesets ---------------------------------------------------------------------------


def test_earlier_rulesets_keep_their_rules_and_fingerprints():
    # Pinned before milestone 9B: stored games and records reference these exactly.
    assert rules_fingerprint(WINTER_ECONOMY_1) == "sha256:99907262d72cf488"
    assert rules_fingerprint(LEGACY_CONFIG) == "sha256:c6459b5b869dd0b1"
    assert set(RULESETS) == {"tech-tree-1", "winter-economy-1", "legacy-m6"}
    for old in (WINTER_ECONOMY_1, LEGACY_CONFIG):
        assert set(old.research_cost) == {T.MECHANIZED_ROOKS, T.MOBILE_CAVALRY, T.EFFICIENT_FURNACES,
                                          T.WINTER_LOGISTICS, T.ROYAL_INSULATION}
        assert not old.research_prerequisites
    # An old game never offers the new technologies, whatever its gold.
    rich = make_state({"a1": "K", "h8": "k"}, config=WINTER_ECONOMY_1, inventories=((999, 0, 0), (0, 0, 0)))
    assert research(rich) == set(WINTER_ECONOMY_1.research_cost)


def test_tree_prices_and_prerequisites():
    c = DEFAULT_CONFIG
    assert c.ruleset == "tech-tree-1"
    gold = {t: cost[0] for t, cost in c.research_cost.items()}
    assert gold == {T.MECHANIZED_ROOKS: 40, T.MECHANIZED_ROOKS_2: 65, T.MOBILE_CAVALRY: 35, T.MOBILE_CAVALRY_2: 60,
                    T.WINTER_LOGISTICS: 45, T.WINTER_LOGISTICS_2: 70, T.EFFICIENT_FURNACES: 30,
                    T.EFFICIENT_FURNACES_2: 50, T.ROYAL_INSULATION: 40, T.ROYAL_INSULATION_2: 65,
                    T.FUEL_EFFICIENCY: 45, T.FUEL_EFFICIENCY_2: 70}
    assert all(cost[1:] == (0, 0) for cost in c.research_cost.values())
    assert len(c.research_prerequisites) == 6 and all(v not in c.research_prerequisites for v in c.research_prerequisites.values())
    with pytest.raises(ValueError):
        replace(c, research_prerequisites={T.MECHANIZED_ROOKS_2: T.FUEL_EFFICIENCY_2, **{}},
                research_cost={T.MECHANIZED_ROOKS_2: (1, 0, 0)})


def test_tier_two_needs_tier_one_and_nothing_is_bought_twice():
    state = make_state({"a1": "K", "h8": "k"}, inventories=((500, 0, 0), (0, 0, 0)))
    roots = {T.MECHANIZED_ROOKS, T.MOBILE_CAVALRY, T.EFFICIENT_FURNACES, T.WINTER_LOGISTICS, T.ROYAL_INSULATION,
             T.FUEL_EFFICIENCY}
    assert research(state) == roots
    owned = techs(state, white=[T.MECHANIZED_ROOKS])
    assert research(owned) == (roots - {T.MECHANIZED_ROOKS}) | {T.MECHANIZED_ROOKS_2}
    both = techs(state, white=[T.MECHANIZED_ROOKS, T.MECHANIZED_ROOKS_2])
    assert T.MECHANIZED_ROOKS_2 not in research(both) and T.MECHANIZED_ROOKS not in research(both)
    # Unaffordable: 64 gold cannot buy the 65-gold tier II.
    poor = replace(owned, inventories=((64, 0, 0), (0, 0, 0)))
    assert T.MECHANIZED_ROOKS_2 not in research(poor)
    # Researching consumes the turn and exactly the price.
    after = play(owned, [Research(T.MECHANIZED_ROOKS_2)])
    assert after.active is B and after.inventories[W.value][0] == 500 - 65 and after.has_tech(W, T.MECHANIZED_ROOKS_2)


def test_research_respects_king_safety():
    # White is in check from the rook on e8: researching does not resolve it.
    state = make_state({"e1": "K", "e8": "r", "a8": "k"}, inventories=((500, 0, 0), (0, 0, 0)))
    assert is_in_check(state, W) and research(state) == set()


# --- tier II geometry -------------------------------------------------------------------


def test_mechanized_rooks_two_reaches_two_diagonal_squares_and_is_blocked():
    state = make_state({"d4": "R", "a1": "K", "h8": "k", "e5": "P", "c3": "p", "b6": "n"})
    one = techs(state, white=[T.MECHANIZED_ROOKS])
    two = techs(state, white=[T.MECHANIZED_ROOKS, T.MECHANIZED_ROOKS_2])
    diag1 = {"c3", "c5", "e3", "e5"}
    assert diag1 <= names(piece_attacks(one, sq("d4"))) and "f6" not in names(piece_attacks(one, sq("d4")))
    attacks = names(piece_attacks(two, sq("d4")))
    # e5 friendly (attacked = defended) blocks f6; c3 enemy blocks b2; c5 empty lets b6 be reached; e3 lets f2.
    assert {"e5", "c3", "c5", "b6", "e3", "f2"} <= attacks and not {"f6", "b2", "a7", "g1"} & attacks
    moves = {m.uci() for m in legal_moves(two) if square_name(m.from_sq) == "d4"}
    assert "d4b6" in moves and "d4c3" in moves and "d4e5" not in moves  # captures enemies, not friends
    assert "d4f6" not in moves


def test_mobile_cavalry_two_slides_two_orthogonal_squares_and_keeps_jumps():
    state = make_state({"d4": "N", "a1": "K", "h8": "k", "d5": "P", "e4": "p", "c4": "P"})
    two = techs(state, white=[T.MOBILE_CAVALRY, T.MOBILE_CAVALRY_2])
    attacks = names(piece_attacks(two, sq("d4")))
    assert {"d5", "e4", "c4", "d3", "d2"} <= attacks
    assert not {"d6", "f4", "b4"} & attacks  # blocked second squares; no jumping orthogonally
    assert {"c6", "e6", "b5", "f5", "b3", "f3", "c2", "e2"} <= attacks  # L-moves still jump over d5/c4/e4
    one = techs(state, white=[T.MOBILE_CAVALRY])
    assert "d2" not in names(piece_attacks(one, sq("d4")))


def test_short_range_patterns_ignore_weather_and_logistics():
    state = make_state({"d4": "R", "f4": "N", "a1": "K", "h8": "k"}, weather=Weather.BLIZZARD)
    full = techs(state, white=[T.MECHANIZED_ROOKS, T.MECHANIZED_ROOKS_2, T.MOBILE_CAVALRY, T.MOBILE_CAVALRY_2,
                               T.WINTER_LOGISTICS, T.WINTER_LOGISTICS_2])
    rook = names(piece_attacks(full, sq("d4")))
    assert "f6" in rook and "g7" not in rook and "b2" in rook and "a1" not in rook  # diagonals stop at two
    knight = names(piece_attacks(full, sq("f4")))
    assert {"f6", "f2", "h4"} <= knight and "f7" not in knight and "e4" in knight and "d4" in knight
    assert "c4" not in knight  # d4 (rook) blocks the knight's second orthogonal square


def test_tier_two_influence_gives_check_and_respects_pins():
    # The tier II rook on d4 attacks f6 through e5 and checks a king there.
    state = make_state({"d4": "R", "a1": "K", "f6": "k"}, active=B)
    assert not is_in_check(state, B)
    two = techs(state, white=[T.MECHANIZED_ROOKS, T.MECHANIZED_ROOKS_2])
    assert is_in_check(two, B) and attack_map(two, W)[sq("f6")] == 1
    # A pinned knight with Mobile Cavalry II may not leave the pin line.
    pinned = techs(make_state({"e1": "K", "e3": "N", "e8": "r", "a8": "k"}),
                   white=[T.MOBILE_CAVALRY, T.MOBILE_CAVALRY_2])
    knight_moves = {m.uci() for m in legal_moves(pinned) if square_name(m.from_sq) == "e3"}
    assert knight_moves <= {"e3e2", "e3e4", "e3e5"} and {"e3e5", "e3e2"} <= knight_moves  # only along the pin


def test_attacks_do_not_depend_on_affordability():
    broke = make_state({"d4": "R", "a1": "K", "h8": "k"}, weather=Weather.BLIZZARD,
                       inventories=((0, 0, 0), (0, 0, 0)))
    two = techs(broke, white=[T.MECHANIZED_ROOKS, T.MECHANIZED_ROOKS_2])
    assert "f6" in names(piece_attacks(two, sq("d4")))
    assert not any(square_name(m.from_sq) == "d4" for m in legal_moves(two))  # 3 coal needed, 0 owned


def test_winter_logistics_two_adds_two_capped_at_clear_range():
    state = make_state({"a1": "K", "h8": "k"}, weather=Weather.BLIZZARD)
    assert slide_range(techs(state, white=[T.WINTER_LOGISTICS]), W) == 3
    assert slide_range(techs(state, white=[T.WINTER_LOGISTICS, T.WINTER_LOGISTICS_2]), W) == 4
    snow = replace(state, weather=Weather.SNOWFALL)
    assert slide_range(techs(snow, white=[T.WINTER_LOGISTICS, T.WINTER_LOGISTICS_2]), W) == 6
    clear = replace(state, weather=Weather.CLEAR)
    assert slide_range(techs(clear, white=[T.WINTER_LOGISTICS, T.WINTER_LOGISTICS_2]), W) == 7


# --- thermal ----------------------------------------------------------------------------


def test_furnaces_and_insulation_two_reduce_by_two_never_below_one():
    state = make_state({"a1": "K", "h8": "k"})
    for weather, factory, king in ((Weather.CLEAR, 1, 2), (Weather.SNOWFALL, 2, 3), (Weather.BLIZZARD, 3, 4)):
        s = replace(state, weather=weather)
        two = techs(s, white=[T.EFFICIENT_FURNACES, T.EFFICIENT_FURNACES_2, T.ROYAL_INSULATION, T.ROYAL_INSULATION_2])
        one = techs(s, white=[T.EFFICIENT_FURNACES, T.ROYAL_INSULATION])
        assert production_upkeep(one, W) == max(1, factory - 1) and production_upkeep(two, W) == max(1, factory - 2)
        assert king_upkeep(one, W) == max(1, king - 1) and king_upkeep(two, W) == max(1, king - 2)


@pytest.mark.parametrize("weather", list(Weather))
def test_fuel_efficiency_discounts_only_costly_moves(weather):
    table = DEFAULT_CONFIG.movement_cost
    base = make_state({"a1": "K", "b1": "N", "c1": "B", "d1": "Q", "h1": "R", "a2": "P", "h8": "k"}, weather=weather)
    one = techs(base, white=[T.FUEL_EFFICIENCY])
    two = techs(base, white=[T.FUEL_EFFICIENCY, T.FUEL_EFFICIENCY_2])
    for frm, to, kind in (("a1", "b2", PieceType.KING), ("a2", "a3", PieceType.PAWN), ("b1", "c3", PieceType.KNIGHT),
                          ("c1", "d2", PieceType.BISHOP), ("d1", "d3", PieceType.QUEEN), ("h1", "h3", PieceType.ROOK)):
        move = Move(sq(frm), sq(to))
        cost = table[kind][weather]
        expected1 = cost - 1 if cost >= 2 else cost
        expected2 = max(1, cost - 2) if cost >= 2 else cost
        assert movement_cost(one, move)[COAL] == expected1, (kind, weather)
        assert movement_cost(two, move)[COAL] == expected2, (kind, weather)
        assert movement_cost(base, move)[COAL] == cost
    # No piece becomes free: the queen in a blizzard costs 4, 3, then 2.
    if weather is Weather.BLIZZARD:
        assert [movement_cost(s, Move(sq("d1"), sq("d3")))[COAL] for s in (base, one, two)] == [4, 3, 2]


def test_upgrades_apply_to_manufactured_pieces():
    order = ProductionOrder(PieceType.ROOK, 1)
    state = techs(make_state({"a1": "K", "h8": "k"}, active=B, factories=(Factory(sq("d3"), W, sq("d4"), order),)),
                  white=[T.MECHANIZED_ROOKS, T.MECHANIZED_ROOKS_2])
    after = play(state, ["h8h7"])  # White's turn start finishes and deploys the rook on d4
    assert after.board[sq("d4")] == Piece(W, PieceType.ROOK)
    assert {"f6", "b6", "f2", "b2"} <= names(piece_attacks(after, sq("d4")))


# --- records, codec and engine ----------------------------------------------------------


def test_tokens_are_stable_and_unique():
    codes = {t: tech_code(t) for t in T}
    assert codes[T.MECHANIZED_ROOKS] == "MR" and codes[T.WINTER_LOGISTICS] == "WL"
    assert codes[T.MECHANIZED_ROOKS_2] == "MR2" and codes[T.FUEL_EFFICIENCY] == "FE" and codes[T.FUEL_EFFICIENCY_2] == "FE2"
    assert len(set(codes.values())) == len(T)


def test_tier_two_technologies_round_trip_through_the_codec():
    from api.controller import GameRegistry

    game = GameRegistry().create(seed=5, mode="local")
    game.state = techs(game.state, white=[T.MECHANIZED_ROOKS, T.MECHANIZED_ROOKS_2, T.FUEL_EFFICIENCY])
    back = decode_game(encode_game(game), game.history)
    assert back.state.technologies == game.state.technologies and back.state.config.ruleset == "tech-tree-1"


def test_engine_values_every_tree_technology_modestly():
    state = make_state({"a1": "K", "d1": "Q", "h1": "R", "b1": "N", "h8": "k"},
                       factories=(Factory(sq("c3"), W, sq("c4")),))
    for tech in T:
        value = technology_value(state, W, tech)
        assert 0 <= value < 1, tech
    assert technology_value(state, W, T.FUEL_EFFICIENCY) > 0


def test_a_stored_winter_economy_game_still_decodes_with_its_own_rules():
    """Games stored before 9B (ruleset winter-economy-1) keep their technologies and prices."""
    from api.controller import GameRegistry
    from core.rules import initial_state

    game = GameRegistry().create(seed=9, mode="local")
    game.state = game.start = initial_state(WINTER_ECONOMY_1)
    doc = encode_game(game)
    assert doc["ruleset"] == "winter-economy-1" and doc["fingerprint"] == "sha256:99907262d72cf488"
    back = decode_game(doc, game.history)
    assert back.state.config is WINTER_ECONOMY_1
    offered = {a.tech for a in legal_actions(back.state) if isinstance(a, Research)}
    assert offered == set(WINTER_ECONOMY_1.research_cost)

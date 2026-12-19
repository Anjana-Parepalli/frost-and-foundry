import pytest

from core.board import PieceType, Player, parse_square
from core.config import GameConfig
from core.rules import IllegalActionError, apply_action, legal_actions
from core.state import BuildFactory, Factory, Manufacture, Move, ProductionOrder
from tests.helpers import make_state

sq = parse_square
W, B = Player.WHITE, Player.BLACK


def fac(at, owner, deploy, order=None):
    return Factory(sq(at), owner, sq(deploy), order)


def builds(state):
    return [a for a in legal_actions(state) if isinstance(a, BuildFactory)]


PIECES = {"d2": "P", "a1": "K", "h8": "k", "e8": "r"}


def test_default_cap_is_two_and_blocks_third_factory():
    assert GameConfig().max_factories_per_player == 2
    one = make_state(PIECES, factories=(fac("a3", W, "a4"),))
    assert builds(one)
    two = make_state(PIECES, factories=(fac("a3", W, "a4"), fac("h3", W, "h4")))
    assert builds(two) == []
    with pytest.raises(IllegalActionError):
        apply_action(two, BuildFactory(sq("c3"), sq("c4")))


def test_cap_counts_only_own_factories_and_does_not_limit_manufacturing():
    state = make_state(
        PIECES, factories=(fac("a3", W, "a4"), fac("a6", B, "a5"), fac("h6", B, "h5"))
    )
    assert builds(state)  # Black's factories don't count against White
    full = make_state(PIECES, factories=(fac("a3", W, "a4"), fac("h3", W, "h4")))
    assert Manufacture(sq("a3"), PieceType.KNIGHT) in legal_actions(full)


def test_destroyed_factory_releases_capacity_for_rebuilding():
    state = make_state(
        {"d2": "P", "e1": "K", "h8": "k", "a8": "r"},
        active=B,
        factories=(fac("a3", W, "a4", ProductionOrder(PieceType.ROOK, 2)), fac("h3", W, "h4")),
    )
    after = apply_action(state, Move.from_uci("a8a3"))  # destroys the a3 factory
    assert len(after.factories) == 1
    white_turn = make_state(
        {"d2": "P", "e1": "K", "h8": "k", "a3": "r"}, factories=after.factories
    )
    assert builds(white_turn)


def test_unlimited_and_zero_caps():
    many = tuple(fac(s, W, s[0] + "4") for s in ("a3", "b3", "f3", "h3"))
    unlimited = make_state(PIECES, factories=many, config=GameConfig(max_factories_per_player=None))
    assert builds(unlimited)
    none_allowed = make_state(PIECES, config=GameConfig(max_factories_per_player=0))
    assert builds(none_allowed) == []


@pytest.mark.parametrize("bad", [-1, 1.5, True, "2"])
def test_invalid_cap_rejected(bad):
    with pytest.raises(ValueError):
        GameConfig(max_factories_per_player=bad)

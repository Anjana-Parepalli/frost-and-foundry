"""Immutable game state, actions and terminal results.

States are frozen dataclasses whose collections are tuples, so a transition
always builds a new state and sibling search branches cannot alias mutable data.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from core.board import (
    BoardMap,
    Inventory,
    Piece,
    PieceType,
    Player,
    Square,
    parse_square,
    square_name,
)
from core.config import GameConfig, Technology, Weather


class TerminalReason(Enum):
    CHECKMATE = "checkmate"
    STALEMATE = "stalemate"
    ROUND_LIMIT = "round_limit"
    KING_FROZEN = "king_frozen"


@dataclass(frozen=True, slots=True)
class GameResult:
    winner: Player | None  # None means draw
    reason: TerminalReason


@dataclass(frozen=True, slots=True)
class Move:
    from_sq: Square
    to_sq: Square
    promotion: PieceType | None = None

    def uci(self) -> str:
        suffix = self.promotion.value if self.promotion else ""
        return square_name(self.from_sq) + square_name(self.to_sq) + suffix

    @staticmethod
    def from_uci(text: str) -> Move:
        if len(text) not in (4, 5):
            raise ValueError(f"invalid move: {text!r}")
        promotion = PieceType(text[4]) if len(text) == 5 else None
        return Move(parse_square(text[:2]), parse_square(text[2:4]), promotion)


@dataclass(frozen=True, slots=True)
class BuildFactory:
    square: Square
    deploy_sq: Square


@dataclass(frozen=True, slots=True)
class Manufacture:
    factory_sq: Square
    kind: PieceType


@dataclass(frozen=True, slots=True)
class Research:
    tech: Technology


Action = Move | BuildFactory | Manufacture | Research


@dataclass(frozen=True, slots=True)
class ProductionOrder:
    kind: PieceType
    remaining: int  # production ticks left; 0 means complete and awaiting deployment


@dataclass(frozen=True, slots=True)
class Factory:
    square: Square
    owner: Player
    deploy_sq: Square
    order: ProductionOrder | None = None


@dataclass(frozen=True)
class GameState:
    board: tuple[Piece | None, ...]  # indexed by Square
    board_map: BoardMap
    config: GameConfig
    inventories: tuple[Inventory, Inventory]  # indexed by Player.value
    weather: Weather
    active: Player
    completed_rounds: int
    factories: tuple[Factory, ...] = ()  # sorted by square (stable processing order)
    result: GameResult | None = None
    # Researched technologies, indexed by Player.value; they apply to every
    # current and future piece and factory of that player.
    technologies: tuple[frozenset[Technology], frozenset[Technology]] = (frozenset(), frozenset())
    # Cold exposure of each king, indexed by Player.value: 0 is warm; reaching
    # ``config.exposure_threshold`` freezes the king.
    exposure: tuple[int, int] = (0, 0)

    def has_tech(self, player: Player, tech: Technology) -> bool:
        return tech in self.technologies[player.value]

    def piece_at(self, sq: Square) -> Piece | None:
        return self.board[sq]

    def factory_at(self, sq: Square) -> Factory | None:
        for factory in self.factories:
            if factory.square == sq:
                return factory
        return None

    def pieces(self, player: Player) -> list[tuple[Square, Piece]]:
        return [(sq, p) for sq, p in enumerate(self.board) if p is not None and p.owner is player]


BACK_RANK_ORDER = (
    PieceType.ROOK,
    PieceType.KNIGHT,
    PieceType.BISHOP,
    PieceType.QUEEN,
    PieceType.KING,
    PieceType.BISHOP,
    PieceType.KNIGHT,
    PieceType.ROOK,
)


def standard_board() -> tuple[Piece | None, ...]:
    board: list[Piece | None] = [None] * 64
    for player in Player:
        back = player.back_rank
        pawn_rank = back + player.forward
        for file, kind in enumerate(BACK_RANK_ORDER):
            board[back * 8 + file] = Piece(player, kind)
            board[pawn_rank * 8 + file] = Piece(player, PieceType.PAWN, can_double_step=True)
    return tuple(board)

"""Board coordinates, players, pieces and the static map (terrain and deposits).

Coordinate convention: a square is an int ``rank * 8 + file`` with file 0 = 'a'
and rank 0 = '1'. So a1 = 0, h1 = 7, a8 = 56, h8 = 63. White starts on ranks
1-2 (indices 0-1) and moves towards increasing rank.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

BOARD_SIZE = 8
NUM_SQUARES = BOARD_SIZE * BOARD_SIZE

Square = int


def square(file: int, rank: int) -> Square:
    return rank * BOARD_SIZE + file


def file_of(sq: Square) -> int:
    return sq % BOARD_SIZE


def rank_of(sq: Square) -> int:
    return sq // BOARD_SIZE


def on_board(file: int, rank: int) -> bool:
    return 0 <= file < BOARD_SIZE and 0 <= rank < BOARD_SIZE


def parse_square(name: str) -> Square:
    if len(name) != 2 or name[0] not in "abcdefgh" or name[1] not in "12345678":
        raise ValueError(f"invalid square name: {name!r}")
    return square(ord(name[0]) - ord("a"), int(name[1]) - 1)


def square_name(sq: Square) -> str:
    return "abcdefgh"[file_of(sq)] + str(rank_of(sq) + 1)


class Player(Enum):
    WHITE = 0
    BLACK = 1

    @property
    def opponent(self) -> Player:
        return Player.BLACK if self is Player.WHITE else Player.WHITE

    @property
    def forward(self) -> int:
        """Rank direction of pawn advance."""
        return 1 if self is Player.WHITE else -1

    @property
    def back_rank(self) -> int:
        return 0 if self is Player.WHITE else BOARD_SIZE - 1

    @property
    def promotion_rank(self) -> int:
        return self.opponent.back_rank


class PieceType(Enum):
    PAWN = "p"
    KNIGHT = "n"
    BISHOP = "b"
    ROOK = "r"
    QUEEN = "q"
    KING = "k"


PROMOTION_TYPES = (PieceType.QUEEN, PieceType.ROOK, PieceType.BISHOP, PieceType.KNIGHT)


@dataclass(frozen=True, slots=True)
class Piece:
    owner: Player
    kind: PieceType
    # True only for original pawns that have not yet moved. Manufactured pawns
    # are created with False, so they never receive the initial double step.
    can_double_step: bool = False

    @property
    def symbol(self) -> str:
        """FEN-style letter: uppercase for White."""
        letter = self.kind.value
        return letter.upper() if self.owner is Player.WHITE else letter


class Terrain(Enum):
    LAND = "land"  # Water is an optional later extension.


class Resource(Enum):
    """Values double as indices into an inventory tuple."""

    GOLD = 0
    IRON = 1
    COAL = 2


# Compact, immutable inventory: quantities indexed by Resource.value.
Inventory = tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Tile:
    terrain: Terrain = Terrain.LAND
    deposit: Resource | None = None


@dataclass(frozen=True)
class BoardMap:
    """Static map layer, shared immutably between states."""

    tiles: tuple[Tile, ...]

    def __post_init__(self) -> None:
        if len(self.tiles) != NUM_SQUARES:
            raise ValueError("a board map needs exactly 64 tiles")

    def tile(self, sq: Square) -> Tile:
        return self.tiles[sq]


STANDARD_DEPOSITS = {
    "b6": Resource.COAL,
    "g3": Resource.COAL,
    "f6": Resource.IRON,
    "c3": Resource.IRON,
    "c5": Resource.GOLD,
    "f4": Resource.GOLD,
}


def standard_map() -> BoardMap:
    deposits = {parse_square(name): res for name, res in STANDARD_DEPOSITS.items()}
    return BoardMap(tuple(Tile(deposit=deposits.get(sq)) for sq in range(NUM_SQUARES)))

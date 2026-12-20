"""Geometric attacks, influence counts and pseudo-legal move generation.

Attacks are purely geometric: they ignore pins and king safety, include
friendly-occupied (defended) squares, and are shared by king-safety checks and
influence. Pawn pushes are generated separately because pawn movement differs
from pawn attacks.

Extension points: weather limits sliding range via ``slide_range``; technology
upgrades add movement patterns in ``piece_attacks`` (the single source of piece
geometry); terrain passability belongs in ``_blocks``.
"""

from __future__ import annotations

from core.board import (
    NUM_SQUARES,
    PROMOTION_TYPES,
    PieceType,
    Player,
    Square,
    Terrain,
    file_of,
    on_board,
    rank_of,
    square,
)
from core.config import Technology
from core.state import GameState, Move

KNIGHT_STEPS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
KING_STEPS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
ROOK_DIRECTIONS = ((1, 0), (0, 1), (-1, 0), (0, -1))
BISHOP_DIRECTIONS = ((1, 1), (-1, 1), (-1, -1), (1, -1))
SLIDER_DIRECTIONS = {
    PieceType.ROOK: ROOK_DIRECTIONS,
    PieceType.BISHOP: BISHOP_DIRECTIONS,
    PieceType.QUEEN: ROOK_DIRECTIONS + BISHOP_DIRECTIONS,
}


def slide_range(state: GameState, player: Player) -> int:
    """How far ``player``'s rooks, bishops and queens slide in the current weather."""
    ranges = state.config.max_slide_range
    current = ranges[state.weather]
    if state.has_tech(player, Technology.WINTER_LOGISTICS_2):
        return min(current + 2, max(ranges.values()))  # never beyond the clear-weather range
    if state.has_tech(player, Technology.WINTER_LOGISTICS):
        return min(current + 1, max(ranges.values()))
    return current


# Tier II short-range patterns (rook diagonals, knight orthogonals) reach exactly two
# squares in every weather: weather and Winter Logistics never lengthen or shorten them.
SHORT_RANGE = 2


def _blocks(state: GameState, sq: Square) -> bool:
    """Whether the terrain of ``sq`` cannot be entered (only land exists for now)."""
    return state.board_map.tile(sq).terrain is not Terrain.LAND


def step_targets(state: GameState, sq: Square, steps) -> set[Square]:
    f, r = file_of(sq), rank_of(sq)
    out = set()
    for df, dr in steps:
        nf, nr = f + df, r + dr
        if on_board(nf, nr):
            target = square(nf, nr)
            if not _blocks(state, target):
                out.add(target)
    return out


def _rays(state: GameState, sq: Square, directions, max_range: int) -> set[Square]:
    f, r = file_of(sq), rank_of(sq)
    out = set()
    for df, dr in directions:
        nf, nr = f, r
        for _ in range(max_range):
            nf, nr = nf + df, nr + dr
            if not on_board(nf, nr):
                break
            target = square(nf, nr)
            if _blocks(state, target):
                break
            out.add(target)
            if state.board[target] is not None:
                break
    return out


def piece_attacks(state: GameState, sq: Square) -> set[Square]:
    """Squares the piece on ``sq`` geometrically attacks (each square once)."""
    piece = state.board[sq]
    if piece is None:
        return set()
    kind = piece.kind
    if kind is PieceType.PAWN:
        return step_targets(state, sq, ((-1, piece.owner.forward), (1, piece.owner.forward)))
    owner = piece.owner
    if kind is PieceType.KNIGHT:
        if state.has_tech(owner, Technology.MOBILE_CAVALRY_2):
            return step_targets(state, sq, KNIGHT_STEPS) | _rays(state, sq, ROOK_DIRECTIONS, SHORT_RANGE)
        if state.has_tech(owner, Technology.MOBILE_CAVALRY):
            return step_targets(state, sq, KNIGHT_STEPS + ROOK_DIRECTIONS)
        return step_targets(state, sq, KNIGHT_STEPS)
    if kind is PieceType.KING:
        return step_targets(state, sq, KING_STEPS)
    targets = _rays(state, sq, SLIDER_DIRECTIONS[kind], slide_range(state, owner))
    if kind is PieceType.ROOK:
        if state.has_tech(owner, Technology.MECHANIZED_ROOKS_2):
            targets |= _rays(state, sq, BISHOP_DIRECTIONS, SHORT_RANGE)
        elif state.has_tech(owner, Technology.MECHANIZED_ROOKS):
            targets |= step_targets(state, sq, BISHOP_DIRECTIONS)
    return targets


def attack_map(state: GameState, player: Player) -> tuple[int, ...]:
    """Influence: number of ``player``'s pieces attacking each square."""
    counts = [0] * NUM_SQUARES
    for sq, _ in state.pieces(player):
        for target in piece_attacks(state, sq):
            counts[target] += 1
    return tuple(counts)


def may_reach(sq: Square, kind: PieceType, target: Square) -> bool:
    """Conservative geometric pre-filter: False only if the piece cannot attack ``target``.

    Every non-slider pattern stays within Chebyshev distance 2; sliders must also
    share a rank, file or diagonal with the target. Technology upgrades keep these
    bounds: their extra patterns (rook diagonal, knight orthogonal) reach at most
    Chebyshev distance 2, and longer weather range keeps sliders on their lines.
    """
    df = abs(file_of(sq) - file_of(target))
    dr = abs(rank_of(sq) - rank_of(target))
    if max(df, dr) <= 2:
        return True
    if kind in SLIDER_DIRECTIONS:
        return df == 0 or dr == 0 or df == dr
    return False


def is_attacked(state: GameState, target: Square, by: Player) -> bool:
    return any(
        target in piece_attacks(state, sq)
        for sq, piece in state.pieces(by)
        if may_reach(sq, piece.kind, target)
    )


def _pawn_moves(state: GameState, sq: Square) -> list[Move]:
    piece = state.board[sq]
    player = piece.owner
    targets = []
    one = sq + 8 * player.forward
    if 0 <= one < NUM_SQUARES and state.board[one] is None and not _blocks(state, one):
        targets.append(one)
        two = one + 8 * player.forward
        if piece.can_double_step and state.board[two] is None and not _blocks(state, two):
            targets.append(two)
    for target in piece_attacks(state, sq):
        victim = state.board[target]
        if victim is not None and victim.owner is not player and victim.kind is not PieceType.KING:
            targets.append(target)
    moves = []
    for target in targets:
        if rank_of(target) == player.promotion_rank:
            moves.extend(Move(sq, target, kind) for kind in PROMOTION_TYPES)
        else:
            moves.append(Move(sq, target))
    return moves


def pseudo_legal_moves(state: GameState, player: Player) -> list[Move]:
    """Moves obeying piece movement and occupancy, ignoring own king safety.

    Kings are never capturable, so squares holding a king are never targets.
    """
    moves: list[Move] = []
    for sq, piece in state.pieces(player):
        if piece.kind is PieceType.PAWN:
            moves.extend(_pawn_moves(state, sq))
            continue
        for target in sorted(piece_attacks(state, sq)):
            occupant = state.board[target]
            if occupant is None or (
                occupant.owner is not player and occupant.kind is not PieceType.KING
            ):
                moves.append(Move(sq, target))
    return moves

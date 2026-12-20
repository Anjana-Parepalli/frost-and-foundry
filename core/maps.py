"""Named deposit maps and validation of custom maps.

A map is the placement of resource deposits on the 8x8 board (terrain stays land).
Deposits may sit only on ranks 3-6, at most one per square; the pieces' starting
position never changes. Presets are rotationally symmetric (a square and its 180-degree
image hold the same resource), which mirrors each side's access but does not by itself
make a map fair: White moves first, and the weather does not care whose turn it is.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.board import NUM_SQUARES, BoardMap, Resource, Square, Tile, parse_square, rank_of, square_name

G, I, C = Resource.GOLD, Resource.IRON, Resource.COAL
DEPOSIT_RANKS = range(2, 6)  # rank indices 2-5, i.e. ranks 3-6


@dataclass(frozen=True)
class MapPreset:
    id: str
    name: str
    summary: str
    deposits: dict[str, Resource]


PRESETS: dict[str, MapPreset] = {
    p.id: p
    for p in (
        MapPreset("foundry", "The Foundry", "The original map: one deposit of each resource near each side, gold in the centre.",
                  {"c3": I, "g3": C, "f4": G, "c5": G, "b6": C, "f6": I}),
        MapPreset("frozen-frontier", "Frozen Frontier", "The only coal sits in the centre; gold and iron stay near home.",
                  {"d4": C, "e5": C, "b3": G, "g6": G, "g3": I, "b6": I}),
        MapPreset("iron-basin", "Iron Basin", "Iron everywhere, coal only on the far edges.",
                  {"c3": I, "f6": I, "f3": I, "c6": I, "e4": I, "d5": I, "h4": C, "a5": C, "e3": G, "d6": G}),
        MapPreset("goldfields", "The Goldfields", "Four gold deposits in the centre; iron and coal on the wings.",
                  {"d4": G, "e5": G, "e4": G, "d5": G, "b3": I, "g6": I, "g3": C, "b6": C}),
        MapPreset("no-mans-land", "No Man's Land", "Every deposit on ranks 4 and 5, between the armies.",
                  {"d4": G, "e5": G, "e4": I, "d5": I, "c4": C, "f5": C}),
    )
}
DEFAULT_MAP = "foundry"


def rotated(sq: Square) -> Square:
    """The square's 180-degree image (a1 <-> h8)."""
    return NUM_SQUARES - 1 - sq


def board_map(deposits: dict[Square, Resource]) -> BoardMap:
    return BoardMap(tuple(Tile(deposit=deposits.get(sq)) for sq in range(NUM_SQUARES)))


def preset_map(preset_id: str) -> BoardMap:
    return board_map({parse_square(n): r for n, r in PRESETS[preset_id].deposits.items()})


def deposits_of(m: BoardMap) -> dict[Square, Resource]:
    return {sq: t.deposit for sq, t in enumerate(m.tiles) if t.deposit is not None}


def identify(m: BoardMap) -> MapPreset | None:
    """The preset with exactly these deposits, or None for a custom map."""
    mine = {square_name(sq): r for sq, r in deposits_of(m).items()}
    return next((p for p in PRESETS.values() if p.deposits == mine), None)


def is_symmetric(deposits: dict[Square, Resource]) -> bool:
    return all(deposits.get(rotated(sq)) is r for sq, r in deposits.items())


def parse_custom(entries) -> dict[Square, Resource]:
    """Validate client-supplied deposits: a list of ``{"square": "c3", "resource": "iron"}``.

    Rejects anything malformed instead of repairing it: unknown squares, squares outside
    ranks 3-6, unknown resources, duplicate squares and oversized lists.
    """
    if not isinstance(entries, list):
        raise ValueError("deposits must be a list")
    if len(entries) > len(DEPOSIT_RANKS) * 8:
        raise ValueError("too many deposits")
    out: dict[Square, Resource] = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"square", "resource"}:
            raise ValueError("each deposit needs exactly a square and a resource")
        name, resource = entry["square"], entry["resource"]
        if not isinstance(name, str) or len(name) != 2 or name[0] not in "abcdefgh" or name[1] not in "12345678":
            raise ValueError(f"unknown square {name!r}")
        sq = parse_square(name)
        if rank_of(sq) not in DEPOSIT_RANKS:
            raise ValueError(f"deposits must be on ranks 3-6, not {name}")
        if not isinstance(resource, str) or resource.upper() not in Resource.__members__:
            raise ValueError(f"unknown resource {resource!r}")
        if sq in out:
            raise ValueError(f"two deposits on {name}")
        out[sq] = Resource[resource.upper()]
    return out


def choose_map(preset: str | None, deposits) -> BoardMap:
    """The map a new game uses: a preset by id, or validated custom deposits (not both)."""
    if deposits is not None:
        if preset not in (None, "custom"):
            raise ValueError("give a preset or custom deposits, not both")
        return board_map(parse_custom(deposits))
    preset = preset or DEFAULT_MAP
    if preset not in PRESETS:
        raise ValueError(f"unknown map {preset!r}")
    return preset_map(preset)


def describe(m: BoardMap) -> dict:
    """The map as shown to players and written to records."""
    preset = identify(m)
    deposits = deposits_of(m)
    counts = {r.name.lower(): sum(1 for v in deposits.values() if v is r) for r in Resource}
    return {"id": preset.id if preset else "custom", "name": preset.name if preset else "Custom map",
            "symmetric": is_symmetric(deposits), "counts": counts}


def catalogue() -> list[dict]:
    """Presets for the new-game screen (default first)."""
    return [{"id": p.id, "name": p.name, "summary": p.summary,
             "deposits": [{"square": n, "resource": r.name.lower()} for n, r in p.deposits.items()]}
            for p in PRESETS.values()]


def deposit_list(m: BoardMap) -> list[dict]:
    return [{"square": square_name(sq), "resource": r.name.lower()} for sq, r in sorted(deposits_of(m).items())]

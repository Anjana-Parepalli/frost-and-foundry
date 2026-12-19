# Frost & Foundry — Development Record

This document maintains implementation continuity across development sessions. It records significant information that cannot be readily inferred from the project specification, source code or Git history.

## Current Status

- Current milestone: 1 (Game Core) complete; next is milestone 2 (economy, industry, automatic phases, weather).
- Implementation status: core rules implemented and tested; not yet committed.
- Last verified test results: 21 passed (`.venv/bin/python -m pytest`, Python 3.12.x, pytest 9.2.0), 2026-12-19.

## Implementation Progress

### Milestone 1 — Game Core (done)

- `core/board.py`: coordinates, `Player`, `PieceType`, `Piece`, `Terrain`, `Resource`, `Inventory`, `Tile`, `BoardMap`, fixed deposit map.
- `core/config.py`: `Weather` enum, `GameConfig` (round limit, initial stock, sliding range per weather).
- `core/state.py`: frozen `GameState`, `Move` (UCI parse/format), `GameResult`, `TerminalReason`, standard board setup.
- `core/movement.py`: geometric attacks (`piece_attacks`), influence (`attack_map`), `is_attacked`, pseudo-legal moves.
- `core/rules.py`: king safety filter, `legal_actions`, `apply_action`, `advance_turn`, `terminal_result`, `initial_state`, `step` driver.
- `tests/test_core.py` (+ `tests/helpers.py`: `make_state`, `play`).

## Technical Decisions

- **Coordinates:** square = `rank * 8 + file`, a1 = 0, h8 = 63; White moves toward increasing rank. `parse_square`/`square_name` convert.
- **Immutable state:** `GameState` and `Piece` are frozen dataclasses; board and inventories are tuples. Transitions build new states via `dataclasses.replace` (one 64-tuple copy per move). This gives branch isolation by construction. Optimize only after profiling search.
- **Inventory:** tuple of ints indexed by `Resource.value` (GOLD=0, IRON=1, COAL=2). Inventories are indexed by `Player.value`. No economic logic yet.
- **Attacks vs movement:** `piece_attacks` is the single geometric source (includes defended friendly squares, ignores pins, set-deduplicated per piece). Non-pawn moves = attacked squares not holding a friendly piece or any king. Pawn pushes are generated separately. New movement patterns (tech) go into `piece_attacks`; terrain passability into `_blocks`; weather range via `slide_range` (already wired to `config.max_slide_range`).
- **King capture:** squares with a king are never move targets, so king capture is impossible even in states where the enemy king is attacked.
- **Legality:** pseudo-legal move → `_apply_unchecked` → reject if the acting king is attacked. King adjacency is covered because kings attack adjacent squares. Opponent king state is irrelevant (simultaneous-check rule).
- **Turn pipeline:** `apply_action` validates and applies only the voluntary action; the actor remains `active` in the returned intermediate state. `advance_turn(state, weather_outcome)` switches player, increments `completed_rounds` after Black, sets weather, runs `_enter_decision` (automatic phase hook — currently empty — then `terminal_result`). Terminal state is stored in `state.result`.
- **Weather contract:** `advance_turn` *requires* a weather outcome at round boundaries (after Black acts) and *rejects* one otherwise. Callers currently pass `Weather.CLEAR` / current weather; milestone 2 adds `weather_outcomes` and validation against the transition table.
- **Terminal priority:** no legal actions → checkmate (if in check) or stalemate; else round limit (`completed_rounds >= round_limit`) → draw.

## Assumptions and Specification Clarifications

- Sliding range by weather is implemented (README values 7/4/2) since it is a pure parameter of attack geometry; no weather *sampling or transitions* exist yet.
- `Terrain` has only `LAND`; any non-land terrain is treated as blocking in `_blocks` (placeholder semantics for water must be revisited if water is implemented: frozen water is traversable in Blizzard, knights jump over water).
- `advance_turn` does not verify that it receives a post-action intermediate state (there is no phase flag); callers must alternate `apply_action`/`advance_turn` (use `step`).
- A pawn's double step requires `can_double_step` (set only on the initial 16 pawns, cleared when moved). Manufactured pawns should be created with the default `False`.
- Round limit: draw is detected at White's decision state after Black completes round `round_limit`.

## Known Limitations and Technical Debt

- No castling or en passant (deferred by spec; disclose in UI).
- No economy, factories, production, deployment, king upkeep, weather transitions, technology, resignation or player observation function yet.
- `is_in_check` scans all opponent pieces' attacks per candidate move (~0.9 ms for the 20 initial legal moves). Fine for now; a reverse-attack check from the king square is the obvious optimization if search profiling demands it.
- Package is a top-level `core` package (per README layout) run from the repo root; `pyproject.toml` sets `pythonpath = ["."]` for pytest. Not installed as a distribution.

## Testing and Performance

- 21 tests pass: coordinates, initial position/map/inventory, 20 initial legal moves (both sides), blocked rays, pawn attacks vs movement, defended-square influence, per-piece dedup, pinned piece attacks/immobility, weather sliding range, double-step rules, promotion (incl. capture-promotion, mandatory choice), check evasion, forbidden king capture, king adjacency, simultaneous check (both legality and checkmate), illegal action rejection, Fool's mate through the driver (terminal only at decision boundary), stalemate, round-limit draw vs checkmate priority, weather-outcome contract, sibling state isolation, seeded random-game smoke test.
- Not tested: perft beyond depth 1 (no castling/en passant so standard perft numbers don't apply directly).
- Measured (Python 3.12, laptop): `legal_actions(initial)` ≈ 0.93 ms; seeded random game ≈ 2.4 ms per ply including legality and terminal evaluation.

## Open Questions

- None blocking. Milestone 2 should confirm: whether weather outcomes with zero transition probability (e.g. Clear → Blizzard) are rejected by `advance_turn`.

## Handoff

- Run tests: `.venv/bin/python -m pytest` (venv created with `python3.12 -m venv .venv` and `pip install pytest`; `.venv/` is gitignored).
- Next step (milestone 2): add to `GameState` factories/production orders; implement income from `attack_map` control (strictly greater influence), capture gold rewards in `_apply_unchecked`, king/factory coal upkeep and production/deployment inside `_enter_decision` before `terminal_result`; add `weather_outcomes(state)` and new action types (build factory, start manufacturing) to `Action`, `legal_actions` and `apply_action`. Factories must not block rays (relevant once they exist in `_rays`).

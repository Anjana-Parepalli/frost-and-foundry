# Frost & Foundry — Development Record

This document maintains implementation continuity across development sessions. It records significant information that cannot be readily inferred from the project specification, source code or Git history.

## Current Status

- Current milestone: 2 (Economy, Industry and Winter) complete, not yet committed. Next is milestone 3 (baseline agents and bounded stochastic search).
- Milestone 1 committed as `ee9dc09` on branch `milestone-1-game-core`.
- Last verified test results: **73 passed** (`.venv/bin/python -m pytest`, Python 3.12, pytest 9.2.0), 2026-12-19.

## Implementation Progress

### Milestone 1 — Game Core (done)

- `core/board.py`: coordinates, `Player`, `PieceType`, `Piece`, `Terrain`, `Resource`, `Inventory`, `Tile`, `BoardMap`, fixed deposit map.
- `core/state.py`: frozen `GameState`, actions, `GameResult`/`TerminalReason`, standard board.
- `core/movement.py`: geometric attacks (`piece_attacks`), influence (`attack_map`), `is_attacked`, pseudo-legal moves, `step_targets`.
- `core/rules.py`: legality, `apply_action`, `advance_turn`, `terminal_result`, `initial_state`, `step`.

### Milestone 2 — Economy, Industry and Winter (done)

- **A, economy:** `core/economy.py` handles inventory arithmetic (`add`, `can_afford`, `spend`, `single`, `with_inventory`), control (`controlled_squares`, strictly greater influence from `attack_map`), `territorial_income`, `turn_income` and `collect_income`. Captures pay gold to the capturer inside move application.
- **B, industry:** `Factory`, `ProductionOrder`, `BuildFactory` and `Manufacture` live in `core/state.py`, and `GameState.factories` is a tuple sorted by square. `core/industry.py` generates and applies build and manufacture actions, destroys enemy factories, and runs `advance_production` and `deploy_completed`.
- **C, winter:** `GameConfig` holds the transition table, king and factory upkeep, and validates each table row. In `core/rules.py`, `weather_outcomes(state)` lists the possible outcomes, `advance_turn` rejects impossible transitions, `_heat_king` handles freezing, and `_enter_decision` runs the automatic phase. `TerminalReason.KING_FROZEN` was added.
- Tests: `tests/test_economy.py`, `tests/test_industry.py` and `tests/test_winter.py`, plus `tests/test_core.py` from milestone 1. `tests/helpers.py` provides `make_state` (pieces, factories, inventories, weather), `play` (UCI strings or Action objects) and `legal_moves`.

## Technical Decisions

- **Coordinates:** square = `rank * 8 + file`, a1 = 0, h8 = 63; White moves toward increasing rank.
- **Immutable state:** frozen dataclasses with tuple collections. Transitions use `dataclasses.replace`, so search branches are isolated by construction. `GameConfig` mappings are `MappingProxyType`.
- **Inventories and costs** are `(gold, iron, coal)` tuples indexed by `Resource.value`. Every cost (factory, production, upkeep) is an inventory tuple, and all spending goes through `spend`, which raises rather than go negative.
- **One attack source:** territorial control and construction eligibility both reuse `attack_map`. Factories are not consulted by ray or move generation, so they never block.
- **Action union:** `Action = Move | BuildFactory | Manufacture`. `_apply_unchecked` dispatches on the type. `legal_actions` lists moves, then builds (squares in order, deploy squares sorted), then manufacture orders (factory order, then `config.production` order).
- **Economic actions and king safety:** economic actions never change the board, so they are legal exactly when the acting king is not currently in check. This is checked once instead of simulating each action; the result is equivalent.
- **Validation:** an action is legal if it is in the generated legal list. Generation is the single authority.
- **Automatic phase** (`_enter_decision`), entered from `advance_turn` and `initial_state`:
  1. Weather is applied by `advance_turn`.
  2. Income is collected using influence after the weather change.
  3. King heating is paid; if it is unaffordable, the result is `KING_FROZEN` and the phase stops immediately.
  4. Factories are processed in square order: each unfinished order pays factory upkeep in coal and ticks once, or pauses if coal is short.
  5. Completed pieces are deployed in square order.
  6. `terminal_result` runs (checkmate or stalemate, then the round limit).
- **Weather randomness** stays outside the core. `weather_outcomes(post_action_state)` returns the nonzero `(Weather, p)` pairs at round boundaries and `[]` otherwise. The caller samples or enumerates them and passes the result to `advance_turn`.
- **No `core/weather.py`:** weather parameters live in `GameConfig`, and the transition logic is two small functions in `rules.py`. A separate module was unnecessary.

## Assumptions and Specification Clarifications

- **Initial income:** the initial state runs White's automatic phase, as the spec requires. White therefore starts its first decision with (55, 35, 35): passive income, c3 iron and g3 coal, minus 1 coal for king heating. Black's first decision state is (55, 35, 35) by symmetry (f6, b6).
- **Production timing:** "Production first advances at the owner's next automatic phase", and deployment happens in the same phase as the final tick. A pawn ordered on turn T therefore appears at the start of the owner's next turn, and a knight two owner-turns later.
- **Factory coal:** every unfinished order (`remaining > 0`) costs `factory_upkeep[weather]` per tick, and factories without orders or with completed orders cost nothing. Upkeep is all-or-nothing per factory: no partial payment, and the factory pauses. Later factories in square order are still tried; with uniform upkeep they would also fail.
- **Deployment validity:** the square must be empty, land and free of enemy factories, and pawns may not deploy on either back rank. Own factories on the deployment square are allowed. Deployment is never blocked by check, even if it gives check, and it cannot expose its own king.
- **Construction:** the square must be empty, have no factory of either owner, be land, and have strictly greater friendly influence. Building on deposit squares is allowed, since the spec doesn't forbid it. The deployment square may be any adjacent on-board land square, including an occupied one or one with a factory.
- **Destruction:** only an enemy *move* landing on a factory destroys it (deployment can never land on one). There is no gold reward or refund for factories, and capturing a defending piece on a factory both captures it and destroys the factory.
- **Pawn orders** are refused when the factory's deployment square is on either back rank. Manufactured pawns never get the double step and promote normally.
- **Stalemate** means no legal actions of any kind. A player with no piece moves but an affordable factory site is not stalemated (tested).
- **King freezing** outranks checkmate and the round limit, because it ends the phase immediately.
- Weather outcomes are never rejected because of check, only because they are impossible transitions.

## Known Limitations and Technical Debt

- Castling and en passant are deferred by the spec and must be disclosed in the UI.
- Not implemented (out of scope): water, technology, procedural maps, resignation and the observation function (both belong in the milestone 4 controller), and individual piece heating.
- **Branching factor is large.** At the initial position there are 78 legal actions (20 moves and 58 factory builds). In seeded random play (10 games, 1000 plies, 30% bias toward economic actions) the mean was 65.5 and the maximum 184. Build actions (square × 8 deploy squares) dominate. Milestone 3 search will likely need action ordering or pruning of build and deploy variants. This is a measurement, not a rule change.
- **`apply_action` validates by regenerating all legal actions** (~2 ms), and `terminal_result` regenerates them again in the next automatic phase. Search should apply candidates from `legal_actions` through an unchecked path, and reuse legal action lists if profiling shows it matters.
- `is_in_check` scans every opponent attack for each candidate move, and `GameState.factory_at` is a linear scan. Both are fine at the current sizes.
- `advance_turn` cannot tell an intermediate state from a decision state; callers must alternate the two or use `step`.

## Testing and Performance

- **73 tests pass** in about 4 s, most of it the seeded smoke games. Coverage by area:
  - Economy: inventory arithmetic and non-negativity, neutral, tied and controlled deposits, per-resource yields, income only at the start of the owner's turn, capture rewards for every piece type.
  - Construction and manufacturing: valid builds and all invalid variants; invalid manufacturing (busy, enemy, unaffordable, king, back-rank pawn, nonexistent).
  - Destruction and coexistence: factories destroyed by enemy moves (with the defender captured) and not by friendly ones; factories don't block rays.
  - Production: timing, pawn and knight deployment, manufactured pawns without the double step, deployment blocked by a piece or an enemy factory and then resolved, deployment conflicts settled by square order.
  - King safety: economic actions illegal in check, economic actions preventing stalemate, deployment giving check, deployment preventing checkmate.
  - Weather: outcome table, impossible transitions, config validation, king heating per weather, freezing, freezing taking priority over checkmate, king heating before factories, coal scarcity in square order, waiting pieces costing no coal, weather creating checkmate, weather resolving check with both kings attacked.
  - Isolation and smoke: branch isolation for economic and weather branches; six seeded military and economic games; reproducibility of a seeded game.
- The milestone 1 move-generation tests now use a `legal_moves` filter. `legal_actions` correctly includes economic actions now, and none of the move assertions changed. The initial test now also asserts the 58 build actions.
- **Measured** with Python 3.12 on a laptop, seeded random play, round limit 50:
  - `legal_actions(initial)`: 1.15 ms.
  - `legal_actions` across play: mean 1.98 ms, p95 3.16 ms.
  - `apply_action` + `advance_turn` (validation, automatic phase, terminal evaluation): mean 4.23 ms, p95 6.33 ms.
  - All 10 games reached the round limit. With 30% economic bias, random play built up to 29 factories.

## Open Questions

- None blocking. If gameplay testing shows the build action count overwhelms search, the agreed rules could limit deployment choices, but that is a rule change and needs a product decision.

## Handoff

- Run tests: `.venv/bin/python -m pytest` (venv created with `python3.12 -m venv .venv` and `pip install pytest`).
- Public core API: `initial_state`, `legal_actions`, `apply_action`, `is_round_boundary`, `weather_outcomes`, `advance_turn`, `step`, `terminal_result`, `is_in_check`, `attack_map`. Agents should treat states with `result is not None` as terminal.
- Next step (milestone 3): a random legal-action agent and a greedy evaluation agent, then shallow expectiminimax with chance nodes from `weather_outcomes`. Use a cheap internal apply path, measure branching and throughput, and consider ordering or pruning for build actions.

# Frost & Foundry — Development Record

This document maintains implementation continuity across development sessions. It records significant information that cannot be readily inferred from the project specification, source code or Git history.

## Current Status

- **Reserved concurrency (10B, 2026-12-21, during the owner-reported extension to 10:00 IST):** deployed and verified; see "Milestone 10B record". The Lambda quota is 1,000 and the reservations are 20/8/3/2. The repository changes (template, deploy script, benchmark flags, docs) are on branch `milestone-10b-reserved-concurrency`, with a pull request to `main` awaiting the owner's merge. The original submission is commit `2803edb`, tagged locally `submission-2026-12-20`.
- **Pre-submission audit (10A, 2026-12-20):** done; see `RELEASE_AUDIT.md`. No secrets, no P0 findings. Owner actions pending: commit and push the audit changes, redeploy the site so the React licence notices are served, put the AI-tool list in the writeup. Licence: the owner decided on none (all rights reserved).
- **Current milestone:** 9B (maps, technology tree, scarcity experiments) is complete and deployed; see "Milestone 9B record". The release before it is milestone 9A (`41e936e`, tagged locally `release-9a-stable`), which is the rollback checkpoint.
- **Deployment:** https://dq5zk8dlcb0yl.cloudfront.net in ap-south-1 (stacks `frost-foundry` and `frost-foundry-edge`).
- **Repository:** milestones 1–9B are merged into `main` on GitHub (still private). `CLAUDE_CODE_PROMPT.md` is a local-only file: it was tracked from the first commit until the 9B cleanup, which removed it and added it to `.gitignore`. Its first version remains in the Git history. The repository guide is at the top of `README.md`, and `benchmarks/README.md` maps each script to its experiments.
- **Rules:** new games use ruleset `tech-tree-1` (the winter economy of milestone 7 plus the two-tier technology tree). `winter-economy-1` and `legacy-m6` stay registered with unchanged fingerprints for stored games and historical benchmarks.
- **Economy:** unchanged by 9B. E15's pre-registered screen adopted no scarcer configuration (see EXPERIMENTS.md).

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

### Milestone 3 — Boreas (done)

- **A, factory cap:** `GameConfig.max_factories_per_player = 2` (`None` means unlimited; the value is validated). `build_actions` returns nothing at the cap, so generation and validation share one rule. Destroyed factories free capacity. Manufacturing is unaffected.
- **B, evaluation and baselines:** `engine/evaluation.py` (`evaluate`, `EvalWeights`, `PIECE_VALUES`) and `engine/agents.py` (`RandomAgent`, `GreedyAgent`, `BoreasAgent`, each with `choose(state)` and `last_info`).
- **C, faster transitions** (`core`):
  - `movement.may_reach` is a conservative pre-filter inside `is_attacked`.
  - `rules._has_legal_action` lets `terminal_result` stop at the first legal action.
  - `rules.apply_trusted_action` is the internal path for generated actions.
- **D, search:** `engine/search.py` has `search(state, SearchConfig) -> SearchResult`: iterative-deepening expectiminimax with selective ordering.
- **E, benchmarks and records:**
  - `benchmarks/match.py` is the CLI harness for paired seeds.
  - `benchmarks/search_budget.py`, `benchmarks/transitions.py` and `benchmarks/factory_cap.py` are the measurement scripts.
  - `benchmarks/records.py` handles run metadata and result files that are never overwritten.
  - `EXPERIMENTS.md` records every run.

### Milestone 4 — Browser Game and API (done)

- **`api/controller.py`** (framework-free session layer):
  - `Game` holds the true `GameState`, a controller-owned `Random(seed)` used only for weather, the agent, a revision counter, history and a non-blocking lock.
  - `GameRegistry` is in memory and capped at 200 games, evicting the oldest.
  - `submit_human_action`, `play_ai_turn` and `resign` all run `_guard` (game over, then stale revision, then wrong side) and `_commit`: `apply_action`, then weather sampled only if `weather_outcomes(after)` is non-empty, then `advance_turn`.
  - History events are derived by diffing real states before and after: weather change, turn-start inventory delta, deployments, paused production, destroyed factories, frozen king.
- **`api/serialize.py`:** `snapshot(game)` is the observation boundary. It exposes the board, factories with orders, deposits and their controller, influence, inventories and income, current weather and the transition row as a forecast, legal actions (only on the human's turn), Boreas stats, history and the rule config. RNG state and future weather are never serialized.
- **`api/app.py`** (FastAPI):
  - `GET /api/presets`
  - `POST /api/games` `{seed?, human: white|black, ai: preset}`
  - `GET /api/games/{id}`
  - `POST /api/games/{id}/actions` `{revision, action}`, where `action` is a discriminated union on `type`: `move {from,to,promotion?}`, `build {square,deploy}`, `manufacture {factory,piece}`
  - `POST /api/games/{id}/ai-move` `{revision}`
  - `POST /api/games/{id}/resign` `{revision}`
  - Errors are `{"detail": {"code", "message"}}`: 404 not_found; 422 malformed or illegal; 409 stale, not_your_turn, game_over or busy.
  - Endpoints are sync `def`, so FastAPI runs them in its threadpool and a 1 s search never blocks the event loop.
  - `frontend/dist` is served at `/` when present, so production is a single origin.
- **AI presets:** `boreas-1s` (default, stochastic weather model), `boreas-0.5s`, `boreas-2s`, `greedy`. Clients choose a preset name only; search settings are not client-controlled.
- **`frontend/`** (Vite + React 19 + TypeScript):
  - `Board.tsx`: board, deposits, factories with production pips, influence overlay, flipped for Black.
  - `Panels.tsx`: weather band and forecast, ledgers, action modes, Boreas readout, history, result, new-game form, rules.
  - `App.tsx`: state, mode click handlers, the automatic AI turn when `awaiting === "ai"` (guarded per revision against StrictMode double effects), and the game id kept in `localStorage` for reloads.
  - The dev server proxies `/api` to port 8000.
- **Tests:** `tests/test_api.py` (15 tests).

### Milestone 5 — Visual identity, atmosphere and game recording (done)

- **Notation (`api/notation.py`):** FFN-1 tokens are built from the actual transition. The inputs are the state before the action, the state after it, the realized weather and the next decision state:
  - `action_token` handles SAN moves, using `legal_actions(before)` for disambiguation, plus `F@sq>dep` builds and `F@sq:X` orders.
  - `check_marker` evaluates the next decision state.
  - `transition_events` produces structured events with `phase` set to `action`, `round` or `turn_start`, plus a `token` and `text`.
  - The README documents the convention.
- **Records (`api/record.py`):** `game_record(game)` builds the JSON record, and `record_text(record)` builds the FFN text from that same JSON. They are served at `GET /api/games/{id}/record` and `/record.txt`.
- **Controller:** `_commit` now stores one structured entry per ply:
  - Fields: ply, round, player, actor, action dict, description, notation, check and checkmate flags, events, and `engine` statistics on AI plies.
  - `Game` gains `start` (the initial state) and `created`.
  - `ENGINE_SETTINGS` records each preset's engine, budget and weather model, and `make_agent` uses it.
  - Removed: the placeholder "Game started" entry and the "Resigns" history entry. Resignation appears only in the result.
- **Frontend:**
  - `pieces.tsx`: SVG piece set, coloured by CSS custom properties.
  - `Weather.tsx`: canvas snow, a cold tint, frost at the screen edges and frost ferns in blizzards.
  - `Board.tsx`: board frame, factory icon with chimney, deployment-square markers, smoke puffs.
  - `Panels.tsx`: weather-change headline with "(was …)" values, chronological notation record with copy and download.
  - `App.tsx`: a single `receive()` path that diffs plies to trigger one-off effects.
- **Tests:** `tests/test_notation.py` (11 tests) and `tests/test_record.py` (5 tests). The history assertions in `tests/test_api.py` now check the structured fields.

### Milestone 4B — Gameplay expansion and product polish (done)

All six checkpoints are implemented; nothing in the prompt was skipped.
- **A. Full-viewport layout (`index.css`, `App.tsx`):**
  - On desktop (at least 1101×600) the app is exactly the viewport height. The side columns scroll independently, the history list fills the remaining height, and the page itself never scrolls.
  - The board stays square and scales with the centre column through container queries (`--sq` from `min(100cqw, 100cqh)`).
  - Phones stack board, then actions, then ledgers.
  - An optional "Full screen" button uses the Fullscreen API.
- **B. Usability:**
  - The last move is highlighted, and a king in check is marked.
  - Each ledger shows captured pieces and the material balance, plus the turn-start and last-action resource changes (`action_delta`, recorded per ply by the controller).
  - Each ledger also lists factories with their deployment squares and status, and warns about coal: a frozen king next turn, production pausing, or low stock (`derive.ts: coalOutlook`).
  - Tooltips (`Tip.tsx`) explain resources, weather, technologies and factories.
  - Production orders and research show why they are unavailable.
  - Also added: a board flip, a five-step quick-start guide (dismissible and remembered), and a warning in the new-game dialog before abandoning a game.
- **C. Technology tree:**
  - Rules: `Technology` and `research_cost` live in `core/config.py`, ownership in `GameState.technologies`, the `Research` action in `core/state.py`, and the effects in `core/technology.py` and `core/movement.py`.
  - Engine: `technology_value` in `engine/evaluation.py` and research ordering in `engine/search.py`.
  - API and notation: `T:XX` tokens, FFN-2 notation, record version 2.
  - Frontend: the Research panel.
- **D. Sound (`sound.ts`, `SoundControls.tsx`):**
  - Web Audio synthesis only, with no audio files.
  - The audio context is created on the first pointer or key press.
  - Cues come only from plies that are new to the same game, through the same `receive()` path as smoke and weather effects.
  - Optional wind follows the weather.
  - Mute, volume and wind settings persist in `localStorage`.
  - Wind is off by default under reduced motion.
- **E. Game modes:**
  - Three modes: `versus` (default), `local` (two humans on one device) and `spectate` (engine against engine).
  - `Game.seats` maps each colour to an AI preset or `None` for a human. Each AI seat has its own agent.
  - One controller, simulation, weather RNG, revision check and per-game lock serve all modes.
  - The spectator controls have Play/Pause, a single step and a 0–3 s delay between actions.
- **F. Engine laboratory (`api/lab.py`, `Lab.tsx`):**
  - Five sections: factory-cap branching, simulation optimizations before and after, depth per budget, the weather-model ablation, and agent matches.
  - Every number is computed at request time from `benchmarks/results/*.json`.
  - Each section links its raw files, and pre-technology runs are labelled as such.
- **Tests:** new `tests/test_technology.py` (19), `tests/test_modes.py` (6) and `tests/test_lab.py` (3). Existing count assertions were updated for the research actions now legal at the start.

### Milestone 6 — Boreas strength, economic balance and experimental validation (done, uncommitted)

- **A. Baseline and trajectories:**
  - `engine/presets.BASELINE` reproduces the engine at `f8cdd99` exactly; 20 recorded decisions in `tests/data/boreas_baseline_f8cdd99.json` guard it.
  - `benchmarks/trajectory.py` records per-decision and per-phase data through an observe-only `trace` argument on `advance_turn` and `initial_state`, reconciles every resource flow, and keeps full trajectories for the first `--keep` games.
  - Analysis scripts: `benchmarks/analyze_trajectories.py` aggregates by colour and stage, `benchmarks/compare.py` gives head-to-head summaries with a seed bootstrap, and `benchmarks/coal_flow.py` gives analytic coal flows.
- **Coal (E7):** no change adopted; the defaults stay. The recommendation for approval is in `EXPERIMENTS.md` E7.
- **B. Engine:**
  - New `SearchConfig` options, all off in `BASELINE`:
    - `weather_model="hybrid"` with `weather_horizon`
    - `ordering="tactical"`, with `tactical_extra` and `economic_slots`
    - `quiescence` and `quiescence_width`
    - `stop_on_forced`
  - New `EvalWeights` terms: pieces en prise (separately for the side to move and the side waiting), mobility, undeveloped minor pieces, deployment-square safety, and a coal runway that replaces the square-root coal term.
  - `IMPROVED` = improved weights, tactical ordering, and no early stop on apparently forced results. The capture extension is the optional `boreas-q`, because it did worse in the tuning check.
  - Exact optimization: territorial income computes influence only on deposit squares.
- **C. Experiments:** E6–E10 in `EXPERIMENTS.md`.
- **D. Difficulties:** Recruit, Commander (default), General and Marshal at 0.5, 1, 2 and 3 s. All of them run `engine/presets.DIFFICULTY_ENGINE`, which is `IMPROVED` with the `persist` weather model, chosen by the rule in `EXPERIMENTS.md` E9.
  - Server-owned in `api/controller.DIFFICULTIES`; `GET /api/presets` lists them weakest first.
  - The old ids `boreas-0.5s`, `boreas-1s` and `boreas-2s` map to Recruit, Commander and General. `greedy` is no longer offered by the API.
  - At most `MAX_CONCURRENT_SEARCHES = 4` searches run at once across all games. A request waits up to 10 s for a slot, then gets `409 busy`. The per-game lock still refuses overlapping requests for one game.
- **E. Lab:** new sections "Strengthening Boreas" (E8–E10) and "Is coal a real constraint?" (E7), computed from the result files at request time.

### Milestone 7 — The winter economy (done, uncommitted)

- **Rules (`ruleset="winter-economy-1"`, `DEFAULT_CONFIG`):** 25 starting and 1 passive coal, king upkeep 2/3/4, movement costs by piece and weather (`GameConfig.movement_cost`), and king cold exposure with `exposure_threshold=3`. `LEGACY_CONFIG` reproduces milestone 6 exactly (threshold 1, free moves).
- **One authority:** `core.economy.movement_cost(state, move)` prices a move; `core/rules.py` filters unaffordable moves out of legal actions, charges exactly once in `_apply_move`, and exposes `unaffordable_moves(state)` for the UI. `_heat_king` returns whether it paid; an unpaid turn skips `advance_production` but still deploys finished pieces. Freezing is checked before every other terminal condition.
- **Engine:** `IMPROVED` = `IMPROVED_M6` + `WINTER_WEIGHTS` (nonlinear cold-level penalty, chance of unpaid heating, movement in the coal runway, stranded-piece penalty) + `fuel_aware` ordering, which never drops captures, promotions, checks or any evasion. `ENGINE_VERSION = "boreas-m7"`. `BASELINE` and its golden decisions run under `LEGACY_CONFIG`, unchanged.
- **API, records, UI:** snapshots carry `movement_cost`, legal moves' `coal`, `unaffordable_moves`, per-player `exposure`, `heating_now` and `heating_outlook`. Records are version 3 / FFN-3 with `fuel` and `exposure` events and the full config. The UI shows the exposure meter, heating and freezing warnings, per-piece move costs in the weather band, the selected piece's cost badge, dashed unclickable "needs coal" squares, and the engine's coal use in its readout.
- **Experiments:** E11 in `EXPERIMENTS.md`; lab section "The winter economy".

### Milestone 8A — Cloud requirements and capacity estimation (done, uncommitted)

- **Documents:**
  - [`docs/cloud/REQUIREMENTS.md`](docs/cloud/REQUIREMENTS.md): FR-01 to FR-55 and NFR-01 to NFR-61, with priority, status, acceptance criteria and gaps; invariants against targets; architecturally significant requirements and their tensions; the proposed retention policy; open questions.
  - [`docs/cloud/CAPACITY.md`](docs/cloud/CAPACITY.md): measurements, the capacity model, bottlenecks and limitations.
- **Measurement scripts (scratch, benchmark-only):**
  - `benchmarks/cloud_capacity.py`: sizes, assets, isolated search, thread against process-pool contention, and the live API over loopback.
  - `benchmarks/capacity_model.py`: scenario arithmetic over the measured files.
  - Tests in `tests/test_cloud_capacity.py`.
- **Unchanged:** no gameplay, engine or API change.
- **Frontend follow-up** (owner request, same session):
  - Kings show their cold exposure on the board: a blue glow and rime at Cold, frost climbing the sides with icicles at Critical, and a block of ice at Frozen. The level comes from the server snapshot.
  - Move review: ← and → step through earlier positions, and Esc or "Back to game" returns. `GET /api/games/{id}/positions` rebuilds every position by replaying the recorded actions and drawn weather from the start state, so nothing new is stored and nothing hidden is revealed. The board is read-only while reviewing; reviewed positions show pieces, factories, weather and king frost, but not check highlights. Each review fetch replays the whole game (about 0.7 s at 200 plies, E12), and it's refetched only when the game has moved on.
  - "No castling, no en passant" is now a quick-start step, a "Differences from chess" notice at the top of the rules, and part of the king and pawn move hints.

### Milestone 8B/8C — AWS deployment (deployed 2026-12-20, uncommitted)

- **Live:** https://dq5zk8dlcb0yl.cloudfront.net, in ap-south-1. Stacks: `frost-foundry` (backend, SAM) and `frost-foundry-edge` (CloudFront). SAM also created its artifact stack, `aws-sam-cli-managed-default`. The $10/month budget alert goes to the owner's address.
- **Design:** [`docs/cloud/ARCHITECTURE.md`](docs/cloud/ARCHITECTURE.md) (components, flows, failure modes, security, costs, traceability) and [`docs/cloud/DESIGN.md`](docs/cloud/DESIGN.md) (codec, data model, commit, admission, archive and expiry protocols, operations).
- **Code:**
  - `cloud/`:
    - `codec.py`: versioned JSON session codec;
    - `store.py`: DynamoDB and in-memory stores with identical conditions;
    - `archive.py`: S3 write-once archive;
    - `service.py`: the request logic for all routes, admission, archive and sweep;
    - `handlers.py`: the Lambda entry points.
  - Templates: `cloud/template.yaml` and `cloud/edge.yaml`. Scripts: `cloud/build.sh` and `cloud/deploy.sh`.
  - Tests: `tests/test_cloud_service.py`. The cloud benchmark is `benchmarks/cloud_e2e.py`.
- **Shared code paths:**
  - `api/controller.py` now exposes the search as `choose_ai_action(state, preset)` and `apply_ai_action`, used by both the local server and the AI functions.
  - `play_ai_turn` takes the route's mode, and the local API gained `POST /api/games/{id}/spectate-move`. `ai-move` now serves versus games only.
- **Frontend:**
  - The session key is kept in `localStorage['frost-foundry-sessions']` and sent as `Authorization: Bearer`.
  - Every mutation carries a request id, reused on one automatic retry after a network error.
  - `busy` and `paced` responses are retried after `Retry-After`; busy retries are bounded at 12.
  - Spectate uses its own route. The pace slider starts at the server's minimum pause.
  - The weather-seed field is hidden when the server always draws the seed.
  - A game that can't be restored, including old local sessions without a key, shows "could not be reopened" and the new-game dialog. Nothing is migrated automatically.

- **Production shadows** (owner request, after milestone 8):
  - A factory order shows as a translucent piece on its deployment square, with the production turns left (✓ when ready).
  - Several factories may share a deployment square: the rules allow it, and pieces deploy in factory-square order while the others wait. The shadow shows the next piece; the tooltip and screen-reader label list every queued order.
  - When both sides feed one square, both markers and both shadows show side by side, white on the left. While a piece occupies the square, the queued pieces shrink to its lower corners instead of hiding.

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
- **Evaluation** (`engine/evaluation.py`):
  - It is antisymmetric: each side's score is computed, then the difference is taken.
  - Terminal states score ±100,000 (0 for a draw), and the search adjusts by ply so faster wins and slower losses are preferred. Sampled nonterminal scores stay below 1 % of that (tested).
  - Both attack maps are computed once and shared by king-zone pressure, deposit control and heating risk.
  - Diminishing returns use √ for each reserve resource and √ for factory count.
  - Production orders are valued at 0.8 × piece value × 0.85^remaining ticks.
  - To avoid double-counting coal, it is valued only through its reserve term and the heating-risk penalty. That penalty is 40 × the probability that the next king heating is unaffordable, given coal plus expected coal income (passive and controlled coal deposits) and the possible next weather. The weather depends on whether a round boundary falls before that player's next phase.
  - The weights are first guesses, untuned.
- **Trusted transitions:** `apply_trusted_action` skips only the legality re-check. It shares `_apply_unchecked`, `advance_turn`, the automatic phase and terminal logic, so there is no duplicate simulator. External actions (the harness, and later the API) still go through `apply_action`. Equivalence and the pre-filter are tested against brute force.
- **Search** (`engine/search.py`):
  - Depth counts player actions. A chance node after every action enumerates `weather_outcomes` (one deterministic successor when it isn't a round boundary).
  - Alpha-beta runs at decision nodes. The window passes through deterministic successors, while each outcome of a real chance node gets a full window, so expectations are exact. This is verified against a brute-force reference.
  - Iterative deepening puts the previous best move first.
  - A deadline or node budget raises an internal timeout, checked at every node, during ordering and per chance outcome. Unfinished iterations are discarded; the result comes from the last completed depth, or else the first ordered (or first legal) action, flagged `fallback`.
  - `max_nodes` with `time_budget_s=None` gives reproducible fixed-work search.
  - Deepening stops early once |value| ≥ win/2.
- **Selective expansion** (search only, never rules):
  - Cheap scoring without transitions. Captures are ranked by most valuable victim, least valuable attacker; then promotions; then direct checks (checked by moving the piece only for moves geometrically able to reach the king). Moves to attacked squares are penalized, and escaping an attack, deposit proximity and centrality get bonuses.
  - Manufacturing is favoured, and construction is ranked by influence margin, nearby deposits and forward deployment. Both are penalized when coal is scarce.
  - At most `build_sites` sites × `deploy_variants` deployment squares are kept, then the top `root_width` / `inner_width` actions.
  - In check, every legal action is kept. `selective=False` gives full-width search for correctness tests.
- **Weather ablation:** `weather_model="persist"` assumes the current weather continues. That transition always has nonzero probability in the default table, so the core validates it normally; `search` rejects configs where it doesn't. Real games still sample weather from the harness RNG.
- **Benchmarks:** paired seeds with colours swapped. Weather comes from `Random(seed)`, separate from the agent RNGs (white `2*seed`, black `2*seed+1`). The harness validates every agent action with `apply_action`.
- **No `core/weather.py`:** weather parameters live in `GameConfig`, and the transition logic is two small functions in `rules.py`. A separate module was unnecessary.

### Milestone 4 decisions

- **Weather RNG lives in the controller** and is consumed only after a valid Black action. Rejected requests (malformed, illegal, stale, out of turn, busy) never touch state, revision, history or RNG; tests assert this with `getstate()`.
- **The client drives the AI turn** with a separate `ai-move` request instead of the server chaining it. The human's move appears immediately, the "thinking" state is honest, and each request stays bounded at about the budget. A revision guard makes repeated triggers harmless.
- **Optimistic concurrency** through `revision`, plus a non-blocking per-game lock that returns 409 `busy`. Two tabs cannot double-apply an action.
- **Promotion is part of the move action.** The UI shows a picker when several legal moves share a from/to pair.
- **The board uses Unicode chess glyphs** (with U+FE0E for text presentation) instead of image assets: no licensing question and no extra requests.
- **Seeds:** an explicit seed makes the weather sequence reproducible for given actions. Boreas's wall-clock search is not reproducible (EXPERIMENTS.md E3), so whole games are not.

### Milestone 5 decisions

- **Notation lives in the API layer, not the frontend or the core.** It reads core states but adds no rules. The browser only displays server strings, so there is one source of truth.
- **Check markers are evaluated at the next decision point**, not immediately after the move. Weather and turn-start deployment can create or remove a check, and the core only judges checkmate at decision points. A marker that mirrors terminal evaluation cannot contradict the result. This is documented as a deliberate departure from SAN.
- **Unchanged weather is omitted from the text but kept in JSON.** Each round's realized weather is listed in `record.weather` and in the ply events.
- **Fix: the weather seed is now hidden until the game ends**, in both the snapshot and the record. Milestone 4 exposed `seed` in every snapshot, and the seed alone reproduces every future weather draw. Exposing it contradicted the rule against revealing unrevealed weather.
- **One-off effects come from authoritative plies.** Smoke and weather announcements fire only for plies that are new relative to the previous snapshot of the same game. A reload, a new game or an unrelated refresh never replays them, and AI builds animate exactly like human ones.
- **Cosmetic weather never covers the board or the controls.** The snow canvas and frost sit under the board column and the header, but above the background and side panels. Snow density ramps toward a target, so a freeze fills in from the top and a thaw lets flakes fall away. Under reduced motion the canvas stays empty, transitions are instant, and smoke becomes a short fade.
- **The announcement does not shift the layout on desktop.** It reuses the band's spare forecast space and annotates the existing effect lines. On phones the stacked band grows by one line.
- **Hand-drawn SVG pieces** keep the conventional silhouettes (plinth, collar, rivets, seams) with no external assets or licences. White pieces are enamel with steel rivets; black pieces are blackened iron with pale outlines and amber rivets, so they stay readable on both square colours and under every weather tint.
- **No new dependencies.** Textures are inline SVG noise; animations use CSS and one `requestAnimationFrame` loop.

### Milestone 4B decisions

- **Research legality is checked on the resulting state** (`_safe_research`), not with the economic-action "not in check" shortcut. The prompt asked for this. Research moves no piece, so in practice it is legal only when the researcher is not in check. Research can still give check (Mechanized Rooks or Mobile Cavalry can extend an existing piece's attack), and the notation marks that check.
- **Technology effects reuse the attack machinery.** The extra rook and knight steps are added in `piece_attacks`, so legal moves, captures, check detection, influence, deposit income and construction eligibility all change together. `may_reach` stays a valid conservative over-approximation: every new step is a one-square step, and the exhaustive test across all three weathers confirms it.
- **The upkeep reduction never goes below 1** unless the base is 0: `max(min(base, 1), base - 1)`. Efficient Furnaces and Royal Insulation therefore matter in Snowfall and Blizzard but not in Clear (base 1).
- **Winter Logistics** adds 1 to the weather's slide range, capped at the largest configured range (7). It has no effect in Clear.
- **Boreas values technologies modestly:**
  - Mechanized Rooks and Mobile Cavalry: 0.2 per owned rook or knight.
  - Efficient Furnaces: 0.1 plus 0.15 per factory.
  - Winter Logistics: 0.08 per slider.
  - Royal Insulation: 0.4.
  - Research that gives check gets the same +50 ordering bonus as checking moves; without it, a mating research was pruned at the root. These weights are untuned.
- **Seats replace the single `human` field.** `Game.human` is now derived: the human's side against an AI, otherwise White. It stays in the snapshot for compatibility, and the frontend uses it as the default bottom side.
  - Against an AI, only the human resigns. Between two humans, the side to move resigns. A spectated game cannot be resigned.
  - The versus agent keeps the game seed, so earlier games stay reproducible. Spectated engines get the seed and the seed + 1.
- **Spectating is client-paced but cannot overlap.** The client sends at most one `/ai-move` per revision, and each request waits for the previous answer.
  - Responses for any game other than the one on screen are ignored (`activeId`).
  - Spectating starts paused. It pauses on errors, on a new game and on opening the lab.
  - The server still rejects concurrent searches with `busy` (409).
- **Sound levels are set for laptop and phone speakers.** The first version peaked at only −21 dBFS for a move, and most of that energy was a 90–150 Hz thump that small speakers barely reproduce, so the user heard nothing.
  - Knocks now sit above 260 Hz with a harmonic.
  - Effects are about 9.5 dB louder, behind a compressor that acts as a limiter.
  - Measured at the limiter output: a move now peaks at −11 dBFS and the test sound at −2 dBFS.
  - The sound panel has a "Play test sound" button and says when the browser is holding audio back.
  - Not verified by ear, because the test browser is headless.
- **No `beforeunload` prompt.** Reloading resumes the stored game. Abandonment happens only through New game, which now warns first, or Resign, which asks for confirmation.
- **The lab serves only an allowlist of evidence files** (`api/lab.EVIDENCE`), so the endpoint cannot read arbitrary paths. E0 has no raw file and is not shown.
- **Chart colours:** the default categorical slots (blue, orange, aqua) passed the palette validator on the panel colour `#1b1f23`. The "before" series is neutral grey, and the depth table uses a single-hue ramp. Values are printed on the marks, and tooltips give exact figures.

### Milestone 6 decisions

- **Hybrid weather model:**
  - Each path counts the round boundaries it has crossed; it doesn't count search depth.
  - Outcomes are enumerated at the first `weather_horizon` boundaries. After that, the then-current hypothetical weather persists: the weather on that path, not the root's.
  - With horizon 0 the hybrid model is identical to `persist`; with a horizon at least the depth, it is identical to `stochastic`. Tests compare whole search results to confirm both.
  - Any model that persists weather (persist, hybrid, or the capture extension) refuses a transition table without self-transitions instead of silently inventing one.
  - Chance nodes keep full windows for each outcome, so expectations are exact.
- **Early stop:** the baseline stopped deepening once `|value| >= win/2`. Selective search does not prove a forced result, so `IMPROVED` keeps deepening. Nothing in the UI or API calls such a value a guaranteed mate.
- **Tactical ordering:** it starts from the baseline order (including its build-site limits). It adds a cheap exchange estimate and always keeps safe captures, promotions, checks and moves that rescue a piece en prise, up to 4 beyond the width. Economic and research actions fill at most 3 of the width. The baseline ranked them above every quiet move, which crowded out defensive moves; a regression test that failed this way is now `test_stops_a_back_rank_mate_threat`.
- **Coal in the evaluation:** coal counts linearly up to 6 turns of worst-case need (heating plus running factories), then barely. A penalty grows as the expected runway falls under 10 turns. Both use the authoritative upkeep functions.
- **Fixed-work budgets** count capture-extension nodes, so `max_nodes` bounds total work for every variant.
- **Difficulties use `persist`.** The pre-declared rule chose it because it scored 0.66 against stochastic at equal time, against 0.50 and 0.53 for the hybrids. This departs from the README's "initial candidate" of explicit chance nodes, so the change is recorded here and in the README. Reverting is one line: `DIFFICULTY_ENGINE` in `engine/presets.py`. The readout then shows weather branches again.
- **Difficulties differ only in thinking time.** Search width and weights are the same at every level, so a stronger level always looks at least as deep on the same machine.
- **API tests:** they run quickly through an opt-in `fast_ai` fixture (`tests/conftest.py`). It swaps the engine behind the real preset ids for the greedy agent. Real Boreas still runs through the API in `test_boreas_response_reports_search_statistics`, and the preset wiring is checked directly.

### Milestone 7 decisions

- **Attacks never depend on coal.** Attack maps, influence, check detection and the attacker pre-filter are untouched; only legal-move generation filters by affordability. So an unfuelled piece still gives check and defends, and a player whose only answers to check are unaffordable is checkmated.
- **Exposure is net, not consecutive.** Each paid heating warms one level, so "three unheated turns in a row" is wrong wording; the UI and notation say "cold exposure reached N".
- **Heating outlook is computed on the server** (`api/serialize.heating_outlook`) from the authoritative upkeep and transition table; the browser only displays it. For Black while White acts, it uses the current weather row, since the round has not ended.
- **The engine's cold penalty is level-based** (0 / 2 / 8 pawns for Warm / Cold / Critical) plus the probability of an unpaid next heating times the next step's increment, so it only bites near the threshold and vanishes under `LEGACY_CONFIG`.
- **Candidate retained by product decision.** E11's rule adopted nothing; the product owner then chose to keep the candidate (2026-12-20). The experiment did not adopt it; the decision did.
- **Self-play duplication.** Colour-swapped self-play games are identical, so E7 and E11 self-play rows hold 20 distinct games; `benchmarks/economy_screen.py` verifies this (ignoring wall-clock latency fields) and reports it.

### Milestone 8A decisions

- **Durable size measured with a scratch representation.** No persistence codec exists, so sizes come from `to_jsonable` output, labelled as scratch. Production persistence is deliberately not implemented.
- **Two durability facts verified, and they change what a store must hold:**
  - The weather RNG can be restored from seed plus draw count. The 6.7 KB `getstate()` need not be stored.
  - The action log, with drawn weather, replays to the exact state.
- **`GameState` cannot be pickled** (mappingproxy in `GameConfig`). Any multi-process or stored design needs a codec or replay; the process pool in the benchmark sends position indices for this reason.
- **Thread and process comparison is a scratch benchmark.** The API still runs searches on request threads; nothing was changed in production code.
- **Capacity scenarios are hypothetical.** Their assumptions are listed in `benchmarks/capacity_model.ASSUME` and CAPACITY §4.2, so they can be changed and rerun (`python -m benchmarks.capacity_model --save`).

### Milestone 8B/8C decisions

- **Two stacks.** CloudFront takes minutes to create, and new accounts can be blocked from it. Keeping it separate means the backend and data never roll back because of the edge. The edge stack takes the API domain and origin secret as parameters.
- **Origin protection without extra services:** a secret `X-Origin-Verify` header is checked in the functions. The value is the backend stack's id: not in the repository or client, but readable by account principals. WAF was not added: it costs money, and route throttles plus admission cover the abuse requirements.
- **Session RNG stored as the full Mersenne Twister state** (3.4 KB packed), not seed plus draw count. The E12 finding that seed plus count works stays true, but the full state doesn't depend on how many draws a weather sample consumes.
- **Seeds are always server-chosen in the cloud.** A client seed would reveal future weather (NFR-35), so the cloud ignores it and the UI hides the field. The local server still accepts seeds for experiments.
- **Fixed lease slots instead of a counter.** Each slot is one item, claimed with a conditional update, recovered when its lease expires, and released in the commit transaction (fencing). A crashed holder therefore can't leak capacity, and a late result can't commit.
- **Leases outlive the function.** The lease is the budget plus 20 s, longer than the 15 s timeout, so a lease only expires when its holder is dead.
- **Archive marking in the terminal commit.** The sweep, not a queue, does the recovery: one scheduled function every 10 minutes is the smallest mechanism that recovers without a player returning.
- **History rows stay after archiving.** Records of finished games keep downloading from DynamoDB; the S3 archive is the permanent copy. Finished games are never expired.
- **Expiry uses a marker, not TTL.** Correctness never depends on TTL timing. TTL removes only the abuse counters.
- **Arm64 and memory:** the AI functions get 1,769 MB, one vCPU by AWS documentation; more memory would not help single-threaded search. Gameplay gets 1,024 MB: replay and record routes are CPU-bound for long games.
- **No reserved or provisioned concurrency at quota 10.** AWS keeps 100 executions unreserved, so reservations are impossible until the quota is at least 110. The admission slots (2 + 1) are the real limit. The limits are best-effort, not hard isolation, and this is disclosed.
- **Lab served from a summary precomputed at build time** (`cloud/lab.json` inside the package), together with the 49 allowlisted evidence files. The functions never read `benchmarks/`.

### Milestone 9A decisions (online duels)

- **Same functions, two routes.** `POST /api/games/{id}/join` and `GET /api/games/{id}/status` run on the existing Gameplay function. No new stack, table or function, and online games never reach the engine routes (`wrong_mode`).
- **Seat keys, not accounts.** The host's key is the existing `token` digest. The guest's digest goes in `guest_digest`; the host's colour is in `host_seat`. The acting colour always comes from whichever key matched, never from the request body. Responses never contain keys or digests; the game document carries only `"online": true`.
- **The guest proposes its own key.** The browser generates 256 random bits and stores them before sending the join, so a retry after a lost response succeeds. A repeat succeeds only with the same key digest.
- **Creation retries are not idempotent.** A lost create response leaves an unjoined game that expires after 7 days.
- **Invitation:** 256 random bits, stored as a digest, valid once for 24 h. It is redeemed with one conditional `UpdateItem` (invite digest matches, not expired, no guest yet, game active, not expiring). It travels in the URL fragment (`#join=<id>.<invite>`), which browsers do not send to servers. The page removes it from the address bar at once and posts it in the request body.
- **Joins can't be overwritten.** Every commit is also conditional on `seats_v` (absent in older items, so existing games are unaffected). A commit loaded before a join fails as stale instead of erasing the guest's seat; a test covers this.
- **The status route reads only the state item** and never touches `updated`, so polling can't keep an abandoned game alive past the 7-day expiry.
- **Polling:** 2.5 s while waiting for the opponent; 10 s on your own turn (to notice a resignation); 20 s in a hidden tab; immediately when the tab becomes visible. Up to 0.4 s random jitter, exponential backoff capped at 30 s, and only one request at a time. The full snapshot is fetched only when the revision or join state changes, and responses older than the current revision are ignored.
- **Throttles:** join is limited to 1 rps (burst 5) plus 30 attempts per hour per address; status to 30 rps (burst 60).
- **Browser storage:** sessions are keyed `id#seat`, so one browser can hold both seats, and other modes' keys are never overwritten. A host's invitation is kept until the guest joins.
- **Abandonment (added after the first deploy, at the owner's request).** Previously, if one player left, the other waited forever.
  - Each seat's poll records `seen_<colour>` on the state item: a separate `UpdateItem`, at most once every 15 s, never changing `rev` or `updated`.
  - If the side to move has neither polled nor moved for 120 s, the waiting seat may claim the game. This is action `claim_abandonment` on the existing actions route, so there's no new route or infrastructure. Result reason: `abandonment` ("White left the game").
  - Open tabs, even hidden ones (20 s polls), count as present. A closed tab, or a phone that stops running the page, does not; a player who locks their phone for 2 minutes on their turn can lose this way.
  - Commits copy presence forward from the loaded item, so a presence write that lands between load and commit is lost. That makes the player look silent for at most one extra poll interval, harmless against a 120 s limit.
- **Pasted invitation links:** pasting a link into a tab already showing the site changes only the fragment, which doesn't reload the page. The app now reloads on such a change, so the join dialog appears (found in the live browser test).

### Milestone 9B decisions (maps, technology tree)

- **New ruleset instead of an in-place change.** `tech-tree-1` is now `DEFAULT_CONFIG`. `WINTER_ECONOMY_1` and `LEGACY_CONFIG` are defined explicitly with the five original technologies and no prerequisites, and a test pins their fingerprints (`sha256:99907262d72cf488`, `sha256:c6459b5b869dd0b1`).
  - The public rules document adds a `requires` key only to entries that have a prerequisite, so the older rulesets' documents, and therefore their fingerprints, are byte-identical.
  - Stored games decode under their own rules and never offer the new technologies.
- **Technology identifiers:** tier I keeps the original ids (`mechanized_rooks`…). Tier II ids end in `_2` (`mechanized_rooks_2`…), and Fuel Efficiency is `fuel_efficiency` / `fuel_efficiency_2`. FFN tokens are now an explicit table (`MR`…`RI`, `FE`, plus `MR2`…`FE2`) instead of name initials, so tier names can't collide. The notation version stays FFN-3, since only the token set grows.
- **Prerequisites** are a small declarative mapping, `GameConfig.research_prerequisites` (tier II → tier I), validated at config construction. `research_actions` offers a technology only when it isn't owned, its prerequisite is owned, and it's affordable; king safety is checked as for every action.
- **Tier II semantics:**
  - Rooks II: diagonal rays of length 2. Cavalry II: orthogonal rays of length 2 plus the ordinary jumping L-moves.
  - Both use the shared ray code, so a piece on the first square blocks the second, friendly destinations are defended but can't be entered, and enemy pieces can be captured.
  - They are fixed at 2 squares (`SHORT_RANGE`) in every weather; Winter Logistics never extends them.
  - Logistics II adds 2 to the winter range, capped at the clear range. Furnaces II and Insulation II reduce costs by 2 instead of 1, never below 1.
  - `may_reach` still holds: every special pattern stays within Chebyshev distance 2. An existing exhaustive test now covers every technology.
- **Fuel Efficiency rule (interpretation of the provisional spec):** `fuel_cost(state, player, kind, weather)` in `core/economy.py` is the single cost rule, used by `movement_cost(state, move)` and by the engine's estimates.
  - The base is the table cost for that piece and weather. If the base is below 2, nothing changes.
  - Otherwise tier I takes off 1 and tier II takes off 2, never below 1.
  - So pawns and kings are never cheaper, and the blizzard queen costs 4 → 3 → 2.
- **Engine:**
  - `technology_value` values a tier II like its tier I, so owning both counts twice, a modest premium for the bigger effect. Fuel Efficiency is valued by the pieces whose snowfall move costs 2 or more.
  - Coal estimates (`typical_move_cost`, the stranded-piece term) now include the player's discount.
  - No search changes: research was already ordered with the economic actions. E15 checks research volume by tier.
- **Maps** (`core/maps.py`):
  - Presets are deposit dictionaries; The Foundry equals `standard_map()` exactly.
  - Custom maps arrive as `[{square, resource}]` and are validated by the server: known squares on ranks 3–6, known resources, no duplicates, at most 32 entries.
  - A game's map is its stored `board_map` (already in the codec), so persistence, records, replay, archive and the engine needed no format change.
  - The map's name is derived from its deposits (`describe`): a preset or "Custom map", plus a symmetry flag and counts. It appears in the snapshot and in a new `[Map "…"]` record tag.
- **Online preview:** `POST /join` with `{"invite", "preview": true}` returns the map and the free seat for a valid invitation without redeeming it. There is no new route and no infrastructure change.
- **Interface:**
  - The research tab is a prerequisite graph: one row per upgrade line, tier I → tier II, with owned, available, locked and too-expensive states. Selecting a node shows its effect, cost, prerequisite and the exact reason it's unavailable; research needs an explicit button press, so a click never spends a turn by accident.
  - The new-game form gets a map selector with preview and a custom editor: brushes, mirroring (on by default), reset, clear, counts, and warnings for empty, coal-less or asymmetric maps.
  - The guest's join dialog shows the map and seat.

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

- The factory cap counts existing factories only. Building and destroying factories repeatedly is allowed.
- The greedy agent scores each action by the expected evaluation of the next decision state, which is the opponent's turn. It does not model the opponent's reply.

## Known Limitations and Technical Debt

- **Cloud (milestone 8B/8C):**
  - **Capacity:**
    - The Lambda quota of 10 caps the service: at most 3 concurrent searches. A burst larger than about 7 concurrent requests can hit account throttling (503 from API Gateway, without our error body). The client treats any bare 503 or 429 as busy, retrying after 2 s with the same bounded retries. Admission does not guarantee isolation.
    - NFR-17 (4 simultaneous searches) is not met until the quota rises.
  - **Unmeasured:** NFR-14 under load has no paired same-position measurement (E13).
  - **Retention:**
    - Expiry of 7-day-old sessions has run only in unit tests.
    - Finished games keep their DynamoDB rows indefinitely, as do records, which are tiny.
  - **Origin secret:** the secret derived from the stack id isn't rotated. A redeploy keeps it; replacing the stack changes it, and the edge stack must then be redeployed.
  - **Old sessions:** sessions from the local server, or games created before session keys, can't be opened in the cloud. There is no migration.
  - **Seeds:** client seeds are ignored in the cloud, so seeded demonstrations need the local server.

- **Search limits:**
  - Pure-Python search reaches depth 3–4 in about 1 s and 3 at 0.5 s (EXPERIMENTS.md E3).
  - Selective pruning can miss defences, so a "forced" result (|value| ≥ win/2) can be an artefact of pruned replies, and deepening then stops early.
  - There is no transposition table, quiescence search or move-specific deepening.
  - The evaluation weights are untuned.
- **Limited evidence:** smoke tournaments are tiny and mostly decided by checkmate (EXPERIMENTS.md E4). They don't establish strength.
- **Weather ablation:** in the E4 smoke games the weather-blind search did not lose to the weather-aware one: 2-0-2 in the saved run and 3-0-1 in the earlier run whose results weren't saved. It completes about 1 more ply within the same time. This is inconclusive at 4 games per run, and the default model has not been changed.
- **Colour depth asymmetry:** Boreas completes about 1 ply less as Black, because the weather chance node falls directly after its own root action. Cheaper chance handling would be the first search improvement to try.

- **Milestone 5 limitations:**
  - The record is in process memory like the rest of the session. It is lost on restart and is not a replay engine.
  - Replaying a record needs the recorded weather; the seed alone also reproduces it once revealed.
  - Engine statistics are stored, but Boreas is wall-clock bounded, so its choices are not reproducible from them.
  - `navigator.clipboard` needs a secure context (HTTPS or localhost). Elsewhere a hidden-textarea fallback is used; that fallback was not exercised in the browser test.
  - On phones the weather headline adds one line above the board while it is visible (9 s).
  - The snow canvas runs one animation loop while the tab is visible, even in clear weather (14 faint motes). No performance problem was observed, but frame times were not measured.
  - The history shown in the browser omits per-turn resource deltas and unchanged weather; the exports include both.

- **Milestone 4 limitations:**
  - Game sessions live in process memory. They vanish on restart, are not shared between workers or instances, and are evicted beyond 200 games. Run one worker process.
  - No authentication: anyone holding a game id can act in that game.
  - Under Lambda the in-memory registry breaks, because consecutive requests can land in different execution environments. A Lambda deployment needs games persisted (for example DynamoDB, storing the state, RNG state, revision and history), and the AI request must fit the function and API timeouts.
  - The browser test was manual through Playwright: move, build, manufacture and deployment, weather change, influence overlay, resignation, playing as Black, a reload restoring the game, and a mobile layout. There is no automated end-to-end test in the repository.
  - oxlint reports two fast-refresh warnings (`Board.tsx` exports helpers alongside components). They are harmless.
  - The checkmate and king-frozen result banners were exercised through API tests, not through the browser.
  - The deprecation warning from Starlette's `TestClient` about httpx is harmless.

- Castling and en passant are deferred by the spec and must be disclosed in the UI.
- Not implemented (out of scope): water, technology, procedural maps and individual piece heating.
- (Milestone 2 note, now partly addressed by the factory cap and selective search.) **Branching factor is large.** At the initial position there are 78 legal actions (20 moves and 58 factory builds). In seeded random play (10 games, 1000 plies, 30% bias toward economic actions) the mean was 65.5 and the maximum 184. Build actions (square × 8 deploy squares) dominate. Milestone 3 search will likely need action ordering or pruning of build and deploy variants. This is a measurement, not a rule change.
- `apply_action` still validates by regenerating all legal actions. Internal callers use `apply_trusted_action` instead.
- `GameState.factory_at` is a linear scan, which is fine with at most 4 factories. The search ordering computes two attack maps per expanded node.
- `advance_turn` cannot tell an intermediate state from a decision state; callers must alternate the two or use `step`.
- **Milestone 6:**
  - **Coal still rarely matters.** No coal change was adopted (E7). Reserves grow through most games, so the coal-runway evaluation term and the UI coal warnings seldom fire in normal play. A mechanic change (a reserve cap or decay, or upkeep that scales) needs approval and its own screen.
  - **Untuned weights.** The improved evaluation weights are hand-set. Every engine comparison is 16 games or fewer with 8 seeds.
  - **Not implemented:**
    - a transposition table: the profile did not single it out, and the correct key and bound handling is costly to get right before the deadline
    - a faster legal-action and check-detection core, which remains the largest hot spot
  - **Tactical gaps:** the suite covers mates for both colours, a blizzard-range mate, a free capture, saving an attacked queen, stopping a back-rank threat, a mechanized-rook capture and securing coal. It has no manufacturing tactic.
  - **Two benchmark harnesses:** `benchmarks.match` names the baseline engine `boreas`, while `benchmarks.trajectory` uses `engine/presets.py`, where `boreas` is the improved engine.

## Testing and Performance

- **Milestone 5: 144 tests pass.**
  - `test_notation.py` covers:
    - pawn pushes, captures, promotion and capture-promotion
    - disambiguation by file, rank and full square
    - build and order tokens
    - checkmate, a check removed by weather, and a check created by deployment
    - factory destruction with and without a capture
    - paused and blocked production, king freezing
    - unchanged weather
    - result and termination text
  - `test_record.py` covers:
    - metadata while the game is in progress, with the seed hidden
    - seed and result revealed after resignation
    - no RNG state in records or snapshots
    - identical records for the same seed and actions
    - the human playing Black
- **Frontend checks:** `npm run build` and `npm run lint` are clean. The bundle is 249 kB of JS (79 kB gzip) and 19.5 kB of CSS.
- **Browser session (Playwright, built frontend served by uvicorn):**
  - 1440×900 and 1366×768: human and AI moves; factory smoke for a human build and an AI build, each recorded exactly once by a DOM observer, with none on reload; manufacturing and automatic deployment; seed 2 weather (snowfall, blizzard, snowfall, clear) with the freeze and thaw headlines; the influence overlay; copy (status "Record copied"); text and JSON downloads, whose contents were checked.
  - 390×844 with reduced motion: board and weather band first, the thaw announced, the snow canvas empty (0 lit pixels), frost transitions 0 s.
  - No console errors or warnings.
  - Reading the clipboard back from the test browser hung on a permission prompt, so copy was verified only by its status message.

- **Milestone 4: 128 tests pass** (113 earlier + 15 in `tests/test_api.py`). They cover:
  - Snapshot contents and the absence of RNG data.
  - The human playing Black.
  - Move, build and manufacture through HTTP, including deployment.
  - Promotion: missing piece rejected, underpromotion works.
  - Six rejected-action cases leaving state, revision, history and RNG unchanged.
  - Stale, out-of-turn, busy and not-found errors.
  - Weather sampled only at the round boundary and matching `Random(seed)`.
  - The Boreas preset reply and its stats.
  - Checkmate ending the game and later requests being rejected.
  - Resignation and restart.
  - Production-pause history.
- **Frontend checks:** `npm run build` (`tsc -b` plus `vite build`) is clean. The bundle is 239 kB JS (75 kB gzip) and 12 kB CSS.
- **Browser session** (Playwright, built frontend served by uvicorn):
  - At 1440×900 and 1366×768: e2e4, building a factory on e3 deploying to d4, ordering a pawn, the pawn deploying on d4, scripted play to round 13 where snowfall arrived, the influence overlay, and resignation.
  - At 414×896: a new game as Black, where Boreas moved first.
  - No console errors or warnings.
  - Boreas 1 s replies measured 1.00 s at depth 3 (from the snapshot readout).

- **Milestone 3: 113 tests pass.** New test files:
  - `test_factory_cap.py`: cap, ownership, destroy and rebuild, unlimited and zero caps, invalid values.
  - `test_evaluation_agents.py`: terminal dominance, antisymmetry, material, diminishing returns, production discount, deposits, heating risk, agent legality and reproducibility, greedy mate and capture.
  - `test_trusted_transitions.py`: pre-filter, existence check and trusted apply against brute force; isolation; terminal refusal.
  - `test_search.py`: equivalence with a brute-force reference (MAX, MIN, chance), the expected value of a weather-dependent mate, mate in one (both modes), Black perspective, mate-threat defence, check evasion, selective candidates, timeout fallback, fixed-work reproducibility, the persist model, and a full game.
  - `test_match.py`: harness pairing and summaries, result serialization, no overwrite.
- Measurements are in `EXPERIMENTS.md`: E0 (milestone 2 historical), E1 (factory cap), E2 (transition throughput, before and after), E3 (search budgets), E4 (smoke tournament). They are not duplicated here.

### Milestone 2 record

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

### Milestone 6 record (2026-12-19)

- **Python:** 229 tests pass (`.venv/bin/python -m pytest`, about 60 s; it was about 18 s before, and the new engine tests account for most of the increase). New files:
  - `tests/test_baseline_engine.py` (20): frozen baseline decisions
  - `tests/test_engine_m6.py` (28): hybrid equivalence for both colours and both engines, horizon boundaries, the self-transition guard, legal fallback for every variant, fixed-work determinism, the early-stop guard, the tactical suite, chance-node expectation, trajectory reconciliation and coal variants
  - additions to `tests/test_api.py`: difficulty order, legacy ids, the engine behind each difficulty, and the concurrency limit
  - additions to `tests/test_lab.py`: the milestone 6 lab sections
  - updated expectations in `test_api`, `test_modes`, `test_record` and `test_technology` for the new preset ids
- **Frontend:** `npm run lint` and `npm run build` are clean.
- **Browser** (Playwright, built frontend, 1792×1032 and 390×844):
  - Marshal as White against a human Black: 5 actions ahead in 3.00 s.
  - Recruit and Commander as Black against a human White: 3 and 4 actions ahead, in 0.50 and 1.00 s.
  - Spectating General against Recruit: starts paused, a step plays exactly one action, play alternates, pause stops.
  - Local two-player moves.
  - Research `T:MR` through the UI.
  - Text and JSON record exports, with difficulty, engine version and weather model.
  - The engine lab's new sections.
  - The low-coal warning, on a prepared state served from a scratch script.
  - The console showed only the expected 404 for a stale game id, plus two AudioContext autoplay warnings caused by script-dispatched clicks, which don't count as user gestures.
- **Benchmarks:** 22.7 minutes in total for E7–E10 (see `EXPERIMENTS.md`). The improved engine scored 0.72 at equal work and 0.81 at equal time against the previous one. `persist` scored 0.66 against stochastic. Commander scored 0.625 against Recruit.

### Milestone 7 record (2026-12-20)

- **Python:** 291 tests pass (`.venv/bin/python -m pytest`, about 67 s; one third-party Starlette deprecation warning). New: `tests/test_winter_economy.py` (47), `tests/test_winter_engine_api.py` (12), and a winter-section test in `tests/test_lab.py`. Legacy-rule tests were pinned to `LEGACY_CONFIG` with their expectations unchanged.
- **Frontend:** `tsc`, `npm run lint` and `npm run build` are clean.
- **Browser** (Playwright, built frontend, 1440×900 and 390×844; prepared positions from a scratch server not in the repo): unaffordable moves shown dashed and unclickable with the right hint and badge; Critical ledger warning; recovery Critical → Cold with `[K@e1 warming]`; a freeze ending with the correct result, meter and history; an AI turn spending fuel, shown in history and the readout; text and JSON exports (version 3, FFN-3, `winter-economy-1`, exposure); local and spectate modes; the phone layout; the lab's winter section. Console: only the expected 404 for a stale game id.
- **Benchmarks:** about 18.6 minutes for E11, within the 25-minute cap; 0 reconciliation failures in 264 recorded games.

### Milestone 8A record (2026-12-20)

- **Python:** 296 tests pass (`.venv/bin/python -m pytest`, about 79 s). New: `tests/test_cloud_capacity.py` (5).
- **Benchmarks:** E12, about 3.5 minutes of an 8-minute cap. The first sizes run failed (frozenset encoding) and is kept; its assets phase is valid.
- **Headline measurements** (details in CAPACITY.md):
  - Each search burns CPU equal to its budget.
  - Threads give one core in total: 4 concurrent searches keep 27% of their nodes and lose 1.6 levels of depth, and ordinary requests slow from 7 ms to 222 ms.
  - A process pool keeps 92% of nodes at 4 searches.
  - Lab requests cost 0.58 core-s each.
  - Snapshots carry the full history (164 KB at 200 plies, uncompressed).
  - A spectated game demands 0.56 cores.
  - Modelled judging demand: about 4.4 cores and 10 searches in flight at p99.

### Milestone 8B/8C record (2026-12-20)

- **Tests:** 320 passed, plus 1 warning from a library. That includes 22 cloud-service tests:
  - codec round trip, rulesets and the RNG;
  - session keys, idempotency and conflicts;
  - admission, pacing and lease recovery;
  - archive retry, expiry, handlers and parity with a local game;
  - DynamoDB reserved words.
- **Checks:** frontend `tsc`, lint (0 problems) and build are clean. `sam validate --lint` and CloudFormation `validate-template` pass. `sam build` ran without Docker (pure Python, so the arm64 package needs nothing native).
- **Deployed and verified** in a browser (Chromium):
  - a versus game as Black (Boreas opened with a factory);
  - refresh restore from DynamoDB;
  - arrow-key review;
  - spectate at the server's 5 s pace;
  - the Engine lab, with all 47 referenced evidence files returning 200;
  - no console errors or warnings.
  - A game created before three backend redeploys still loads.
- **E13** (`EXPERIMENTS.md`): ordinary routes at p95 ≤ 145 ms end to end; engine overhead about 0.1–0.15 s; human play unaffected while both engine pools were saturated; 0 Lambda errors or throttles; the fault probes pass.
- **Defect found live and fixed:** DynamoDB reserved word `archive` in `set_archived` and `mark_expiring` (E13). After the fix, one sweep archived the 3 stuck games without creating new object versions.

### Milestone 9A record (2026-12-20)

- **Tests:** 334 passed, plus 1 warning from a library. That includes 14 new tests in `tests/test_cloud_online.py`:
  - either colour for the host; no move before the guest joins; joining neither moves nor draws weather;
  - only the side to move acts; each seat resigns only for itself; both seats can export;
  - missing or wrong keys are rejected; no key in any response, record or archive;
  - invitations are single use, expire and are rejected for other games; a retry with the same key succeeds;
  - 8 concurrent redemptions produce exactly 1 winner; a join can't be overwritten;
  - duplicate, stale and illegal actions change nothing; the engine routes are refused; polling isn't counted as activity; old single-key sessions are unchanged; the routes.
- **Checks:** frontend `tsc`, lint (0 problems) and build are clean; `sam validate --lint` passes. Deployed with `cloud/deploy.sh backend` and `site`, with owner approval.
- **Public URL, two independent browser contexts (Chromium):**
  - host as White, guest joins as Black via the link; the fragment is removed; the guest's board is flipped;
  - each move appeared on the other screen in 2.5–3.0 s;
  - the guest's seat survived a reload; the host saw the guest's resignation in 8.1 s (host on its own turn, 10 s poll);
  - no console errors; a versus game against Boreas still works.
- **HTTP smoke (E14):** all 15 checks passed, including the 8-way join race (1 joined, 6 `invite_used`, 1 throttled).
- **Abandonment fix:** 336 tests passed (2 new: claim only on the silent opponent's turn after 120 s, never by the side to move, presence kept by polling; presence writes don't count as activity). Redeployed backend and site.
  - Live check: the host closed their browser on their turn; the guest saw the idle notice, then "Claim the win"; claiming showed "You win: the opponent left the game".
  - An invitation pasted into an already-open tab now opens the join dialog.
  - The exact timings of that run weren't captured.

### Milestone 9B record

- **Tests:** full suite 367 passed (1 warning, from a library), including a test that a stored `winter-economy-1` game decodes, offers only its five technologies, and keeps its fingerprint. `tests/test_tech_tree.py` (19) and `tests/test_maps.py` (12) are new. Six existing tests were updated to the new ruleset (roots-only research at the start; `tech-tree-1` record headers); none was weakened.
- **Frontend:** `tsc -b`, lint (0 problems) and build are clean.
- **Local browser** (uvicorn): custom map editor with mirroring, erase, counts and warnings; the map caption above the board; the technology tree with 12 nodes, a locked tier II explaining its prerequisite, and a research button that spends the turn and records `T:MR`.
- **Public URL after deploy** (Playwright, fresh browser contexts, no console errors):
  - **Online:** the host picked The Goldfields as Black. The guest's invitation preview read "You would play White on The Goldfields", and after joining d4 showed a gold deposit. The guest saw the locked reason for Mobile Cavalry II, researched Mobile Cavalry I through the tree, and the host received `T:MC` by polling, with the rival tag shown.
  - **Versus Boreas** on Iron Basin: Boreas replied. **Local** two players on a custom map: d4 and e5 gold (mirrored), c3 empty; the game and map survived a reload. **Spectate** on No Man's Land: both engines moved after Play.
  - A reload of a versus game kept the map and moves.
  - The public API returned 422 for a deposit on rank 2, an unknown resource, an unknown preset, and a preset combined with deposits.
- **Stored games after deploy:** all 48 sessions in the live table decoded with the new code (47 `winter-economy-1`, 1 `tech-tree-1`), read-only scan.
- **E15:** see EXPERIMENTS.md. 236 games in 13.5 minutes, no reconciliation failures.
- **Not verified:** keyboard-only operation of the technology tree and map editor beyond button focus order; the phone layout of the new panels; AI difficulty levels other than the defaults under `tech-tree-1`; Boreas's search speed under the new ruleset (not measured).
- **Known limitations:**
  - Boreas researches less than greedy (0.81 against 2.25 per game in E15's held-out baseline), so tier II technologies are rarely seen in engine games.
  - The engine values tier II only as "tier I counted again".
  - Map choice isn't part of the engine's evaluation beyond the deposits it sees.
  - The record's `[Map]` tag shows "Custom map" for any non-preset layout; the deposits are listed in `[Deposits]`.

### Milestone 10A record (pre-submission audit)

- **Scope:** secret scan of all 392 historical file versions (detect-secrets plus exact-value searches for the account ID and origin secret), licence and provenance review, `npm audit` and `pip-audit` (both clean), application-security review, a CloudWatch log sample, documentation and link checks, and a scripted public-API smoke game. Details and findings: `RELEASE_AUDIT.md`.
- **Changes:**
  - Added `THIRD_PARTY_NOTICES.md`, plus `frontend/public/THIRD_PARTY_NOTICES.txt`: React's MIT texts, which the minified bundle had dropped.
  - README: an "AI tools used" section (ChatGPT and Claude Code, confirmed by the owner) and a "Licence and credits" section.
  - Corrected the README's fixed-map and remaining-priorities status.
  - `.gitignore` now excludes `.env*`, `*.pem` and `.aws/`.
- **Decisions:** no history rewrite, since nothing sensitive was found (local paths with the macOS username in four historical result files are accepted as P3). No licence was chosen (owner decision). No dependency upgrades.
- **Tests after the audit edits:** 367 passed; lint and build clean.

### Milestone 10B record (reserved concurrency)

- **Preflight (00:29 UTC, 2026-12-21):**
  - `git status` clean at `2803edb`, which equals `origin/main`; tagged locally `submission-2026-12-20`.
  - The backend stack is `UPDATE_COMPLETE` with release `41e936e-dirty` (the 9B code).
  - Service Quotas and `GetAccountSettings` both report 1,000, all unreserved; no function had a reservation.
  - The AWS MCP server needed re-authentication, so the local AWS CLI was used.
- **Change:**
  - `cloud/template.yaml` gained `ReservedConcurrency` (`Enabled`/`Disabled`, default `Disabled`) and the per-function sizes `GameplayReserved` 20, `InteractiveAiReserved` 8, `SpectatorAiReserved` 3 and `SweepReserved` 2. Each function's `ReservedConcurrentExecutions` is `!If [ReserveConcurrency, size, AWS::NoValue]`, so disabling omits the property rather than setting 0.
  - `cloud/deploy.sh` carries the stack's current `ReservedConcurrency` forward unless `EXTRA_PARAMS` sets it.
  - `benchmarks/cloud_e2e.py` gained `--experiment`, `--quota` and `--reserved`. They are recorded only; previously the quota was hard-coded as 10.
- **Deployment:**
  - The change set was built from the **deployed** template, with the same edits and reused code artifacts, so the code is byte-identical.
  - Other parameters used `UsePreviousValue`.
  - The inspected change set modified only `ReservedConcurrentExecutions`; the API, schedule rule and permission appeared only through ARN references. No replacement of the table, buckets, API or distribution.
  - Executed 00:35:10–00:35:19 UTC. Read back as 20/8/3/2 with 967 unreserved, unchanged code SHA256, and health `41e936e-dirty`.
  - The repository template, deployed through `deploy.sh`, would produce the same configuration, but that path was **not** exercised, because it rebuilds the code.
- **Rollback:**
  - The runbook is in DESIGN §8.
  - The pre-10B deployed template, the 10B template, the parameter files and the E16 probe scripts are kept in `.cloud-build/rollback-m10b/` (git-ignored, local only).
  - Rolling the repository back to the submission: `git checkout submission-2026-12-20`.
- **E16:** see EXPERIMENTS.md.
  - Configuration verified.
  - Pre-update games in all four modes continued. The one failed probe check expected a spectated game to accept resignation, which is rejected by design.
  - The matched admission runs were indistinguishable.
  - A burst reached interactive 8 without throttling and crossed spectator 3 once (1 Lambda throttle, a bare 503 that the frontend retries as `busy`).
  - 0 errors throughout. Estimated cost about $0.01.
- **Decisions:**
  - Reservation sizes stay as approved. Spectator 3 equals the measured E13-workload peak, so the headroom is thin; 4–6 is a free parameter change if throttles appear.
  - Slots stay 2 + 1. Four interactive slots are not proposed: E16 measured isolation, not demand, and nothing in it justifies more search spend.
  - The template default is `Disabled`, so a fresh stack on a 10-execution account still deploys.
- **Tests:** full suite 367 passed after the changes. `sam validate` passes for both the repository template and the deployed variant. No unit test covers the template; the deployed read-back is the evidence.
- **Not verified:**
  - the gameplay and sweep reservations at their ceilings;
  - `deploy.sh` with the new preservation logic (not run, since it rebuilds the code);
  - the site, which is unchanged and was not redeployed.

## Open Questions

- **Cloud architecture inputs (milestone 8A):** decided on 2026-12-20 (REQUIREMENTS §0).
- **Repository and `main`:** the repository is still private and GitHub `main` is at milestone 4. The submission needs a public repository; this awaits owner approval.
- **Lambda quota:** granted (1,000, verified 2026-12-21); reservations added in 10B. Still open: whether to raise `InteractiveSlots` (the 8 interactive reservations would fit 4 slots). This is an owner decision about search spend, and E16 gives no demand evidence for it.

- **Economy (decided 2026-12-20):** the candidate is retained as the default by product decision, because it passed every target held out with Boreas and never froze Boreas. Accepted risk: weak players freeze often (25% of greedy and 60% of random self-play games on the screen). Revisit after human playtests.
- **Not run:** the optional weather-model comparison under the winter economy, and General/Marshal under the new rules.

- **Research costs and technology strength are provisional.** E5 only shows that the agents use research. Balancing needs real playtests or larger engine matches.
- **Historical benchmarks predate research.** Rerunning E1–E4 with today's default config includes research actions. Reproducing their rules needs `GameConfig(research_cost={})`, which the benchmark CLIs don't expose yet.

- **Weather model for play:** E9 chose `persist` for all difficulties (0.66 against stochastic in 16 games at 0.5 s). Whether the hybrids help at the 2–3 s budgets of General and Marshal is unmeasured. The pitch can describe the trade-off honestly: weather enumeration was built and measured, and at these budgets it costs more depth than it gains.
- **Approval needed for a coal mechanic change.** See the recommendation in E7.
- **General and Marshal** are ordered by depth only; no match between them has been played.

## Handoff

- **Milestone 10B (reserved concurrency; deployed 2026-12-21 ~06:05 IST):** owner actions: review and merge the 10B pull request (branch `milestone-10b-reserved-concurrency`), and decide whether to raise the spectator reservation or the slots. Rollback: DESIGN §8, "Reserved concurrency". The submitted state is tagged `submission-2026-12-20`.

- **Milestone 9B (maps, technology tree; deployed 2026-12-20 ~18:20 IST):**
  - Rollback: `git checkout release-9a-stable` (local tag at `41e936e`), then run `cloud/deploy.sh backend` and `cloud/deploy.sh site`. Games created under `tech-tree-1` won't open on 9A code; all older games keep working either way.
  - E15 tooling: `python -m benchmarks.trajectory A B --variant m9-<name> [--no-swap]`, and `python -m benchmarks.scarcity_summary FILES… --save NAME` for the pre-registered target table.
  - Open owner decision: whether to pursue the territorial economy anyway (EXPERIMENTS E15). The default is unchanged.
  - The local server (`uvicorn api.app:app`) runs without auto-reload, so restart it after pulling rule changes. Otherwise it serves the newly built interface on top of the previous rules.
  - The public address is CloudFront's generated name and can't be renamed. A readable address needs a custom domain (ACM certificate plus a CloudFront alias). Route 53 refused to check domain availability or prices on this free-plan account (2026-12-20), so a domain would have to come from another registrar or after a plan upgrade.

- **Online duels (milestone 9A):** `python -m benchmarks.online_smoke <url>` reruns the public smoke test; it creates 2 games. Rollback: check out `d4bfdea`, then run `cloud/deploy.sh backend` and `site`. Stored data needs no migration either way: the new attributes are optional, and older code ignores them. Online games created in the meantime would stop opening after a rollback.
- **Cloud (milestone 8B/8C):**
  - Public URL: https://dq5zk8dlcb0yl.cloudfront.net, in ap-south-1.
  - Redeploy: `cloud/deploy.sh backend|edge|site|all`. It keeps the existing budget email when `BUDGET_EMAIL` is unset.
  - Tests: `pytest tests/test_cloud_service.py`, which uses the in-memory store and archive with the same conditions.
  - Live checks: `python -m benchmarks.cloud_e2e --base <url> [--phases faults]`. The faults phase writes to the live table and needs AWS credentials.
  - Operations, spend control and teardown: DESIGN §8.
  - The old local server is unchanged and still runs games in memory.

- **Run locally:**
  - Install: `.venv/bin/pip install -r requirements.txt pytest httpx` (`pyproject.toml` lists the same dependencies but is not an installable package).
  - API: `.venv/bin/uvicorn api.app:app --port 8000`.
  - Development UI: `cd frontend && npm install && npm run dev` (Vite at 5173, proxying `/api`).
  - Production: `cd frontend && npm run build`, then uvicorn alone serves UI and API at http://127.0.0.1:8000/.
- **Deployment implications of Marshal:**
  - A Marshal move holds one Python interpreter for about 3 s, and searches share the interpreter's lock. Several concurrent games therefore share one core: each still answers within its budget but sees less deep.
  - The server caps concurrent searches at 4 (`MAX_CONCURRENT_SEARCHES`). A move request then waits at most 10 s for a slot plus 3 s of search, so roughly 13 s in the worst case, well under typical 30–120 s proxy timeouts. Requests beyond that get `409 busy`, which the client already shows as a retryable error.
  - For a demo, one instance with 1 vCPU is enough; one search at a time gets the full depth. (Superseded by E12: the modelled judging load needs about 4.4 cores of search, and threads in one process give only one.) To serve many simultaneous Marshal games, run several single-process instances behind sticky sessions, or move games to shared storage first.
- **Shortest AWS path (milestone 4–6 note; superseded by milestone 8A: an in-memory single instance cannot meet the durability decisions in REQUIREMENTS.md, and the architecture is now pending owner selection):** one container (Python 3.12, built `frontend/dist`, `uvicorn api.app:app --host 0.0.0.0 --port 8080`) on **AWS App Runner**, with min and max instances both 1 so the in-memory registry stays consistent. A single EC2 or Lightsail instance is the equivalent fallback.
  - A Dockerfile is not written yet.
  - Lambda needs the persistence work listed under limitations.
  - No credentials are stored in the repository.

- **Engine integration for milestone 4:**
  - `BoreasAgent(SearchConfig(time_budget_s=...)).choose(state)` returns a legal action, and `agent.last_info` holds depth, nodes, value and elapsed time.
  - The controller should validate human actions with `apply_action`, sample weather with its own seeded RNG from `weather_outcomes(after)`, then call `advance_turn`.
  - Agents never see future weather.
- **Milestone 7 benchmarks:** economies are `benchmarks/trajectory.ECONOMIES` (`--variant m7-legacy|m7-cold|m7-candidate|m7-cheap-move|m7-start-35`); summarize with `python -m benchmarks.economy_screen FILES --save NAME`. To show a run in the lab, add it to `WINTER_SCREEN` or `WINTER_HELDOUT` in `api/lab.py`.
- **Next step (milestone 8B onward):** the owner, with outside review, chooses the cloud architecture from REQUIREMENTS.md and CAPACITY.md. Architecture-neutral implications from E12:
  - run search in worker processes, one per dedicated core, with bounded admission, away from the request-handling interpreter
  - externalize sessions with a commit conditional on the revision
  - append history rather than rewriting it
  - archive completed records once
  - compress responses
  - cache the lab output
  - enforce spectator and creation limits on the server
  - add a health endpoint and structured logs with game ids redacted
- **Deployment implications of milestone 7:** none beyond milestone 6 — the rules add no state outside `GameState`, and no new dependencies. Search latency under the new rules was not benchmarked (E11 used fixed node counts); in browser play Recruit's moves finished in 0.50 s against a 0.5 s budget. Games remain in memory, so one instance is still required.
- **Benchmarks:** `python -m benchmarks.match A B --pairs N --budget S --round-limit R` saves to `benchmarks/results/`. Record every run in `EXPERIMENTS.md`. To show a new run in the Engine lab, add its file to `MATCHES` in `api/lab.py` with the right label: before or with technologies.
- **Milestone 6 benchmarks:**
  - Use `benchmarks.trajectory` for paired runs with per-decision records. Agent names come from `engine/presets.VARIANTS`; `name@seconds` gives that agent its own budget. Summarize with `benchmarks.compare` (head-to-head) or `benchmarks.analyze_trajectories` (economy).
  - To show a run in the lab, add it to `ENGINE_RUNS`, `COAL_SCREEN` or `COAL_HELDOUT` in `api/lab.py`; the evidence allowlist follows automatically.
  - Changing `DIFFICULTY_ENGINE`, `IMPROVED` or `DIFFICULTIES` changes play; `BASELINE` must never change (its golden test guards it).
- **API additions (4B):**
  - `POST /api/games` accepts `mode` (`versus`, `local` or `spectate`) and `black_ai`.
  - Snapshots include `mode` and `seats`; `ai` is `null` when two humans play.
  - New endpoints: `GET /api/lab` and `GET /api/lab/evidence/{file}`.

### Core API (from milestone 2, still valid)

- Run tests: `.venv/bin/python -m pytest` (venv created with `python3.12 -m venv .venv` and `pip install pytest`).
- Public core API: `initial_state`, `legal_actions`, `apply_action`, `is_round_boundary`, `weather_outcomes`, `advance_turn`, `step`, `terminal_result`, `is_in_check`, `attack_map`, plus `apply_trusted_action` for internal callers. Agents should treat states with `result is not None` as terminal.

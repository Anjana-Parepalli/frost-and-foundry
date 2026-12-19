# Frost & Foundry

*Forge your army. Weather the storm. Outthink your enemy.*

Frost & Foundry is a winter-themed strategy game combining chess tactics, industrial production, resource management and stochastic weather. Developed for AWS Winter Hacks, it aims to deliver a playable browser game against a custom computational opponent, provisionally named **Boreas**.

## Computational challenge

Unlike conventional chess, players must jointly optimize tactical moves, territorial control, resource allocation and delayed industrial investments under uncertain environmental conditions. Weather changes can alter attack maps and king safety without a voluntary move. The engine must make strong decisions within a bounded computational budget.

The initial game is a two-player, alternating-action, perfect-information stochastic game. Future weather is unknown; its transition probabilities are public. No LLM is required for gameplay or search.

## Status and scope

This README is the initial design specification, not a claim of implemented functionality. All features below are planned. Numerical parameters are provisional and should be centralized for tuning.

**Required vertical slice:** custom chess rules, three resources, deposits and influence, factories and manufacturing, stochastic weather, king heating, a search-based opponent, browser UI and AWS deployment.

**After the vertical slice:** frozen water, a small technology tree, seeded procedural maps and agent benchmarking (at least a small benchmark is desirable for the submission).

**Deferred:** fog of war, individual piece heating, resource conversion, logistics networks, extensive research trees, multiplayer networking, distributed search and neural agents.

## Game rules

### Board and actions

- Standard 8 x 8 board and initial chess piece arrangement.
- White acts first. One voluntary action per player turn: move, build a factory, start manufacturing, or research (when enabled).
- Automatic income, upkeep, production and deployment do not consume the voluntary action.
- Kings cannot be captured. Voluntary actions must leave the acting player's king safe.
- Use standard pawn movement and promotion, including initial double moves only for original unmoved pawns on their starting rank. Manufactured pawns cannot deploy on either back rank and do not receive an initial double move. Castling and en passant are explicitly deferred for the hackathon; disclose these deviations in the UI. Promotion choices are queen, rook, bishop or knight.

### Resources and territory

Gold pays for construction and research; iron pays for manufacturing; coal powers factories and keeps the king alive. Represent inventories and costs using resource identifiers and quantities, not separate hard-coded transaction logic per resource. All transactions must preserve nonnegative balances.

A tile has terrain and an optional resource deposit. Pieces and infrastructure are independent board layers. Deposits are inexhaustible in the initial version.

Influence is the number of friendly pieces geometrically attacking a square, including defended friendly-occupied squares and pinned pieces. Pawn attacks differ from pawn movement. Sliding attacks stop at the first occupied square or impassable terrain. Count each attacking piece once, even if multiple movement patterns reach the same square. Factories do not block rays. Control requires strictly greater influence than the opponent; ties yield no deposit income.

At the beginning of a player's turn, collect fixed passive income and the yield of each controlled deposit. Captures grant gold. No income is proportional to army size.

| Resource | Initial stock | Passive income per turn | Yield per controlled deposit |
| --- | ---: | ---: | ---: |
| Gold | 50 | 5 | 3 |
| Iron | 30 | 2 | 3 |
| Coal | 30 | 2 | 4 |

Capture rewards: pawn 1, knight/bishop 3, rook 5, queen 9 gold. The king is never captured.

Start with a fixed map: coal at b6/g3, iron at f6/c3, gold at c5/f4. All other tiles are land. No deposits on starting ranks. Later, generate maps from a seed using rotationally paired placements in ranks 3–6, rejecting overlaps and disconnected land layouts. Rotational terrain symmetry does not guarantee equal chess positions. Water is optional and disabled initially.

### Industry

Build a factory for 25 gold on an empty land square with superior friendly influence and no existing infrastructure. Each player may own at most two existing factories at a time (configurable; destroyed factories free capacity). Choose one adjacent deployment square (including diagonals) when building. It must be on the board and land in the initial rules; it may become occupied later. Factories may coexist with pieces after construction and do not block movement. An enemy piece landing on a factory destroys it and its production order without a refund. Friendly pieces can defend factories by occupying them.

Each factory has one production slot. Starting an order consumes a voluntary action and pays iron immediately. A factory may not start another order until the previous piece has deployed. No king production.

| Piece | Iron cost | Owner-turn production ticks |
| --- | ---: | ---: |
| Pawn | 5 | 1 |
| Knight | 15 | 2 |
| Bishop | 15 | 2 |
| Rook | 25 | 3 |
| Queen | 45 | 5 |

Production first advances at the owner's next automatic phase. Active orders consume coal per tick. Insufficient coal pauses production. Completed pieces deploy automatically onto the designated square if empty, traversable, free of enemy infrastructure, and valid for the piece type; otherwise they wait without additional production upkeep. Do not permit pawn orders at factories whose deployment square is a back rank. Process factories in stable board-coordinate order to resolve coal scarcity and deployment conflicts reproducibly.

### Winter

Weather states: Clear, Snowfall, Blizzard. A freeze is a transition toward colder weather; a thaw is a transition toward warmer weather. Neither is a separate state. Start Clear; sample weather once at the beginning of each new round after both players have acted, not before the first turn.

| Current / next | Clear | Snowfall | Blizzard |
| --- | ---: | ---: | ---: |
| Clear | .75 | .25 | 0 |
| Snowfall | .20 | .55 | .25 |
| Blizzard | 0 | .35 | .65 |

| Effect | Clear | Snowfall | Blizzard |
| --- | ---: | ---: | ---: |
| Maximum sliding range | 7 | 4 | 2 |
| King coal upkeep | 1 | 2 | 3 |
| Active factory coal upkeep | 1 | 2 | 3 |

Pawns, knights and kings retain their normal movement. Sliding range affects attacks as well as movement. King upkeep is paid before factory upkeep; if the player cannot afford it after collecting income, that player loses immediately. Other pieces have no coal upkeep initially. Passive coal income is deliberately below blizzard king upkeep so that sustained scarcity is possible.

Optional water: impassable in Clear and Snowfall, traversable in Blizzard. Sliding rays cannot cross unfrozen water; knights can jump over it but cannot land there. A non-king stranded by a thaw cannot move or attack until refrozen. To avoid unresolved king-stranding semantics, kings may not enter water tiles in this initial extension. This is a provisional simplification, not a required feature.

### Technology (optional)

Player-wide research purchased with gold as one action. Store unlocked technology identifiers, with definitions for cost, prerequisites and effects. Start with independent technologies: rook modernization (one-square diagonal steps), knight modernization (one-square orthogonal steps), and thermal efficiency (factory upkeep reduced by one, minimum one). New pieces inherit the owner's technology. Do not implement a generic scripting or effect framework.

### Turn lifecycle and terminal states

A decision state is a state after all automatic turn-start operations. The initial game enters White's automatic phase before the first decision.

1. At a new round boundary, apply the explicitly supplied weather outcome.
2. Compute influence and collect the active player's income.
3. Pay king upkeep; terminate immediately on failure.
4. Advance the active player's factories and deploy completed pieces in stable order.
5. Recompute attacks and determine legal actions.
6. If there are no legal actions, checkmate if the active king is attacked, otherwise stalemate. If the round limit has been reached, draw unless a higher-priority terminal condition applies.
7. Select and apply exactly one legal voluntary action; it must leave the acting king safe.
8. Switch active player, increment the completed-round count after Black, and enter the next automatic phase.

Automatic events may put either or both kings in check. Only the active player's king must be safe after that player's voluntary action. Never reject a weather outcome because of check. Do not declare checkmate immediately after an opponent's action: automatic deployment or weather may resolve it. Kings cannot be captured, and king adjacency remains prohibited in voluntary moves. Evaluate terminal states before exposing a decision to an agent. Resignation is supported at the game-controller level. Use a configurable 100-completed-round draw limit initially. Conventional insufficient-material, fifty-move and repetition rules are deferred because resources and production alter their meaning.

## Architecture

Use Python initially for rapid implementation, pytest for tests, a lightweight HTTP API and React/TypeScript frontend (or a simpler browser UI if necessary). Keep the core independent of web frameworks, AWS, UI and search. Prefer a modular monolith, plain dataclasses, enums, functions and small modules. Avoid speculative interfaces, inheritance hierarchies, event buses and microservices.

### State and transition contracts

The state must contain all information required for future transitions: board pieces and relevant movement flags, static map, both inventories, factories and production orders, unlocked technologies, weather, active player, completed rounds and terminal result. Rules/configuration and map data may be shared if immutable. No mutable aliases between independent search branches.

Suggested conceptual interfaces (names may be adapted):

```python
initial_state(config, board_map) -> GameState
attack_map(state, player) -> AttackMap
is_in_check(state, player) -> bool
legal_actions(state) -> list[Action]
apply_action(state, action) -> GameState
weather_outcomes(state) -> list[tuple[Weather, float]]
advance_turn(state, weather_outcome) -> GameState
```

`apply_action` performs only the voluntary action, not income, weather or production. `advance_turn` switches players and performs the next automatic phase; it accepts an explicit outcome at round boundaries and no outcome otherwise. Keep intermediate states internal to the transition pipeline; public agent-facing states are decision or terminal states. Legality checks simulate only the voluntary action, not future weather or upkeep. An internal unchecked action application may be used to avoid recursive validation. Public action submission validates legality. Never generate actions that capture a king.

The controller samples real weather using a seeded RNG external to the core; search enumerates or samples hypothetical outcomes from the same distribution. No hidden random calls in the transition engine. Expose a player observation function at the API boundary when needed; initially all gameplay state is public, but RNG internals and future outcomes are not. Do not implement hidden-information search now.

Movement generation should compose base movement patterns with enabled modifiers, apply terrain/weather/occupancy rules, then filter candidate actions for king safety. Share attack semantics across legality, influence and evaluation, while keeping pawn movement distinct from attacks. Do not depend on a standard chess library's legal-move generator where its assumptions conflict with the variant.

### Suggested repository layout

```text
core/          # state, actions, movement, economy, industry, weather, transitions
engine/        # evaluation, agents, search
benchmarks/    # reproducible matches
api/           # game controller and HTTP interface
frontend/      # playable browser UI
infrastructure/# minimal AWS deployment configuration
tests/        # focused rule and integration tests
```

Create modules only when they have real responsibilities. A smaller layout is acceptable.

## Boreas engine

Implement a random legal-action agent and a greedy evaluation agent first. Then implement bounded stochastic adversarial search: shallow expectiminimax is the initial candidate, with explicit chance outcomes at round boundaries. Use a node or time budget and always retain a legal fallback. Evaluate terminal states before heuristic evaluation. Score from a consistent player perspective; maximize for that player and minimize for the opponent. Include material, king safety, resources, production capacity, pending reinforcements and winter resilience. Keep weights configurable. Measure branching factor and throughput before adding MCTS, caching or progressive widening. Do not claim optimal play.

Benchmark against the greedy baseline using paired seeds and swapped colours; report sample size, win/draw rates, decision latency and search budget. A weather-blind ablation is desirable if time permits. Do not invent benchmark results.

## Delivery plan

1. Basic game core: state, attack maps, movement, legal actions and terminal detection.
2. Economy, factory construction, production and deployment; integrate automatic phases and weather.
3. Baseline agents and bounded stochastic search; run complete seeded games.
4. Browser UI and API: human versus engine, legal action selection, resources, factories, weather probabilities and clear result display.
5. Deploy on AWS; prefer a minimal Lambda/API Gateway backend and static frontend hosting (Amplify or S3/CloudFront). Keep deployment credentials out of the repository. Add persistence only if required for a usable demo.
6. Benchmark, polish, document actual setup and limitations, record demo and submit. Protect submission time; cut optional features before cutting the playable loop.

## Correctness requirements

Test attack versus movement semantics, blocked rays, pins, king safety, promotion, influence ties, nonnegative resources, construction eligibility, production timing, blocked deployment, factory destruction, upkeep priority, deterministic weather transitions, simultaneous check, automatic check resolution, terminal precedence and branch isolation. Test a complete seeded agent-versus-agent match. Add optional-feature tests only when implementing those features.

## Running the project

Milestones 1–4 are implemented:

- **Rules core** in `core/`: chess without castling or en passant, economy and territorial income, factories with a two-factory cap, manufacturing, weather, king heating and the automatic turn phase.
- **Boreas engine** in `engine/`: evaluation, random and greedy baselines, and bounded expectiminimax with weather chance nodes.
- **FastAPI game service** in `api/`.
- **React browser game** in `frontend/`.

AWS deployment is not done yet. Optional features (water, technology, procedural maps) are not implemented. Experimental results are recorded in `EXPERIMENTS.md` and `benchmarks/results/`.

Verified setup and tests (Python 3.11+, Node 20+):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/python -m pytest
```

Play in the browser (production build, one server, same origin):

```bash
cd frontend && npm install && npm run build && cd ..
.venv/bin/uvicorn api.app:app --port 8000
# open http://127.0.0.1:8000/
```

Frontend development with hot reload: run the uvicorn command above, then `cd frontend && npm run dev` and open http://localhost:5173/; Vite proxies `/api` to port 8000. Games are held in server memory and are lost when the server restarts.

Verified benchmark commands:

```bash
.venv/bin/python -m benchmarks.match boreas greedy --pairs 2 --budget 0.5 --round-limit 60
.venv/bin/python -m benchmarks.search_budget
.venv/bin/python -m benchmarks.transitions --label current
.venv/bin/python -m benchmarks.factory_cap --seeds 20 --round-limit 60
```

Add further verified commands as milestones are completed. Do not publish placeholder commands as working instructions.
